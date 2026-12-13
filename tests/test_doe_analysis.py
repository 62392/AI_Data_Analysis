# -*- coding: utf-8 -*-
"""DOE 数据分析测试：合成数据，不依赖 Minitab。

覆盖：因子自动编码、效应/ANOVA 数值、设计分辨度不足时的模型退化、
中心点曲率检验、仿行纯误差与失拟检验、饱和设计的 Lenth 界限、
以及 run_analysis 的完整落盘链路。
"""
from __future__ import annotations

import itertools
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

from src import analysis_core as core  # noqa: E402
from src.doe_analysis import (  # noqa: E402
    _code_factor,
    detect_doe_columns,
    run_doe_analysis,
)


def _columns(factor_names, rows, response_name="响应"):
    """rows: [(a, b, ..., y), ...] → runner 需要的 columns 字典。"""
    data = {}
    for index, name in enumerate(factor_names):
        data[name] = np.array([row[index] for row in rows], dtype=float)
    data[response_name] = np.array([row[-1] for row in rows], dtype=float)
    return data


def _full_factorial(factors, replicates=1, effects=None, noise=0.0, seed=1):
    """生成 2^k 全因子（可重复）的运行数据；effects 为 {项: 系数}。"""
    effects = effects or {}
    rng = np.random.default_rng(seed)
    rows = []
    for combo in itertools.product([-1.0, 1.0], repeat=factors):
        value = sum(effects.get(name, 0.0) * level for name, level in zip("ABCDEF"[:factors], combo))
        interaction = effects.get("AB", 0.0) * combo[0] * combo[1] if factors >= 2 else 0.0
        for _ in range(replicates):
            rows.append((*combo, 10.0 + value + interaction + rng.normal(0.0, noise)))
    return rows


class TestFactorCoding(unittest.TestCase):
    def test_coded_levels_are_kept(self):
        values = np.array([-1.0, 1.0, -1.0, 1.0])
        coded, info = _code_factor("A", values)
        np.testing.assert_allclose(coded, values)
        self.assertTrue(info["coded"])
        self.assertEqual(info["low"], -1.0)
        self.assertEqual(info["high"], 1.0)
        self.assertIsNone(info["mid"])

    def test_center_level_is_kept(self):
        values = np.array([-1.0, 0.0, 1.0])
        coded, info = _code_factor("A", values)
        np.testing.assert_allclose(coded, values)
        self.assertEqual(info["mid"], 0.0)

    def test_uncoded_two_levels_are_mapped(self):
        values = np.array([20.0, 40.0, 20.0, 40.0])
        coded, info = _code_factor("温度", values)
        np.testing.assert_allclose(coded, [-1.0, 1.0, -1.0, 1.0])
        self.assertFalse(info["coded"])
        self.assertEqual((info["low"], info["high"]), (20.0, 40.0))

    def test_uncoded_three_levels_are_mapped(self):
        values = np.array([20.0, 30.0, 40.0])
        coded, info = _code_factor("温度", values)
        np.testing.assert_allclose(coded, [-1.0, 0.0, 1.0])
        self.assertEqual(info["mid"], 30.0)

    def test_non_equidistant_three_levels_rejected(self):
        with self.assertRaises(ValueError):
            _code_factor("温度", np.array([20.0, 25.0, 40.0]))

    def test_more_than_three_levels_rejected(self):
        with self.assertRaises(ValueError):
            _code_factor("温度", np.array([10.0, 20.0, 30.0, 40.0]))

    def test_detect_doe_columns(self):
        frame = pd.DataFrame(
            {
                "标准序": [1, 2, 3, 4],
                "运行序": [4, 3, 2, 1],
                "中心点": [1, 1, 1, 1],
                "区组": [1, 1, 1, 1],
                "A": [-1, 1, -1, 1],
                "B": [-1, -1, 1, 1],
                "C": [-1, 1, 1, -1],
                "响应": [1.0, 2.0, 3.0, 4.0],
            }
        )
        info = detect_doe_columns(frame)
        self.assertEqual(info["factor_candidates"], ["A", "B", "C"])
        self.assertEqual(info["response"], "响应")
        self.assertNotIn("标准序", info["factor_candidates"])

    def test_detect_doe_columns_does_not_guess_uncoded_factors(self):
        frame = pd.DataFrame({"温度": [20, 40, 20, 40], "响应": [1.0, 2.0, 3.0, 4.0]})
        info = detect_doe_columns(frame)
        self.assertEqual(info["factor_candidates"], [])
        self.assertEqual(info["response"], "响应")


class TestDoeAnalysis(unittest.TestCase):
    def _run(self, columns, alpha=0.05, make_charts=False, chart_dir=None):
        return run_doe_analysis(
            None,
            columns,
            {
                "alpha": alpha,
                "make_charts": make_charts,
                "chart_dir": chart_dir or Path(tempfile.gettempdir()) / "doe_test_charts",
            },
        )

    def test_effects_match_known_model(self):
        rows = _full_factorial(
            3,
            replicates=2,
            effects={"A": 3.0, "B": 2.0, "C": -1.5, "AB": 0.8},
            noise=0.3,
            seed=1,
        )
        for _ in range(2):  # 两个中心点
            rows.append((0.0, 0.0, 0.0, 10.0))
        result = self._run(_columns(["A", "B", "C"], rows))

        effects = {
            row[0]: row[1] for row in result["tables"][0]["rows"]
        }
        self.assertAlmostEqual(effects["A"], 6.0, delta=0.5)
        self.assertAlmostEqual(effects["B"], 4.0, delta=0.5)
        self.assertAlmostEqual(effects["C"], -3.0, delta=0.5)
        self.assertAlmostEqual(effects["A×B"], 1.6, delta=0.5)
        self.assertGreater(result["metrics"]["R²"], 0.95)
        for name in ("A", "B", "C", "A×B"):
            self.assertIn(name, result["metrics"]["显著项"])
        self.assertIn("未发现显著曲率", result["metrics"]["曲率检验"])
        self.assertIn("未发现显著失拟", result["metrics"]["失拟检验"])

    def test_uncoded_levels_produce_correct_effects(self):
        rng = np.random.default_rng(7)
        rows = []
        for a_code, b_code in itertools.product([-1.0, 1.0], repeat=2):
            for _ in range(2):
                rows.append(
                    (
                        30.0 + 10.0 * a_code,
                        1.5 + 0.5 * b_code,
                        5.0 + 2.0 * a_code - 1.0 * b_code + rng.normal(0.0, 0.1),
                    )
                )
        result = self._run(_columns(["温度", "压力"], rows))
        effects = {row[0]: row[1] for row in result["tables"][0]["rows"]}
        self.assertAlmostEqual(effects["温度"], 4.0, delta=0.2)
        self.assertAlmostEqual(effects["压力"], -2.0, delta=0.2)
        coding = {row[0]: row for row in result["tables"][2]["rows"]}
        self.assertEqual(coding["温度"][1], 20.0)
        self.assertEqual(coding["温度"][3], 40.0)

    def test_resolution_iv_falls_back_to_main_effects(self):
        rows = []
        for a, b, c in itertools.product([-1.0, 1.0], repeat=3):
            d = a * b * c  # 分辨度 IV 的 4 因子 8 次运行设计
            rows.append((a, b, c, d, 10.0 + 2.0 * a - 1.0 * b + 1.5 * c + 0.5 * d))
        result = self._run(_columns(["A", "B", "C", "D"], rows))
        self.assertEqual(result["metrics"]["模型项数"], 4)
        self.assertIn("仅包含主效应", result["conclusion"])
        effects = {row[0]: row[1] for row in result["tables"][0]["rows"]}
        self.assertAlmostEqual(effects["D"], 1.0, delta=0.01)

    def test_center_points_detect_curvature(self):
        rng = np.random.default_rng(11)
        rows = []
        for a, b in itertools.product([-1.0, 1.0], repeat=2):
            rows.append((a, b, 10.0 + 2.0 * a - 1.0 * b + rng.normal(0.0, 0.05)))
        for _ in range(3):
            rows.append((0.0, 0.0, 15.0 + rng.normal(0.0, 0.05)))
        result = self._run(_columns(["A", "B"], rows))
        self.assertIn("曲率显著", result["metrics"]["曲率检验"])
        self.assertLess(result["metrics"]["曲率 P 值"], 0.01)

    def test_replicates_produce_lack_of_fit_test(self):
        # 3 因子全因子不包含三阶交互，留下 1 个失拟自由度；仿行提供纯误差
        rows = _full_factorial(
            3,
            replicates=2,
            effects={"A": 2.0, "B": -1.0, "C": 0.5, "AB": 0.5},
            noise=0.2,
            seed=5,
        )
        rows.extend([(0.0, 0.0, 0.0, 10.0), (0.0, 0.0, 0.0, 10.1)])  # 中心点
        result = self._run(_columns(["A", "B", "C"], rows))
        self.assertIn("失拟 P 值", result["metrics"])
        self.assertGreaterEqual(result["metrics"]["失拟 P 值"], 0.0)
        self.assertLessEqual(result["metrics"]["失拟 P 值"], 1.0)

    def test_saturated_design_uses_lenth_threshold(self):
        rows = [
            (-1.0, -1.0, 10.0 + 3.0 * -1 - 2.0 * -1 + 1.0),
            (1.0, -1.0, 10.0 + 3.0 * 1 - 2.0 * -1 - 1.0),
            (-1.0, 1.0, 10.0 + 3.0 * -1 - 2.0 * 1 - 1.0),
            (1.0, 1.0, 10.0 + 3.0 * 1 - 2.0 * 1 + 1.0),
        ]
        result = self._run(_columns(["A", "B"], rows))
        self.assertIn("Lenth", result["conclusion"])
        effect_table = result["tables"][0]
        p_index = effect_table["columns"].index("P 值")
        self.assertTrue(all(row[p_index] == "—" for row in effect_table["rows"]))

    def test_charts_are_generated(self):
        rows = _full_factorial(
            3,
            replicates=2,
            effects={"A": 3.0, "B": 2.0, "C": -1.5, "AB": 0.8},
            noise=0.3,
            seed=2,
        )
        with tempfile.TemporaryDirectory() as tmp:
            chart_dir = Path(tmp) / "charts"
            result = self._run(
                _columns(["A", "B", "C"], rows),
                make_charts=True,
                chart_dir=chart_dir,
            )
            self.assertEqual(len(result["charts"]), 3)
            self.assertTrue(all(Path(path).exists() for path in result["charts"]))
            names = {Path(path).name for path in result["charts"]}
            self.assertEqual(
                names, {"doe_pareto.png", "doe_main_effects.png", "doe_interactions.png"}
            )

    def test_too_few_runs_rejected(self):
        with self.assertRaises(ValueError):
            self._run(_columns(["A", "B"], [(-1.0, -1.0, 1.0), (1.0, 1.0, 2.0)]))


class TestRunAnalysisIntegration(unittest.TestCase):
    def _make_excel(self, directory: Path) -> Path:
        rng = np.random.default_rng(3)
        rows = []
        for a, b in itertools.product([-1.0, 1.0], repeat=2):
            for _ in range(2):
                rows.append(
                    (a, b, 20.0 + 4.0 * a - 2.0 * b + 1.0 * a * b + rng.normal(0.0, 0.2))
                )
        rows.extend([(0.0, 0.0, 20.0), (0.0, 0.0, 19.9)])
        path = directory / "doe_data.xlsx"
        pd.DataFrame(rows, columns=["A", "B", "响应"]).to_excel(path, index=False)
        return path

    def test_variable_column_method_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            excel = self._make_excel(tmp_path)
            result = core.run_analysis(
                file=excel,
                sheet=0,
                columns=["A", "B", "响应"],
                method="DOE 试验分析",
                out_root=tmp_path / "reports",
                make_charts=False,
            )
            self.assertEqual(result["method"], "DOE 试验分析")
            self.assertEqual(result["input"]["n"], 10)
            self.assertGreaterEqual(len(result["tables"]), 3)
            self.assertIn("DOE 分析", result["interpretation"]["summary"])
            report_text = Path(result["report_md"]).read_text(encoding="utf-8")
            self.assertIn("详细结果", report_text)
            self.assertIn("方差分析", report_text)
            payload = json.loads(Path(result["result_json"]).read_text(encoding="utf-8"))
            self.assertIn("tables", payload)

    def test_column_count_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            excel = self._make_excel(tmp_path)
            with self.assertRaises(core.AnalysisError):
                core.run_analysis(
                    file=excel,
                    sheet=0,
                    columns=["A", "响应"],
                    method="DOE 试验分析",
                    out_root=tmp_path / "reports",
                )

    def test_registry_exposes_variable_columns(self):
        info = next(
            item for item in core.supported_methods() if item["label"] == "DOE 试验分析"
        )
        self.assertIsNone(info["n_columns"])
        self.assertEqual(info["min_columns"], 3)
        self.assertEqual(info["max_columns"], 12)
        self.assertIn("3–12 列", info["column_requirement"])


if __name__ == "__main__":
    unittest.main()
