# -*- coding: utf-8 -*-
"""端到端真机检查：真实启动 Minitab，走完整"Excel → 分析 → 图表 → 报告"链路。

运行（项目根目录，需要 Minitab）：
    .venv\\Scripts\\python.exe tests\\check_pipeline.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src import analysis_core as core  # noqa: E402
from src import doe  # noqa: E402
from src.export import export_report  # noqa: E402
from src.mtb_bridge import MinitabBridge  # noqa: E402

NORMAL_VALUES = [12, 15, 18, 20, 22, 25, 28, 30, 35, 40]
rng = np.random.default_rng(42)
NONNORMAL_VALUES = [round(float(x), 6) for x in rng.exponential(1.0, 50)]


def build_gage_data():
    """固定的 Gage R&R 数据：10 部件 × 3 操作员 × 3 次重复。"""
    rng_gage = np.random.default_rng(2026)
    true_values = np.round(rng_gage.normal(50, 5, 10), 4)
    parts, opers, measures = [], [], []
    for part in range(10):
        for oper in range(3):
            bias = (oper - 1) * 0.4
            for _ in range(3):
                parts.append(part + 1)
                opers.append(oper + 1)
                measures.append(
                    round(float(true_values[part] + bias + rng_gage.normal(0, 0.6)), 4)
                )
    return parts, opers, measures

failures: list[str] = []


def check(condition: bool, message: str) -> None:
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {message}")
    if not condition:
        failures.append(message)


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="dsh_e2e_"))
    excel = tmp / "test_data.xlsx"
    bridge = None
    try:
        with pd.ExcelWriter(excel, engine="openpyxl") as writer:
            pd.DataFrame({"C1 数据": NORMAL_VALUES}).to_excel(
                writer, sheet_name="原始数据", index=False
            )
            pd.DataFrame({"非正态数据": NONNORMAL_VALUES}).to_excel(
                writer, sheet_name="非正态", index=False
            )
            cap_values = np.round(
                np.random.default_rng(2026).normal(50, 2, 100), 4
            ).tolist()
            spc_values = np.round(
                np.random.default_rng(7).normal(10, 1, 125), 4
            ).tolist()
            pd.DataFrame({"能力数据": cap_values}).to_excel(
                writer, sheet_name="能力数据", index=False
            )
            pd.DataFrame({"SPC数据": spc_values}).to_excel(
                writer, sheet_name="SPC数据", index=False
            )
            gage_parts, gage_opers, gage_measures = build_gage_data()
            pd.DataFrame(
                {"部件": gage_parts, "操作员": gage_opers, "测量值": gage_measures}
            ).to_excel(writer, sheet_name="MSA数据", index=False)

        sheets = core.list_sheets(excel)
        check(
            sheets == ["原始数据", "非正态", "能力数据", "SPC数据", "MSA数据"],
            f"读取工作表：{sheets}",
        )

        columns = core.list_columns(excel, "原始数据")
        check(columns[0]["valid_numeric"] == 10, "列有效数值个数识别正确")

        bridge = MinitabBridge(visible=False)

        # 大列走临时文本文件 + READ，验证超过 SET 阈值时确实能写入 Minitab。
        large_values = np.ones(200_001, dtype=float)
        large_values[-1] = 3.0
        bridge.set_column(large_values, column=30)
        large_stats, _ = bridge.describe(column=30)
        check(
            large_stats.get("N") == len(large_values),
            f"大列文件导入 N={len(large_values)}（实际 {large_stats.get('N')}）",
        )
        check(
            abs(large_stats.get("Mean", float("nan")) - (1 + 2 / len(large_values))) < 1e-8,
            f"大列文件导入均值正确（实际 {large_stats.get('Mean')}）",
        )

        # 1) 描述性统计
        result = core.run_analysis(
            file=excel,
            sheet="原始数据",
            columns=["C1 数据"],
            method="描述性统计",
            bridge=bridge,
            out_root=tmp / "reports",
        )
        metrics = result["metrics"]
        check(metrics["N"] == 10, f"DESCRIBE N=10（实际 {metrics['N']}）")
        check(abs(metrics["Mean"] - 24.5) < 1e-9, f"均值=24.5（实际 {metrics['Mean']}）")
        check(
            abs(metrics["StDev"] - 8.872554) < 1e-4,
            f"标准差≈8.872554（实际 {metrics['StDev']}）",
        )
        check(Path(result["report_md"]).exists(), "描述性统计报告已生成")
        check(bool(result["charts"]) and Path(result["charts"][0]).exists(), "描述性统计图表已生成")
        check(Path(result["result_json"]).exists(), "结果 JSON 已生成")

        # 2) 正态性检验（普通 P 值）
        result = core.run_analysis(
            file=excel,
            sheet="原始数据",
            columns=["C1 数据"],
            method="正态性检验",
            bridge=bridge,
            out_root=tmp / "reports",
        )
        check(result["metrics"]["P 值"] == "0.968", f"正态数据 P=0.968（实际 {result['metrics']['P 值']}）")
        check("不能拒绝正态性假设" in result["conclusion"], "正态数据结论正确")

        # 3) 正态性检验（<0.005 分支）
        result = core.run_analysis(
            file=excel,
            sheet="非正态",
            columns=["非正态数据"],
            method="正态性检验",
            bridge=bridge,
            out_root=tmp / "reports",
        )
        check(result["metrics"]["P 值"] == "<0.005", f"非正态数据 P=<0.005（实际 {result['metrics']['P 值']}）")
        check("拒绝正态性假设" in result["conclusion"], "非正态数据结论正确")

        report_text = Path(result["report_md"]).read_text(encoding="utf-8")
        check("正态性检验" in report_text and "charts/normality_histogram.png" in report_text, "报告含图表引用")

        # 4) 过程能力分析（CAPA + 存储到列）
        result = core.run_analysis(
            file=excel,
            sheet="能力数据",
            columns=["能力数据"],
            method="过程能力分析",
            params={"lsl": 44, "usl": 56, "target": 50},
            bridge=bridge,
            out_root=tmp / "reports",
        )
        metrics = result["metrics"]
        check(abs(metrics["Cp"] - 1.01474) < 1e-4, f"Cp≈1.01474（实际 {metrics['Cp']}）")
        check(abs(metrics["Cpk"] - 0.999521) < 1e-4, f"Cpk≈0.999521（实际 {metrics['Cpk']}）")
        check(abs(metrics["Ppk"] - 0.962279) < 1e-4, f"Ppk≈0.962279（实际 {metrics['Ppk']}）")
        check(metrics["PPM 合计（预期）"] == 10000, f"PPM=10000（实际 {metrics['PPM 合计（预期）']}）")
        check(bool(result["charts"]) and Path(result["charts"][0]).exists(), "能力分析图表已生成")

        # 5) Xbar-R 控制图（存储中心线/控制限/描点）
        result = core.run_analysis(
            file=excel,
            sheet="SPC数据",
            columns=["SPC数据"],
            method="控制图（Xbar-R）",
            params={"subgroup": 5},
            bridge=bridge,
            out_root=tmp / "reports",
        )
        metrics = result["metrics"]
        check(metrics["子组数"] == 25, f"子组数=25（实际 {metrics['子组数']}）")
        check(abs(metrics["Xbar 中心线"] - 9.82944) < 1e-4, f"Xbar 中心线≈9.82944（实际 {metrics['Xbar 中心线']}）")
        check(abs(metrics["Xbar UCL"] - 11.0512) < 1e-4, f"Xbar UCL≈11.0512（实际 {metrics['Xbar UCL']}）")
        check(bool(result["charts"]) and Path(result["charts"][0]).exists(), "Xbar-R 控制图已生成")

        # 6) I-MR 控制图
        result = core.run_analysis(
            file=excel,
            sheet="SPC数据",
            columns=["SPC数据"],
            method="控制图（I-MR）",
            bridge=bridge,
            out_root=tmp / "reports",
        )
        metrics = result["metrics"]
        check(metrics["子组数"] == 125, f"I-MR 点数=125（实际 {metrics['子组数']}）")
        check(abs(metrics["I 中心线"] - 9.82944) < 1e-4, f"I 中心线≈9.82944（实际 {metrics['I 中心线']}）")
        check(bool(result["charts"]) and Path(result["charts"][0]).exists(), "I-MR 控制图已生成")

        # 7) 测量系统分析（Gage R&R）
        result = core.run_analysis(
            file=excel,
            sheet="MSA数据",
            columns=["部件", "操作员", "测量值"],
            method="测量系统分析（Gage R&R）",
            params={"studyvar": 6},
            bridge=bridge,
            out_root=tmp / "reports",
        )
        metrics = result["metrics"]
        check(metrics["部件数"] == 10, f"MSA 部件数=10（实际 {metrics['部件数']}）")
        check(metrics["操作员数"] == 3, f"MSA 操作员数=3（实际 {metrics['操作员数']}）")
        check(
            abs(metrics["%研究变异（GRR）"] - 16.011) < 1e-3,
            f"%GRR≈16.011（实际 {metrics['%研究变异（GRR）']}）",
        )
        check(
            metrics["可区分类别数 NDC"] == 8,
            f"NDC=8（实际 {metrics['可区分类别数 NDC']}）",
        )
        check(bool(result["charts"]) and Path(result["charts"][0]).exists(), "Gage R&R 图表已生成")

        # 8) DOE 设计生成（3 因子 × 2 仿行 + 2 中心点）
        design = doe.create_design(
            factors=3,
            replicates=2,
            center_points=2,
            randomize=True,
            randomize_base=123,
            bridge=bridge,
            out_root=tmp / "reports",
        )
        check(len(design["rows"]) == 18, f"DOE 运行数=18（实际 {len(design['rows'])}）")
        check(design["summary"].get("因子数") == 3, f"DOE 因子数=3（实际 {design['summary'].get('因子数')}）")
        check(design["summary"].get("中心点") == 2, f"DOE 中心点=2（实际 {design['summary'].get('中心点')}）")
        check(Path(design["xlsx_path"]).exists(), "DOE 设计 Excel 已生成")
        check(Path(design["report_md"]).exists(), "DOE 设计说明已生成")

        # 9) DOE 数据分析（真实设计表 + 模拟响应，Python 引擎）
        doe_frame = pd.read_excel(design["xlsx_path"], sheet_name="DOE设计")
        rng_doe = np.random.default_rng(99)
        responses = []
        for _, row in doe_frame.iterrows():
            a, b, c = float(row["A"]), float(row["B"]), float(row["C"])
            responses.append(
                round(20 + 4 * a + 2 * b - 1.5 * c + 1.0 * a * b + rng_doe.normal(0, 0.3), 4)
            )
        doe_frame["响应"] = responses
        doe_excel = tmp / "doe_analysis.xlsx"
        doe_frame.to_excel(doe_excel, index=False)
        result = core.run_analysis(
            file=doe_excel,
            sheet=0,
            columns=["A", "B", "C", "响应"],
            method="DOE 试验分析",
            out_root=tmp / "reports",
        )
        metrics = result["metrics"]
        check(metrics["因子数"] == 3, f"DOE 分析因子数=3（实际 {metrics['因子数']}）")
        check(
            {"A", "B"} <= set(metrics["显著项"]),
            f"DOE 分析显著项包含 A/B（实际 {metrics['显著项']}）",
        )
        check(metrics["R²"] > 0.9, f"DOE 分析 R² > 0.9（实际 {metrics['R²']}）")
        check(len(result["charts"]) == 3, f"DOE 分析生成 3 张图（实际 {len(result['charts'])}）")
        check(
            all(Path(path).exists() for path in result["charts"]),
            "DOE 分析图表文件已生成",
        )
        doe_report = Path(result["report_md"]).read_text(encoding="utf-8")
        check(
            "方差分析" in doe_report and "效应与系数" in doe_report,
            "DOE 分析报告包含 ANOVA 与效应表",
        )

        # 10) 报告导出（Word / Excel / PDF）
        exports = export_report(result, formats=["docx", "xlsx", "pdf"])
        for fmt in ("docx", "xlsx", "pdf"):
            export_path = Path(exports[fmt])
            check(
                export_path.exists() and export_path.stat().st_size > 5000,
                f"{fmt.upper()} 报告已导出（{export_path.stat().st_size if export_path.exists() else 0} 字节）",
            )
        recorded = json.loads(
            Path(result["result_json"]).read_text(encoding="utf-8")
        )
        check(
            set(recorded.get("exports", {})) == {"docx", "xlsx", "pdf"},
            "导出路径已回写 result.json",
        )
        design_exports = export_report(design, formats=["docx", "pdf"])
        check(
            all(
                Path(path).exists() and Path(path).stat().st_size > 1000
                for path in design_exports.values()
            ),
            "DOE 设计报告已导出 Word/PDF",
        )

        # 11) 异常输入
        try:
            core.run_analysis(
                file=excel,
                sheet="原始数据",
                columns=["不存在的列"],
                method="描述性统计",
                bridge=bridge,
                out_root=tmp / "reports",
            )
        except core.AnalysisError:
            check(True, "无效列名被正确拒绝")
        else:
            check(False, "无效列名未被拒绝")
    finally:
        if bridge is not None:
            try:
                bridge.shutdown()
                check(True, "已发出 Minitab 保存+退出请求")
                # 项目已自动另存（唯一文件名），退出时不会弹保存提示
                auto_saves = sorted((Path.cwd() / "logs").glob("minitab_auto_*.mpx"))
                check(
                    bool(auto_saves) and auto_saves[-1].stat().st_size > 0,
                    f"临时项目已另存：{auto_saves[-1] if auto_saves else '无'}",
                )
            except Exception as exc:  # noqa: BLE001
                check(False, f"关闭 Minitab 失败：{exc}")
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    if failures:
        print(f"共 {len(failures)} 项失败：")
        for item in failures:
            print("  - " + item)
        return 1
    print("端到端检查全部通过。")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        code = main()
    except Exception as exc:  # noqa: BLE001
        print("检查脚本异常：", repr(exc))
        code = 3
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os._exit(code)
