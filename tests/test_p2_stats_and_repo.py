# -*- coding: utf-8 -*-
"""P2 测试：多元回归混合建模（GLM/ANCOVA）、多因子筛查 BH-FDR 校正、.gitattributes 行尾规范。"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy import stats as scipy_stats  # noqa: E402

from src import analysis_core as core  # noqa: E402
from src import explorer  # noqa: E402
from src import planner  # noqa: E402


class TestBenjaminiHochbergFDR(unittest.TestCase):
    def test_bh_matches_scipy_and_edge_cases(self):
        raw = [0.001, 0.008, 0.039, 0.041, 0.20, 0.50]
        got = explorer._benjamini_hochberg(raw)
        expected = scipy_stats.false_discovery_control(raw, method="bh").tolist()
        for g, e in zip(got, expected):
            self.assertAlmostEqual(g, e, places=10)
        # 顺序打乱时对应位置仍一致
        perm = [0.50, 0.008, 0.20, 0.001, 0.041, 0.039]
        got_perm = explorer._benjamini_hochberg(perm)
        exp_perm = scipy_stats.false_discovery_control(perm, method="bh").tolist()
        for g, e in zip(got_perm, exp_perm):
            self.assertAlmostEqual(g, e, places=10)
        # 单元素与空列表
        self.assertEqual(explorer._benjamini_hochberg([]), [])
        self.assertEqual(explorer._benjamini_hochberg([0.03]), [0.03])

    def test_screen_factors_flags_fdr_marginal_false_positives(self):
        rng = np.random.default_rng(2026)
        n = 60
        x_true = rng.normal(0.0, 1.0, size=n)
        y = 2.0 * x_true + rng.normal(0.0, 0.4, size=n)
        y_unit = (y - y.mean()) / np.linalg.norm(y - y.mean())

        # 构造 1 个精确边缘相关因子（r=0.28 -> n=60 时原始 P≈0.030 <= 0.05，经 13 因子 BH 校正后 q≈0.195 > 0.05）
        z = rng.normal(0.0, 1.0, size=n)
        z = z - z.mean()
        z_orth = z - np.dot(z, y_unit) * y_unit
        z_orth = z_orth / np.linalg.norm(z_orth)
        r_target = 0.28
        x_marginal = r_target * y_unit + np.sqrt(1.0 - r_target**2) * z_orth

        data: dict[str, np.ndarray] = {"真实驱动": x_true, "边缘噪声": x_marginal}
        # 构造 11 个与 Y 严格正交的无关因子（P=1.0）
        for idx in range(1, 12):
            v = rng.normal(0.0, 1.0, size=n)
            v = v - v.mean()
            v = v - np.dot(v, y_unit) * y_unit
            data[f"噪声_{idx}"] = v
        data["Y"] = y
        df = pd.DataFrame(data)
        factor_cols = [c for c in df.columns if c != "Y"]

        with tempfile.TemporaryDirectory() as tmp:
            res = explorer.screen_factors(
                df,
                target_col="Y",
                factor_cols=factor_cols,
                alpha=0.05,
                chart_dir=Path(tmp),
                make_charts=True,
            )
            self.assertEqual(len(res["charts"]), 1)
            self.assertTrue(Path(res["charts"][0]).is_file())

        self.assertEqual(res["metrics"]["显著因子数"], 2)
        self.assertEqual(res["metrics"]["FDR 显著因子数"], 1)
        self.assertIn("多重检验提示", res["metrics"])
        self.assertIn("FDR 校正 P", res["tables"][0]["columns"])

        status_by_factor = {row[1]: row[-1] for row in res["tables"][0]["rows"]}
        self.assertEqual(status_by_factor["真实驱动"], "显著（FDR 通过）")
        self.assertEqual(status_by_factor["边缘噪声"], "边缘显著（仅原始 P≤α）")
        self.assertEqual(status_by_factor["噪声_1"], "不显著")
        self.assertIn("Benjamini-Hochberg", res["conclusion"])


class TestMixedMultipleRegressionANCOVA(unittest.TestCase):
    def _make_ancova_df(self) -> pd.DataFrame:
        rng = np.random.default_rng(77)
        n = 75
        machines = np.array(["M1"] * 25 + ["M2"] * 25 + ["M3"] * 25)
        shifts = np.tile(["早班", "晚班", "早班"], 25)
        temp = rng.normal(180.0, 4.0, size=n)
        noise_flow = rng.normal(50.0, 8.0, size=n)
        const_line = np.array(["L1"] * n)
        m_eff = np.where(machines == "M1", 0.0, np.where(machines == "M2", 1.8, 3.6))
        y = 10.0 + 0.25 * (temp - 180.0) + m_eff + rng.normal(0.0, 0.25, size=n)
        return pd.DataFrame(
            {
                "机台": machines,
                "班次": shifts,
                "温度": temp,
                "无关流量": noise_flow,
                "固定产线": const_line,
                "厚度": y,
            }
        )

    def test_mixed_numeric_and_categorical_regression_ancova(self):
        df = self._make_ancova_df()
        with tempfile.TemporaryDirectory() as tmp:
            res = core.run_analysis(
                file="ancova.xlsx",
                sheet="Sheet1",
                columns=["机台", "班次", "温度", "无关流量", "固定产线", "厚度"],
                method="多元线性回归",
                out_root=Path(tmp) / "reports",
                make_charts=True,
                interpret=True,
                dataframe=df,
            )
            self.assertEqual(res["metrics"]["自变量数"], 4)
            self.assertEqual(res["metrics"]["回归项数（含虚拟变量）"], 5)
            self.assertEqual(res["metrics"]["剔除常数列"], ["固定产线"])
            self.assertIn("机台=M1", res["metrics"]["分类基准水平"])
            self.assertEqual(set(res["metrics"]["显著因子"]), {"机台", "温度"})
            self.assertGreater(res["metrics"]["R²"], 0.95)
            self.assertEqual(len(res["tables"]), 2)
            self.assertIn("Type II ANCOVA", res["tables"][1]["title"])
            self.assertEqual(len(res["charts"]), 2)
            self.assertTrue(all(Path(p).is_file() for p in res["charts"]))
            self.assertIn("基准水平", " ".join(res["interpretation"]["highlights"]))

            # 验证系数表中虚拟变量偏移量接近真值（M2≈+1.8, M3≈+3.6, 温度≈+0.25）
            coef_by_term = {row[0]: row[1] for row in res["tables"][0]["rows"]}
            self.assertAlmostEqual(coef_by_term["温度"], 0.25, delta=0.05)
            self.assertAlmostEqual(coef_by_term["机台[M2]"], 1.8, delta=0.25)
            self.assertAlmostEqual(coef_by_term["机台[M3]"], 3.6, delta=0.25)

    def test_high_cardinality_categorical_guard_raises_clear_error(self):
        rng = np.random.default_rng(5)
        n = 30
        df = pd.DataFrame(
            {
                "批号": [f"LOT-{i % 15:02d}" for i in range(n)],
                "温度": rng.normal(100, 5, size=n),
                "厚度": rng.normal(10, 1, size=n),
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError) as ctx:
                core.run_analysis(
                    file="lots.xlsx",
                    sheet="Sheet1",
                    columns=["批号", "温度", "厚度"],
                    method="多元线性回归",
                    out_root=Path(tmp) / "reports",
                    make_charts=False,
                    interpret=False,
                    dataframe=df,
                )
            self.assertIn("超过上限 12 类", str(ctx.exception))

    def test_planner_recommends_mixed_multireg_for_numeric_plus_category(self):
        df = self._make_ancova_df()
        plan = planner.recommend_plan(df, target_col=5, factor_cols=[0, 2])
        by_id = {a["id"]: a for a in plan["analyses"]}
        self.assertIn("多元线性回归", by_id)
        self.assertTrue(by_id["多元线性回归"]["recommended"])
        self.assertEqual(by_id["多元线性回归"]["columns"], [0, 2, 5])

    def test_classic_tab_allows_category_factors_for_multireg_only(self):
        try:
            from PySide6.QtCore import Qt
            from PySide6.QtWidgets import QApplication
            from workbench_qt import QtWorkbench
        except ImportError:
            self.skipTest("PySide6 optional dependency is not installed")

        _app = QApplication.instance() or QApplication([])
        window = QtWorkbench()
        window.df = self._make_ancova_df()
        window.scope_df = window.df.copy()
        window.file_path = "ancova.xlsx"
        window.sheet = "Sheet1"
        window.update_scope_view()

        window.method_combo.setCurrentText("多元线性回归")
        factor_indices = {
            window.factor_list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(window.factor_list.count())
        }
        resp_indices = {
            window.response_combo.itemData(i)
            for i in range(window.response_combo.count())
        }
        # 分类列（0: 机台, 1: 班次）出现在自变量列表中，但绝不能进入数值因变量下拉框
        self.assertIn(0, factor_indices)
        self.assertIn(1, factor_indices)
        self.assertNotIn(0, resp_indices)
        self.assertNotIn(1, resp_indices)
        self.assertIn(5, resp_indices)

        # 切换到 DOE 试验分析后，自变量列表仍仅保留数值列
        window.method_combo.setCurrentText("DOE 试验分析")
        doe_factor_indices = {
            window.factor_list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(window.factor_list.count())
        }
        self.assertNotIn(0, doe_factor_indices)
        self.assertNotIn(1, doe_factor_indices)
        self.assertIn(2, doe_factor_indices)
        window.close()


class TestRepoGitAttributes(unittest.TestCase):
    def test_gitattributes_enforces_lf_for_python_and_crlf_for_bat(self):
        attr_file = ROOT / ".gitattributes"
        self.assertTrue(attr_file.is_file())

        proc = subprocess.run(
            ["git", "check-attr", "eol", "--", "src/analysis_core.py", "start.bat"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        self.assertTrue(any("src/analysis_core.py: eol: lf" in line for line in lines), lines)
        self.assertTrue(any("start.bat: eol: crlf" in line for line in lines), lines)

        bat_bytes = (ROOT / "start.bat").read_bytes()
        self.assertGreater(bat_bytes.count(b"\r\n"), 0)
        self.assertEqual(bat_bytes.replace(b"\r\n", b"").count(b"\n"), 0)


if __name__ == "__main__":
    unittest.main()
