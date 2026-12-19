# -*- coding: utf-8 -*-
"""AI 解读层测试（纯本地，不调用 LLM、不需要 Minitab）。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from src import analysis_core as core  # noqa: E402
from src import report  # noqa: E402
from src.interpret import (  # noqa: E402
    build_interpretation,
    build_llm_prompt,
    format_interpretation_text,
)


def make_result(method, metrics, *, columns=None, params=None, conclusion="", alpha=0.05):
    return {
        "method": method,
        "metrics": metrics,
        "params": params or {},
        "alpha": alpha,
        "conclusion": conclusion,
        "input": {
            "file": "demo.xlsx",
            "sheet": "数据",
            "columns": columns or ["C1"],
            "n": metrics.get("样本量 N", 10),
        },
    }


class TestRuleInterpretation(unittest.TestCase):
    def test_describe(self):
        result = make_result(
            "描述性统计",
            {
                "N": 10,
                "N*": 0,
                "Mean": 24.5,
                "Median": 23.5,
                "StDev": 8.87255,
                "Minimum": 12,
                "Q1": 17.25,
                "Q3": 31.25,
                "Maximum": 40,
            },
        )
        interpretation = build_interpretation(result, use_llm=False)
        self.assertEqual(interpretation["provider"], "rules")
        self.assertIn("24.5", interpretation["summary"])
        self.assertTrue(interpretation["highlights"])
        self.assertTrue(interpretation["advice"])
        self.assertIn("变异系数", " ".join(interpretation["highlights"]))

    def test_normality_not_rejected(self):
        result = make_result(
            "正态性检验",
            {"样本量 N": 10, "检验方法": "Anderson-Darling（Minitab）", "P 值": "0.968"},
            conclusion="P 值 0.968 > α=0.05，不能拒绝正态性假设，数据未显示显著偏离正态分布。",
        )
        interpretation = build_interpretation(result, use_llm=False)
        self.assertIn("不能拒绝", interpretation["summary"])
        self.assertIn("样本量较小", " ".join(interpretation["advice"]))

    def test_normality_rejected(self):
        result = make_result(
            "正态性检验",
            {"样本量 N": 50, "P 值": "<0.005"},
            conclusion="P 值 <0.005，拒绝正态性假设，数据不符合正态分布。",
        )
        interpretation = build_interpretation(result, use_llm=False)
        self.assertIn("拒绝", interpretation["summary"])
        self.assertIn("非参数", " ".join(interpretation["advice"]))

    def test_correlation(self):
        result = make_result(
            "相关性分析",
            {
                "样本量 N": 30,
                "Pearson 相关系数 r": 0.86,
                "Pearson P 值": 1e-9,
                "Spearman 相关系数 ρ": 0.84,
                "Spearman P 值": 1e-8,
            },
            columns=["X", "Y"],
        )
        interpretation = build_interpretation(result, use_llm=False)
        self.assertIn("强正相关", interpretation["summary"])
        self.assertIn("相关不等于因果", " ".join(interpretation["advice"]))

    def test_correlation_pearson_spearman_gap(self):
        result = make_result(
            "相关性分析",
            {
                "样本量 N": 25,
                "Pearson 相关系数 r": 0.9,
                "Pearson P 值": 1e-8,
                "Spearman 相关系数 ρ": 0.55,
                "Spearman P 值": 0.004,
            },
            columns=["X", "Y"],
        )
        interpretation = build_interpretation(result, use_llm=False)
        self.assertIn("非线性", " ".join(interpretation["highlights"] + interpretation["advice"]))

    def test_regression(self):
        result = make_result(
            "回归分析",
            {
                "样本量 N": 30,
                "回归方程": "Y = 3 + 2.5 × X",
                "R²": 0.98,
                "调整 R²": 0.97,
                "模型 P 值": 1e-12,
                "斜率 P 值": 1e-12,
                "残差标准误": 0.5,
            },
            columns=["X", "Y"],
        )
        interpretation = build_interpretation(result, use_llm=False)
        self.assertIn("解释力很强", interpretation["summary"])
        self.assertIn("R²", " ".join(interpretation["highlights"]))
        self.assertIn("因果", " ".join(interpretation["advice"]))

    def test_one_sample_t(self):
        result = make_result(
            "单样本 t 检验",
            {
                "样本量 N": 10,
                "样本均值": 24.5,
                "原假设均值 μ0": 20,
                "P 值": 0.003,
                "95% 置信区间": "[21.5, 27.5]",
            },
            conclusion="P 值 0.003 ≤ α=0.05，拒绝原假设。",
        )
        interpretation = build_interpretation(result, use_llm=False)
        self.assertIn("拒绝", interpretation["summary"])
        self.assertIn("置信区间", " ".join(interpretation["highlights"]))

    def test_two_sample_t(self):
        result = make_result(
            "双样本 t 检验",
            {
                "样本量 N": 40,
                "A 样本量": 20,
                "B 样本量": 20,
                "均值差": 2.1,
                "P 值": 0.01,
                "95% 置信区间（差值）": "[0.5, 3.7]",
            },
            columns=["A", "B"],
            conclusion="P 值 0.01 ≤ α=0.05，拒绝原假设。",
        )
        interpretation = build_interpretation(result, use_llm=False)
        self.assertIn("显著差异", interpretation["summary"])

    def test_paired_t(self):
        result = make_result(
            "配对 t 检验",
            {
                "配对数 N": 25,
                "差值均值（后 - 前）": 1.2,
                "P 值": 1e-5,
                "95% 置信区间（差值）": "[0.8, 1.6]",
            },
            columns=["前", "后"],
            conclusion="P 值 0.00001 ≤ α=0.05，拒绝原假设。",
        )
        interpretation = build_interpretation(result, use_llm=False)
        self.assertIn("显著", interpretation["summary"])

    def test_anova(self):
        result = make_result(
            "单因素方差分析",
            {
                "总样本量 N": 60,
                "分组数": 3,
                "分组统计": "A: n=20, 均值=10；B: n=20, 均值=12；C: n=20, 均值=14",
                "F 值": 40.0,
                "P 值": 1e-10,
                "效应量 η²": 0.68,
            },
            columns=["响应", "分组"],
            conclusion="P 值 < 0.001，拒绝原假设。",
        )
        interpretation = build_interpretation(result, use_llm=False)
        self.assertIn("组间差异显著", interpretation["summary"])
        self.assertIn("大效应", " ".join(interpretation["highlights"]))
        self.assertIn("Tukey", " ".join(interpretation["advice"]))

    def test_nonparametric_rules(self):
        mw = make_result(
            "Mann-Whitney U 检验",
            {"U 统计量": 120.0, "P 值": 0.002, "中位数差": -2.5, "效应量（秩双列相关 r）": -0.62},
            columns=["A", "B"],
            conclusion="P 值 0.002 ≤ α=0.05，拒绝原假设。",
        )
        mw_interp = build_interpretation(mw, use_llm=False)
        self.assertIn("显著差异", mw_interp["summary"])
        self.assertIn("大效应", " ".join(mw_interp["highlights"]))

        kw = make_result(
            "Kruskal-Wallis 检验",
            {"分组数": 3, "H 统计量": 22.5, "P 值": 1e-5, "效应量 ε²": 0.52},
            columns=["响应", "分组"],
            conclusion="P 值 <0.001，拒绝原假设。",
        )
        kw_interp = build_interpretation(kw, use_llm=False)
        self.assertIn("分布差异显著", kw_interp["summary"])
        self.assertIn("大效应", " ".join(kw_interp["highlights"]))

    def test_capability(self):
        result = make_result(
            "过程能力分析",
            {
                "样本量 N": 100,
                "均值": 50.09,
                "规格下限 LSL": 44,
                "规格上限 USL": 56,
                "组内标准差 SDT": 1.97,
                "整体标准差 SDO": 2.05,
                "Cp": 1.01474,
                "Cpk": 0.999521,
                "Pp": 0.97693,
                "Ppk": 0.962279,
                "Cpm": 0.980895,
                "PPM 合计（预期）": 10000,
                "子组大小": 1,
            },
        )
        interpretation = build_interpretation(result, use_llm=False)
        self.assertIn("过程能力不足", interpretation["summary"])
        self.assertIn("PPM", " ".join(interpretation["highlights"]))
        self.assertIn("控制图", " ".join(interpretation["advice"]))

    def test_gage_rr(self):
        result = make_result(
            "测量系统分析（Gage R&R）",
            {
                "部件数": 10,
                "操作员数": 3,
                "重复测量次数": 3,
                "%研究变异（GRR）": 16.011,
                "%贡献（GRR）": 2.563,
                "重复性（SD）": 0.60708,
                "再现性（SD）": 0.40056,
                "%贡献（重复性）": 1.786,
                "%贡献（再现性）": 0.777,
                "可区分类别数 NDC": 8,
            },
        )
        interpretation = build_interpretation(result, use_llm=False)
        self.assertIn("测量系统", interpretation["summary"])
        self.assertIn("可接受", interpretation["summary"])
        self.assertIn("重复性", " ".join(interpretation["highlights"]))
        self.assertIn("重复性", " ".join(interpretation["advice"]))

    def test_control_chart_out_of_control(self):
        result = make_result(
            "控制图（Xbar-R）",
            {
                "子组数": 25,
                "子组大小": 5,
                "Xbar 中心线": 50.09,
                "Xbar UCL": 52.62,
                "Xbar LCL": 47.56,
                "Xbar 图超限点数": [10],
                "R 图超限点数": [],
                "Xbar 图判异规则": ["规则1（1 个点超出 3σ 控制限）：点 10"],
                "R 图判异规则": [],
                "触发判异规则": ["规则1"],
            },
            conclusion="触发判异规则。",
        )
        interpretation = build_interpretation(result, use_llm=False)
        self.assertIn("特殊原因", interpretation["summary"])
        self.assertIn("规则1", " ".join(interpretation["highlights"]))

    def test_control_chart_rule2_advice(self):
        result = make_result(
            "控制图（Xbar-R）",
            {
                "子组数": 25,
                "子组大小": 5,
                "Xbar 图判异规则": ["规则2（连续 9 个点在中心线同一侧）：点 9、10"],
                "R 图判异规则": [],
                "触发判异规则": ["规则2"],
            },
        )
        interpretation = build_interpretation(result, use_llm=False)
        self.assertIn("均值漂移", " ".join(interpretation["advice"]))

    def test_control_chart_in_control(self):
        result = make_result(
            "控制图（I-MR）",
            {
                "子组数": 100,
                "子组大小": 1,
                "I 图超限点数": [],
                "MR 图超限点数": [],
                "I 图判异规则": [],
                "MR 图判异规则": [],
                "触发判异规则": [],
            },
        )
        interpretation = build_interpretation(result, use_llm=False)
        self.assertIn("统计受控", interpretation["summary"])

    def test_generic_fallback(self):
        result = make_result("未知方法", {"指标A": 1.0}, conclusion="分析完成。")
        interpretation = build_interpretation(result, use_llm=False)
        self.assertEqual(interpretation["provider"], "rules")
        self.assertTrue(interpretation["summary"])


class TestLlmHelpers(unittest.TestCase):
    def test_prompt_contains_result(self):
        result = make_result(
            "过程能力分析",
            {"Cp": 1.2, "Cpk": 1.1},
        )
        messages = build_llm_prompt(result)
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("过程能力分析", messages[1]["content"])
        self.assertIn("Cpk", messages[1]["content"])

    def test_prompt_includes_tables_when_present(self):
        result = make_result("DOE 试验分析", {"R²": 0.96})
        result["tables"] = [{"title": "效应与系数", "columns": ["项", "效应"], "rows": [["A", 4.2]]}]
        messages = build_llm_prompt(result)
        self.assertIn("详细结果表", messages[1]["content"])
        self.assertIn("效应与系数", messages[1]["content"])

    def test_llm_disabled_without_key(self):
        result = make_result("描述性统计", {"N": 10, "Mean": 1.0})
        self.assertEqual(build_interpretation(result, use_llm=False)["provider"], "rules")
        self.assertIsNone(build_interpretation(result)["llm_text"])

    def test_format_text(self):
        interpretation = {
            "provider": "rules",
            "summary": "总结",
            "highlights": ["要点1"],
            "advice": ["建议1"],
            "llm_text": None,
        }
        text = format_interpretation_text(interpretation)
        self.assertIn("总结", text)
        self.assertIn("要点1", text)
        self.assertIn("建议1", text)

    def test_format_llm_text(self):
        interpretation = {"provider": "llm", "llm_text": "LLM 生成的解读"}
        self.assertEqual(format_interpretation_text(interpretation), "LLM 生成的解读")


class TestLlmPath(unittest.TestCase):
    class FakeResponse:
        def __init__(self, payload):
            self._data = json.dumps(payload).encode("utf-8")

        def read(self):
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def test_llm_success_uses_llm_text(self):
        result = make_result("描述性统计", {"N": 10, "Mean": 1.0})
        fake_payload = {"choices": [{"message": {"content": "LLM 生成的解读文本"}}]}
        with mock.patch("src.interpret.LLM_API_KEY", "test-key"), mock.patch(
            "src.interpret.request.urlopen",
            return_value=self.FakeResponse(fake_payload),
        ):
            interpretation = build_interpretation(result, use_llm=True)
        self.assertEqual(interpretation["provider"], "llm")
        self.assertEqual(interpretation["llm_text"], "LLM 生成的解读文本")
        self.assertEqual(
            format_interpretation_text(interpretation), "LLM 生成的解读文本"
        )

    def test_llm_failure_falls_back_to_rules(self):
        result = make_result("描述性统计", {"N": 10, "Mean": 1.0})
        with mock.patch("src.interpret.LLM_API_KEY", "test-key"), mock.patch(
            "src.interpret.request.urlopen", side_effect=RuntimeError("boom")
        ):
            interpretation = build_interpretation(result, use_llm=True)
        self.assertEqual(interpretation["provider"], "rules")
        self.assertIsNone(interpretation["llm_text"])
        self.assertTrue(interpretation["summary"])

    def test_dynamic_env_enables_llm_without_reimport(self):
        result = make_result("描述性统计", {"N": 10, "Mean": 1.0})
        fake_payload = {"choices": [{"message": {"content": "动态配置 LLM 解读"}}]}
        env = {"WORKBENCH_LLM_ENABLED": "1", "WORKBENCH_LLM_API_KEY": "dyn-key"}
        with mock.patch.dict("os.environ", env, clear=False), mock.patch(
            "src.interpret.LLM_ENABLED", False
        ), mock.patch("src.interpret.LLM_API_KEY", ""), mock.patch(
            "src.interpret.request.urlopen",
            return_value=self.FakeResponse(fake_payload),
        ):
            interpretation = build_interpretation(result)
        self.assertEqual(interpretation["provider"], "llm")
        self.assertEqual(interpretation["llm_text"], "动态配置 LLM 解读")


class TestReportAndCoreIntegration(unittest.TestCase):
    def test_report_renders_interpretation(self):
        result = make_result(
            "过程能力分析",
            {"Cp": 1.01, "Cpk": 0.99},
        )
        result["interpretation"] = build_interpretation(result, use_llm=False)
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            text = report.render_markdown(result, run_dir)
        self.assertIn("## AI 解读与建议", text)
        self.assertIn("过程能力", text)
        self.assertIn("本地规则引擎", text)

    def test_core_generates_interpretation(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            excel = tmp_path / "pair.xlsx"
            pd.DataFrame({"X": [1, 2, 3, 4, 5], "Y": [2.0, 4.1, 5.9, 8.0, 10.2]}).to_excel(
                excel, index=False, sheet_name="数据"
            )
            result = core.run_analysis(
                file=excel,
                sheet="数据",
                columns=["X", "Y"],
                method="相关性分析",
                out_root=tmp_path / "reports",
            )
            self.assertIn("interpretation", result)
            self.assertEqual(result["interpretation"]["provider"], "rules")
            report_text = Path(result["report_md"]).read_text(encoding="utf-8")
            self.assertIn("AI 解读与建议", report_text)

            result_no_interp = core.run_analysis(
                file=excel,
                sheet="数据",
                columns=["X", "Y"],
                method="相关性分析",
                out_root=tmp_path / "reports",
                interpret=False,
            )
            self.assertNotIn("interpretation", result_no_interp)


if __name__ == "__main__":
    unittest.main()
