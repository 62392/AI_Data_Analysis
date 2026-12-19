# -*- coding: utf-8 -*-
"""Python 引擎方法测试：相关性分析、回归分析（不需要 Minitab）。

运行（项目根目录）：
    .venv\\Scripts\\python.exe -m unittest discover -s tests -v
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src import analysis_core as core  # noqa: E402
from src.methods import (  # noqa: E402
    run_anova,
    run_correlation,
    run_kruskal_wallis,
    run_linear_regression,
    run_mann_whitney,
    run_one_sample_t,
    run_paired_t,
    run_two_sample_t,
)

ALPHA = 0.05


def make_ctx(tmpdir, make_charts=False, params=None):
    return {
        "alpha": ALPHA,
        "chart_dir": Path(tmpdir),
        "make_charts": make_charts,
        "params": dict(params or {}),
    }


class TestCorrelation(unittest.TestCase):
    def test_perfect_positive_correlation(self):
        x = np.arange(1, 11, dtype=float)
        y = 2.0 * x + 5.0
        with tempfile.TemporaryDirectory() as tmp:
            result = run_correlation(None, {"X": x, "Y": y}, make_ctx(tmp))
        self.assertAlmostEqual(result["metrics"]["Pearson 相关系数 r"], 1.0)
        self.assertAlmostEqual(result["metrics"]["Pearson P 值"], 0.0)
        self.assertIn("强正相关", result["conclusion"])
        self.assertIn("显著", result["conclusion"])

    def test_perfect_negative_correlation(self):
        x = np.arange(1, 11, dtype=float)
        y = -3.0 * x + 2.0
        with tempfile.TemporaryDirectory() as tmp:
            result = run_correlation(None, {"X": x, "Y": y}, make_ctx(tmp))
        self.assertAlmostEqual(result["metrics"]["Pearson 相关系数 r"], -1.0)
        self.assertIn("负相关", result["conclusion"])

    def test_make_charts(self):
        x = np.arange(1, 21, dtype=float)
        y = 1.5 * x + np.sin(x)
        with tempfile.TemporaryDirectory() as tmp:
            result = run_correlation(None, {"X": x, "Y": y}, make_ctx(tmp, make_charts=True))
            self.assertTrue(Path(result["charts"][0]).exists())

    def test_too_few_points(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_correlation(None, {"X": np.array([1.0, 2.0]), "Y": np.array([1.0, 2.0])}, make_ctx(tmp))

    def test_constant_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_correlation(
                    None,
                    {"X": np.ones(10), "Y": np.arange(10, dtype=float)},
                    make_ctx(tmp),
                )


class TestRegression(unittest.TestCase):
    def test_recovers_known_line(self):
        rng = np.random.default_rng(7)
        x = np.arange(1, 31, dtype=float)
        y = 3.0 + 2.5 * x + rng.normal(0, 0.5, size=x.size)
        with tempfile.TemporaryDirectory() as tmp:
            result = run_linear_regression(None, {"X": x, "Y": y}, make_ctx(tmp))
        metrics = result["metrics"]
        self.assertEqual(metrics["样本量 N"], 30)
        self.assertAlmostEqual(metrics["截距"], 3.0, delta=0.5)
        self.assertAlmostEqual(metrics["斜率"], 2.5, delta=0.05)
        self.assertGreater(metrics["R²"], 0.99)
        self.assertIn("回归方程", metrics)
        self.assertIn("斜率", result["conclusion"])
        self.assertIn("显著", result["conclusion"])

    def test_no_linear_relationship(self):
        rng = np.random.default_rng(3)
        x = np.arange(1, 21, dtype=float)
        y = rng.normal(0, 1, size=x.size)
        with tempfile.TemporaryDirectory() as tmp:
            result = run_linear_regression(None, {"X": x, "Y": y}, make_ctx(tmp))
        self.assertIn("不显著", result["conclusion"])

    def test_constant_predictor(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_linear_regression(
                    None,
                    {"X": np.ones(10), "Y": np.arange(10, dtype=float)},
                    make_ctx(tmp),
                )


class TestOneSampleT(unittest.TestCase):
    def test_rejects_when_mean_far_from_mu0(self):
        x = np.array([5.1, 5.3, 5.0, 5.4, 5.2, 5.15, 5.05, 5.35, 5.25, 5.12])
        with tempfile.TemporaryDirectory() as tmp:
            result = run_one_sample_t(None, {"数据": x}, make_ctx(tmp, params={"popmean": 4.0}))
        self.assertEqual(result["metrics"]["样本量 N"], 10)
        self.assertLess(result["metrics"]["P 值"], 0.05)
        self.assertIn("拒绝原假设", result["conclusion"])

    def test_does_not_reject_when_mean_equals_mu0(self):
        x = np.array([5.1, 5.0, 4.9, 5.2, 4.8, 5.05, 4.95, 5.1, 4.9, 5.0])
        with tempfile.TemporaryDirectory() as tmp:
            result = run_one_sample_t(None, {"数据": x}, make_ctx(tmp, params={"popmean": 5.0}))
        self.assertGreater(result["metrics"]["P 值"], 0.05)
        self.assertIn("不能拒绝原假设", result["conclusion"])

    def test_chart_generated(self):
        x = np.arange(1, 16, dtype=float) + 3
        with tempfile.TemporaryDirectory() as tmp:
            result = run_one_sample_t(None, {"数据": x}, make_ctx(tmp, make_charts=True))
            self.assertTrue(Path(result["charts"][0]).exists())

    def test_too_few_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_one_sample_t(None, {"数据": np.array([1.0, 2.0])}, make_ctx(tmp))


class TestTwoSampleT(unittest.TestCase):
    def _groups(self):
        rng = np.random.default_rng(5)
        a = rng.normal(0.0, 1.0, 40)
        b = rng.normal(1.5, 1.0, 35)
        return a, b

    def test_detects_difference(self):
        a, b = self._groups()
        with tempfile.TemporaryDirectory() as tmp:
            result = run_two_sample_t(None, {"A组": a, "B组": b}, make_ctx(tmp))
        self.assertLess(result["metrics"]["P 值"], 0.05)
        self.assertIn("拒绝原假设", result["conclusion"])
        self.assertLess(result["metrics"]["均值差"], 0)  # A 显著低于 B

    def test_same_distribution_not_rejected(self):
        rng = np.random.default_rng(9)
        a = rng.normal(0, 1, 40)
        b = rng.normal(0, 1, 40)
        with tempfile.TemporaryDirectory() as tmp:
            result = run_two_sample_t(None, {"A组": a, "B组": b}, make_ctx(tmp))
        self.assertGreater(result["metrics"]["P 值"], 0.05)
        self.assertIn("不能拒绝原假设", result["conclusion"])


class TestPairedT(unittest.TestCase):
    def test_detects_increase(self):
        rng = np.random.default_rng(2)
        before = rng.normal(10, 1, 25)
        after = before + 1.2 + rng.normal(0, 0.2, 25)
        with tempfile.TemporaryDirectory() as tmp:
            result = run_paired_t(None, {"前": before, "后": after}, make_ctx(tmp))
        self.assertLess(result["metrics"]["P 值"], 0.05)
        self.assertIn("显著上升", result["conclusion"])

    def test_too_few_pairs(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_paired_t(
                    None,
                    {"前": np.array([1.0, 2.0]), "后": np.array([1.1, 2.1])},
                    make_ctx(tmp),
                )


class TestAnova(unittest.TestCase):
    def _data(self):
        rng = np.random.default_rng(13)
        response = np.concatenate(
            [rng.normal(10, 1, 20), rng.normal(12, 1, 20), rng.normal(14, 1, 20)]
        )
        factor = np.array(["A"] * 20 + ["B"] * 20 + ["C"] * 20, dtype=object)
        return response, factor

    def test_detects_group_difference(self):
        response, factor = self._data()
        with tempfile.TemporaryDirectory() as tmp:
            result = run_anova(None, {"响应": response, "分组": factor}, make_ctx(tmp))
        metrics = result["metrics"]
        self.assertEqual(metrics["分组数"], 3)
        self.assertEqual(metrics["总样本量 N"], 60)
        self.assertLess(metrics["P 值"], 0.05)
        self.assertGreater(metrics["效应量 η²"], 0.3)
        self.assertIn("Levene 方差齐性 P 值", metrics)
        self.assertIn("Tukey HSD 显著组对", metrics)
        self.assertTrue(result["tables"])
        self.assertIn("Tukey HSD", result["tables"][0]["title"])
        self.assertEqual(len(result["tables"][0]["rows"]), 3)
        self.assertIn("拒绝原假设", result["conclusion"])

    def test_single_group_rejected(self):
        response = np.arange(10, dtype=float)
        factor = np.array(["A"] * 10, dtype=object)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_anova(None, {"响应": response, "分组": factor}, make_ctx(tmp))


class TestNonparametricMethods(unittest.TestCase):
    def test_mann_whitney_detects_shift_and_charts(self):
        rng = np.random.default_rng(21)
        a = rng.exponential(scale=1.0, size=25)
        b = rng.exponential(scale=1.0, size=25) + 3.0
        with tempfile.TemporaryDirectory() as tmp:
            result = run_mann_whitney(
                None, {"组A": a, "组B": b}, make_ctx(tmp, make_charts=True)
            )
            self.assertTrue(Path(result["charts"][0]).exists())
        self.assertLess(result["metrics"]["P 值"], 0.05)
        self.assertIn("拒绝原假设", result["conclusion"])
        self.assertLess(result["metrics"]["效应量（秩双列相关 r）"], 0)

    def test_mann_whitney_too_few_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_mann_whitney(
                    None, {"A": np.array([1.0, 2.0]), "B": np.array([3.0, 4.0])}, make_ctx(tmp)
                )

    def test_kruskal_wallis_detects_difference_and_charts(self):
        rng = np.random.default_rng(31)
        response = np.concatenate(
            [rng.exponential(1.0, 15), rng.exponential(1.0, 15) + 3.0, rng.exponential(1.0, 15) + 6.0]
        )
        factor = np.array(["低"] * 15 + ["中"] * 15 + ["高"] * 15, dtype=object)
        with tempfile.TemporaryDirectory() as tmp:
            result = run_kruskal_wallis(
                None, {"响应": response, "分组": factor}, make_ctx(tmp, make_charts=True)
            )
            self.assertTrue(Path(result["charts"][0]).exists())
        self.assertEqual(result["metrics"]["分组数"], 3)
        self.assertLess(result["metrics"]["P 值"], 0.05)
        self.assertGreater(result["metrics"]["效应量 ε²"], 0.3)
        self.assertIn("拒绝原假设", result["conclusion"])

    def test_kruskal_wallis_single_group_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_kruskal_wallis(
                    None,
                    {"响应": np.arange(8, dtype=float), "分组": np.array(["A"] * 8, dtype=object)},
                    make_ctx(tmp),
                )


class TestCoreExcelIntegration(unittest.TestCase):
    """走完整 Excel → core → runner → 图表/报告链路（纯 Python，不需要 Minitab）。"""

    def _build_excel(self, tmpdir: Path) -> Path:
        path = tmpdir / "pair.xlsx"
        x = [1, 2, 3, 4, 5, 6, 7, 8]
        y = [2.0, 4.1, 5.8, None, 10.1, 12.0, 13.9, 16.0]  # 第 4 行缺失
        pd.DataFrame({"X": x, "Y": y}).to_excel(path, index=False, sheet_name="数据")
        return path

    def test_correlation_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            excel = self._build_excel(tmp_path)
            result = core.run_analysis(
                file=excel,
                sheet="数据",
                columns=["X", "Y"],
                method="相关性分析",
                out_root=tmp_path / "reports",
            )
            # 缺失行被成对剔除：8 → 7
            self.assertEqual(result["input"]["n"], 7)
            self.assertIn("Pearson 相关系数 r", result["metrics"])
            self.assertTrue(Path(result["charts"][0]).exists())
            self.assertTrue(Path(result["report_md"]).exists())
            self.assertTrue(Path(result["result_json"]).exists())

    def test_regression_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            excel = self._build_excel(tmp_path)
            result = core.run_analysis(
                file=excel,
                sheet="数据",
                columns=["X", "Y"],
                method="回归分析",
                out_root=tmp_path / "reports",
            )
            self.assertEqual(result["input"]["n"], 7)
            self.assertIn("R²", result["metrics"])
            self.assertEqual(len(result["charts"]), 3)
            self.assertTrue(all(Path(p).exists() for p in result["charts"]))

    def test_anova_end_to_end_with_category_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            path = tmp_path / "anova.xlsx"
            pd.DataFrame(
                {
                    "响应": [10, 11, 10.5, 12, 13, 12.5, 14, 15, 14.5, None],
                    "分组": ["A", "A", "A", "B", "B", "B", "C", "C", "C", "A"],
                }
            ).to_excel(path, index=False)
            result = core.run_analysis(
                file=path,
                sheet="Sheet1",
                columns=["响应", "分组"],
                method="单因素方差分析",
                out_root=tmp_path / "reports",
            )
            self.assertEqual(result["input"]["n"], 9)  # 缺失响应行被剔除
            self.assertEqual(result["metrics"]["分组数"], 3)
            self.assertTrue(Path(result["charts"][0]).exists())

    def test_one_sample_t_with_param_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            excel = self._build_excel(tmp_path)
            result = core.run_analysis(
                file=excel,
                sheet="数据",
                columns=["X"],
                method="单样本 t 检验",
                params={"popmean": 4.0},
                out_root=tmp_path / "reports",
            )
            self.assertEqual(result["params"]["popmean"], 4.0)
            self.assertIn("原假设均值 μ0", result["metrics"])
            report = Path(result["report_md"]).read_text(encoding="utf-8")
            self.assertIn("popmean = 4", report)

    def test_unknown_param_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            excel = self._build_excel(tmp_path)
            with self.assertRaises(core.AnalysisError):
                core.run_analysis(
                    file=excel,
                    sheet="数据",
                    columns=["X"],
                    method="单样本 t 检验",
                    params={"not_a_param": 1.0},
                    out_root=tmp_path / "reports",
                )

    def test_wrong_column_count_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            excel = self._build_excel(tmp_path)
            with self.assertRaises(core.AnalysisError):
                core.run_analysis(
                    file=excel,
                    sheet="数据",
                    columns=["X"],
                    method="回归分析",
                    out_root=tmp_path / "reports",
                )

    def test_custom_alpha_updates_ci_label(self):
        x = np.array([5.1, 5.3, 5.0, 5.4, 5.2, 5.15, 5.05, 5.35, 5.25, 5.12])
        with tempfile.TemporaryDirectory() as tmp:
            result = run_one_sample_t(
                None,
                {"数据": x},
                {"alpha": 0.01, "chart_dir": Path(tmp), "make_charts": False, "params": {"popmean": 4.0}},
            )
        self.assertIn("99% 置信区间", result["metrics"])
        self.assertNotIn("95% 置信区间", result["metrics"])
        self.assertIn("99% 置信区间", result["conclusion"])

    def test_run_analysis_reuses_in_memory_dataframe(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            df = pd.DataFrame({"X": [1.0, 2.0, 3.0, 4.0], "Y": [2.0, 4.0, 6.0, 8.0]})
            result = core.run_analysis(
                file="in_memory.xlsx",
                sheet="Sheet1",
                columns=["X", "Y"],
                method="相关性分析",
                out_root=tmp_path / "reports",
                make_charts=False,
                interpret=False,
                dataframe=df,
            )
            self.assertEqual(result["input"]["n"], 4)
            self.assertAlmostEqual(result["metrics"]["Pearson 相关系数 r"], 1.0)

    def test_csv_utf8_and_gbk_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            df = pd.DataFrame({"温度": [10, 20, 30, 40, 50], "强度": [12.1, 21.8, 32.0, 41.9, 52.2]})
            for name, encoding in (("utf8.csv", "utf-8-sig"), ("gbk.csv", "gbk")):
                csv_file = tmp_path / name
                df.to_csv(csv_file, index=False, encoding=encoding)
                self.assertEqual(core.list_sheets(csv_file), ["CSV"])
                result = core.run_analysis(
                    file=csv_file,
                    sheet="CSV",
                    columns=["温度", "强度"],
                    method="相关性分析",
                    out_root=tmp_path / "reports",
                    make_charts=False,
                    interpret=False,
                )
                self.assertEqual(result["input"]["n"], 5)
                self.assertGreater(result["metrics"]["Pearson 相关系数 r"], 0.99)

    def test_custom_header_row_excel_and_csv(self):
        import openpyxl

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # 模拟带合并大标题行（第 1 行）+ 真实表头（第 2 行）的 Excel
            xlsx = tmp_path / "banner.xlsx"
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "data"
            ws.append(["数据收集记录表", None, None])
            ws.append(["序列", "温度", "厚度"])
            for i in range(1, 6):
                ws.append([i, 170 + i * 2, 10.0 + i * 0.5])
            wb.save(xlsx)

            df_default = core.read_sheet(xlsx, "data", header_row=1)
            self.assertEqual(core.suggest_header_row(df_default, 1), 2)

            cols = core.list_columns(xlsx, "data", header_row=2)
            self.assertEqual([c["name"] for c in cols], ["序列", "温度", "厚度"])

            res = core.run_analysis(
                file=xlsx,
                sheet="data",
                columns=["温度", "厚度"],
                method="相关性分析",
                header_row=2,
                out_root=tmp_path / "reports",
                make_charts=False,
                interpret=False,
            )
            self.assertEqual(res["input"]["header_row"], 2)
            self.assertEqual(res["input"]["n"], 5)
            self.assertGreater(res["metrics"]["Pearson 相关系数 r"], 0.99)

            # CSV 同样支持 header_row=2
            csv_file = tmp_path / "banner.csv"
            csv_file.write_text("报表总标题,,\nX,Y,分组\n1,2,A\n2,4,A\n3,6,B\n", encoding="utf-8-sig")
            df_csv = core.read_sheet(csv_file, "CSV", header_row=2)
            self.assertEqual(list(df_csv.columns), ["X", "Y", "分组"])
            self.assertEqual(len(df_csv), 3)

            with self.assertRaises(core.AnalysisError):
                core.read_sheet(csv_file, "CSV", header_row=0)


if __name__ == "__main__":
    unittest.main()
