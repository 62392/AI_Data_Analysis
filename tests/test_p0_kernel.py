# -*- coding: utf-8 -*-
"""P0 内核加固测试：Minitab→Python 自动降级、图表线程安全、统一执行管道与 Schema 一致性。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src import analysis_core as core  # noqa: E402
from src import charts  # noqa: E402
from src import explorer  # noqa: E402
from src.mtb_bridge import BridgeError  # noqa: E402
from src.python_bridge import PythonStatsBridge  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
META = json.loads((FIXTURES / "fixture_meta.json").read_text(encoding="utf-8"))
CAP_EXP = json.loads((FIXTURES / "capa_expected.json").read_text(encoding="utf-8"))
XBAR_EXP = json.loads((FIXTURES / "xbar_r.json").read_text(encoding="utf-8"))
IMR_EXP = json.loads((FIXTURES / "imr.json").read_text(encoding="utf-8"))


class TestPythonStatsBridgeAccuracy(unittest.TestCase):
    def test_describe_and_normality_match_minitab_gold(self):
        bridge = PythonStatsBridge()
        bridge.set_column([12, 15, 18, 20, 22, 25, 28, 30, 35, 40], 1)
        desc, _ = bridge.describe(1)
        self.assertEqual(desc["N"], 10)
        self.assertAlmostEqual(desc["Mean"], 24.5, places=6)
        self.assertAlmostEqual(desc["StDev"], 8.872554, places=5)

        p_norm, _ = bridge.normality(1)
        self.assertEqual(p_norm["p_text"], "0.968")

        rng = np.random.default_rng(42)
        bridge.set_column([round(float(x), 6) for x in rng.exponential(1.0, 50)], 1)
        p_non, _ = bridge.normality(1)
        self.assertEqual(p_non["p_text"], "<0.005")
        self.assertTrue(p_non["is_upper_bound"])

    def test_capability_spc_and_gage_rr_match_minitab_fixtures(self):
        bridge = PythonStatsBridge()
        bridge.set_column(META["cap_values"], 1)
        cap, _ = bridge.capability(1, lsl=44, usl=56, target=50, subgroup=1)
        self.assertAlmostEqual(cap["PP"], CAP_EXP["PP"], places=5)
        self.assertAlmostEqual(cap["PPK"], CAP_EXP["PPK"], places=5)
        self.assertAlmostEqual(cap["SDO"], CAP_EXP["SDO"], places=5)
        self.assertAlmostEqual(cap["CP"], CAP_EXP["CP"], places=3)
        self.assertAlmostEqual(cap["CPK"], CAP_EXP["CPK"], places=3)

        bridge.set_column(META["spc_values"], 1)
        xb = bridge.xbar_r(1, subgroup=5)
        self.assertAlmostEqual(xb["center"][0], XBAR_EXP["center"][0], places=4)
        self.assertAlmostEqual(xb["limits"][1], XBAR_EXP["limits"][1], places=3)

        im = bridge.imr(1)
        self.assertAlmostEqual(im["center"][0], IMR_EXP["center"][0], places=4)
        self.assertAlmostEqual(im["limits"][1], IMR_EXP["limits"][1], places=2)

        rng_gage = np.random.default_rng(2026)
        true_values = np.round(rng_gage.normal(50, 5, 10), 4)
        parts, opers, measures = [], [], []
        for part in range(10):
            for oper in range(3):
                bias = (oper - 1) * 0.4
                for _ in range(3):
                    parts.append(part + 1)
                    opers.append(oper + 1)
                    measures.append(round(float(true_values[part] + bias + rng_gage.normal(0, 0.6)), 4))
        bridge.set_columns({1: parts, 2: opers, 3: measures})
        gage, _ = bridge.gage_rr(1, 2, 3, studyvar=6.0)
        self.assertEqual(gage["distinct_categories"], 8)
        self.assertAlmostEqual(gage["Total Gage R&R"]["pct_study_var"], 16.011, delta=0.5)


class TestAutoFallbackAndUnifiedPipeline(unittest.TestCase):
    def test_run_analysis_auto_falls_back_when_minitab_unavailable(self):
        df = pd.DataFrame({"测量值": META["cap_values"]})
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(core, "MinitabBridge", side_effect=BridgeError("未安装 Minitab")):
                res = core.run_analysis(
                    file="demo.xlsx",
                    sheet="Sheet1",
                    columns=["测量值"],
                    method="过程能力分析",
                    params={"lsl": 44, "usl": 56, "target": 50},
                    dataframe=df,
                    out_root=Path(tmp) / "reports",
                    make_charts=True,
                    engine_mode="auto",
                )
            self.assertEqual(res["engine"], "Python (Fallback)")
            self.assertAlmostEqual(res["metrics"]["Ppk"], CAP_EXP["PPK"], places=4)
            self.assertEqual(len(res["charts"]), 2)
            self.assertTrue(all(Path(p).is_file() for p in res["charts"]))

            # 严格 Minitab 模式下不可用时必须报错
            with mock.patch.object(core, "MinitabBridge", side_effect=BridgeError("未安装 Minitab")):
                with self.assertRaises(core.AnalysisError):
                    core.run_analysis(
                        file="demo.xlsx",
                        sheet="Sheet1",
                        columns=["测量值"],
                        method="正态性检验",
                        dataframe=df,
                        out_root=Path(tmp) / "reports",
                        make_charts=False,
                        engine_mode="minitab",
                    )

    def test_execute_plan_auto_fallback_header_row_and_chart_selection_respected(self):
        rng = np.random.default_rng(7)
        df = pd.DataFrame(
            {
                "X1": rng.normal(10, 1, 30),
                "X2": rng.normal(20, 2, 30),
                "Y": rng.normal(50, 1.5, 30),
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(core, "MinitabBridge", side_effect=BridgeError("无 Minitab")):
                res = explorer.execute_plan(
                    df,
                    selected_analyses=[
                        {
                            "id": "screen_factors",
                            "label": "多因子关键原因筛查（Y-X Screening）",
                            "kind": "screening",
                            "engine": "python",
                            "columns": [2, 0, 1],
                        },
                        {
                            "id": "正态性检验",
                            "label": "Anderson-Darling 正态性检验",
                            "kind": "method",
                            "engine": "minitab",
                            "columns": [2],
                        },
                    ],
                    # 显式只选 corr_r_p_bar，不选 screening_pareto → 不应强行生成 screening_pareto.png
                    selected_charts=[
                        {
                            "id": "corr_r_p_bar",
                            "label": "各因素与 Y 的相关系数 r & P 值对照图",
                            "config": {"target": 2, "factors": [0, 1]},
                        }
                    ],
                    target_col=2,
                    file="demo.xlsx",
                    sheet="data",
                    header_row=2,
                    out_root=Path(tmp) / "reports",
                    engine_mode="auto",
                )
            self.assertEqual(res["input"]["header_row"], 2)
            self.assertIn("Python (Fallback)", res["engine"])
            stems = {Path(p).stem for p in res["charts"]}
            self.assertIn("corr_r_p_bar", stems)
            self.assertNotIn("screening_pareto", stems)
            self.assertTrue(Path(res["report_md"]).is_file())
            self.assertTrue(Path(res["result_json"]).is_file())


class TestChartsThreadSafety(unittest.TestCase):
    def test_concurrent_chart_rendering_produces_valid_pngs_without_leaking_figures(self):
        rng = np.random.default_rng(99)
        x = rng.normal(10, 2, 40)
        y = 2.0 * x + rng.normal(0, 1, 40)

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)

            def _job(idx: int) -> str:
                if idx % 3 == 0:
                    return charts.histogram_fit_figure(x, {"column": f"X{idx}"}, tdir / f"hist_{idx}.png")
                if idx % 3 == 1:
                    return charts.correlation_figure(
                        x, y, {"x_name": "X", "y_name": "Y", "n": 40, "r": 0.9, "p": 1e-6}, tdir / f"corr_{idx}.png"
                    )
                return charts.corr_r_p_bar_figure(
                    [
                        {"factor": "氨气流量", "r": 0.74, "p_value": 1e-6, "n": 40},
                        {"factor": "挤出速度", "r": -0.51, "p_value": 0.001, "n": 40},
                    ],
                    {"target_name": "CT", "alpha": 0.05},
                    tdir / f"rp_{idx}.png",
                )

            with ThreadPoolExecutor(max_workers=6) as pool:
                paths = list(pool.map(_job, range(12)))

            self.assertEqual(len(paths), 12)
            for p in paths:
                fp = Path(p)
                self.assertTrue(fp.is_file())
                self.assertGreater(fp.stat().st_size, 2000)
            self.assertEqual(plt.get_fignums(), [])


if __name__ == "__main__":
    unittest.main()
