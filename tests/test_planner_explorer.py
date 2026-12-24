# -*- coding: utf-8 -*-
"""数据体检、智能分析规划器、多因子筛查与多步执行器测试（纯 Python，不依赖 Minitab）。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src import explorer  # noqa: E402
from src import planner  # noqa: E402
from src.export import export_report  # noqa: E402


def _make_process_df() -> pd.DataFrame:
    rng = np.random.default_rng(42)
    n = 60
    machine = np.array(["M1"] * 20 + ["M2"] * 20 + ["M3"] * 20)
    shift = np.tile(["早班", "晚班"], n // 2)
    temp = rng.normal(180.0, 5.0, size=n)
    noise_x = rng.normal(50.0, 10.0, size=n)
    machine_eff = np.where(machine == "M1", 0.0, np.where(machine == "M2", 1.8, 3.5))
    thickness = 10.0 + 0.15 * (temp - 180.0) + machine_eff + rng.normal(0.0, 0.3, size=n)
    return pd.DataFrame(
        {
            "序号": np.arange(1, n + 1),
            "机台": machine,
            "班次": shift,
            "温度": np.round(temp, 3),
            "无关参数": np.round(noise_x, 3),
            "厚度": np.round(thickness, 3),
        }
    )


class TestPlannerAndProfiling(unittest.TestCase):
    def test_profile_identifies_id_numeric_and_category_columns(self):
        df = _make_process_df()
        profiles = planner.profile_dataframe(df)
        by_name = {p["name"]: p for p in profiles}
        self.assertTrue(by_name["序号"]["is_id_like"])
        self.assertEqual(by_name["机台"]["kind"], "category")
        self.assertEqual(by_name["机台"]["n_unique"], 3)
        self.assertEqual(by_name["厚度"]["kind"], "numeric")
        self.assertIsNotNone(by_name["厚度"]["mean"])

    def test_parse_intent_extracts_columns_and_specs(self):
        df = _make_process_df()
        parsed = planner.parse_intent(df, "帮我看看温度和机台对厚度的影响，规格 9.8~15.2，目标 12")
        self.assertEqual(df.columns[parsed["target_col"]], "厚度")
        factor_names = {df.columns[i] for i in parsed["factor_cols"]}
        self.assertIn("温度", factor_names)
        self.assertIn("机台", factor_names)
        self.assertAlmostEqual(parsed["specs"]["lsl"], 9.8)
        self.assertAlmostEqual(parsed["specs"]["usl"], 15.2)
        self.assertAlmostEqual(parsed["specs"]["target"], 12.0)

    def test_recommend_plan_routes_skewed_groups_to_nonparametric(self):
        rng = np.random.default_rng(7)
        # 严重偏态（指数分布）+ 方差悬殊 → 应优先推荐 Kruskal-Wallis
        df = pd.DataFrame(
            {
                "组别": ["A"] * 25 + ["B"] * 25 + ["C"] * 25,
                "指标": np.concatenate(
                    [
                        rng.exponential(0.5, 25),
                        rng.exponential(3.0, 25) + 1.0,
                        rng.exponential(8.0, 25) + 4.0,
                    ]
                ),
            }
        )
        plan = planner.recommend_plan(df, target_col=1, factor_cols=[0])
        by_id = {item["id"]: item for item in plan["analyses"]}
        self.assertIn("Kruskal-Wallis 检验", by_id)
        self.assertIn("单因素方差分析", by_id)
        self.assertTrue(by_id["Kruskal-Wallis 检验"]["recommended"])
        self.assertFalse(by_id["单因素方差分析"]["recommended"])
        chart_ids = {item["id"] for item in plan["charts"]}
        self.assertTrue({"grouped_boxplot", "interval_plot", "grouped_histogram"}.issubset(chart_ids))

    def test_recommend_plan_multi_factor_offers_screening_and_charts(self):
        df = _make_process_df()
        plan = planner.recommend_plan(df, target_col=5, factor_cols=[1, 2, 3, 4])
        analysis_ids = [item["id"] for item in plan["analyses"]]
        chart_ids = [item["id"] for item in plan["charts"]]
        self.assertIn("screen_factors", analysis_ids)
        self.assertIn("screening_pareto", chart_ids)
        self.assertIn("corr_r_p_bar", chart_ids)
        self.assertIn("multi_vari", chart_ids)
        self.assertIn("corr_heatmap", chart_ids)

    def test_parse_intent_matches_headers_with_embedded_newlines(self):
        df = pd.DataFrame(
            {
                "氨气\n流量": [7.0, 7.2, 7.5, 7.8, 8.0, 8.2],
                "挤出\n速度": [9800, 9700, 9600, 9500, 9400, 9300],
                "CT": [5.8, 5.9, 6.1, 6.2, 6.4, 6.6],
            }
        )
        parsed = planner.parse_intent(df, "分析氨气流量和挤出速度对CT的影响")
        self.assertEqual(parsed["target_col"], 2)
        self.assertEqual(set(parsed["factor_cols"]), {0, 1})


class TestScreenerAndPlanExecutor(unittest.TestCase):
    def test_screen_factors_ranks_true_drivers_first(self):
        df = _make_process_df()
        with tempfile.TemporaryDirectory() as tmp:
            res = explorer.screen_factors(
                df,
                target_col="厚度",
                factor_cols=["机台", "班次", "温度", "无关参数"],
                chart_dir=Path(tmp),
                make_charts=True,
            )
            self.assertTrue(Path(res["charts"][0]).is_file())
        ranking = res["ranking"]
        top_two = {ranking[0]["factor"], ranking[1]["factor"]}
        self.assertEqual(top_two, {"机台", "温度"})
        self.assertTrue(ranking[0]["significant"])
        self.assertTrue(ranking[1]["significant"])
        noise_row = next(r for r in ranking if r["factor"] == "无关参数")
        self.assertFalse(noise_row["significant"])

    def test_execute_plan_runs_multiple_analyses_and_free_charts_and_exports(self):
        df = _make_process_df()
        plan = planner.recommend_plan(
            df,
            target_col=5,
            factor_cols=[1, 2, 3, 4],
            specs={"lsl": 8.0, "usl": 16.0, "target": 12.0},
        )
        # 仅保留 Python 分析（避免在无 Minitab 环境单测里启动 COM）+ 勾选全部推荐自由图表
        python_analyses = [a for a in plan["analyses"] if a["engine"] == "python" and a["recommended"]]
        free_charts = [
            c
            for c in plan["charts"]
            if c["id"] in ("screening_pareto", "corr_r_p_bar", "multi_vari", "corr_heatmap", "sixpack")
        ]
        # 额外加入独立直方图、运行图、Q-Q 图与区间图测试所有图表分支
        free_charts.extend(
            [
                {"id": "histogram_fit", "label": "直方图", "config": {"target": 5, "specs": {"lsl": 8.0, "usl": 16.0}}},
                {"id": "run_chart", "label": "运行图", "config": {"target": 5}},
                {"id": "qq_plot", "label": "QQ图", "config": {"target": 5}},
                {"id": "interval_plot", "label": "区间图", "config": {"target": 5, "group": 1}},
                {"id": "grouped_histogram", "label": "分组直方", "config": {"target": 5, "group": 1}},
                {"id": "grouped_scatter", "label": "分组散点", "config": {"x": 3, "y": 5, "group": 1}},
            ]
        )

        with tempfile.TemporaryDirectory() as tmp:
            result = explorer.execute_plan(
                df,
                selected_analyses=python_analyses,
                selected_charts=free_charts,
                target_col=5,
                file="demo.csv",
                sheet="CSV",
                out_root=Path(tmp) / "reports",
                intent_text="找影响厚度的关键因子",
            )
            self.assertTrue(Path(result["report_md"]).is_file())
            self.assertTrue(Path(result["result_json"]).is_file())
            self.assertGreaterEqual(len(result["charts"]), 7)
            for chart_path in result["charts"]:
                self.assertTrue(Path(chart_path).is_file())
            # 确认综合报告可直接被 ReportModel 导出为 Word / Excel / PDF
            exported = export_report(result, formats=["docx", "xlsx"])
            self.assertTrue(Path(exported["docx"]).is_file())
            self.assertTrue(Path(exported["xlsx"]).is_file())

    def test_mcp_profile_and_screen_tools(self):
        try:
            from src import mcp_server
        except ImportError:
            self.skipTest("未安装 mcp 包")
        df = _make_process_df()
        with tempfile.TemporaryDirectory() as tmp:
            csv_file = Path(tmp) / "proc.csv"
            df.to_csv(csv_file, index=False, encoding="utf-8-sig")

            prof = json.loads(mcp_server.profile_data(str(csv_file)))
            self.assertTrue(prof["ok"], prof)
            self.assertEqual(prof["rows"], 60)

            screen = json.loads(
                mcp_server.screen_factors(
                    file=str(csv_file),
                    target="厚度",
                    out_root=str(Path(tmp) / "reports"),
                )
            )
            self.assertTrue(screen["ok"], screen)
            self.assertIn("机台", screen["result"]["conclusion"])

    def test_duplicate_cleaned_column_names_do_not_collide_in_charts(self):
        df = pd.DataFrame(
            {
                "氨气\n流量": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
                "氨气流量": [2.0, 3.0, 5.0, 4.0, 6.0, 7.0],
                "CT": [10.0, 12.0, 15.0, 14.0, 18.0, 20.0],
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            res = explorer.screen_factors(df, 2, [0, 1], chart_dir=tdir, make_charts=True)
            self.assertEqual(len(res["ranking"]), 2)
            self.assertTrue(Path(res["charts"][0]).is_file())
            heatmap_path = explorer.render_standalone_chart(
                df,
                {"id": "corr_heatmap", "config": {"columns": [2, 0, 1]}},
                tdir,
            )
            self.assertIsNotNone(heatmap_path)
            self.assertTrue(Path(heatmap_path).is_file())

    def test_recommend_plan_auto_checks_multireg_for_pure_numeric_factors_and_warns_summary_row(self):
        rng = np.random.default_rng(11)
        df = pd.DataFrame(
            {
                "流量": rng.normal(7.5, 0.3, 25),
                "速度": rng.normal(9800, 80, 25),
                "温度": rng.normal(78, 0.8, 25),
                "CT": rng.normal(5.9, 0.2, 25),
            }
        )
        plan = planner.recommend_plan(df, target_col=3, factor_cols=[0, 1, 2])
        by_id = {a["id"]: a for a in plan["analyses"]}
        self.assertIn("多元线性回归", by_id)
        self.assertTrue(by_id["多元线性回归"]["recommended"])

        # 若末尾混入 SUM 行，screen_factors 自动输出数据质量预警
        sum_row = pd.DataFrame([df.sum(numeric_only=True)])
        df_dirty = pd.concat([df, sum_row], ignore_index=True)
        screened = explorer.screen_factors(df_dirty, 3, [0, 1, 2], make_charts=False)
        self.assertIn("数据质量预警", screened["metrics"])
        self.assertIn("【数据预警】", screened["conclusion"])


if __name__ == "__main__":
    unittest.main()
