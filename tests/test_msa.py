# -*- coding: utf-8 -*-
"""MSA（Gage R&R）runner 测试：用真实 Minitab fixture 做假桥接，不需要启动 Minitab。"""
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

from src.methods import run_gage_rr  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
META = json.loads((FIXTURES / "fixture_meta.json").read_text(encoding="utf-8"))
PARTS = META["gage_parts"]
OPERS = META["gage_opers"]
MEASURES = META["gage_measures"]

COLUMNS = {"部件": np.array(PARTS), "操作员": np.array(OPERS), "测量值": np.array(MEASURES)}


def make_ctx(tmpdir, params=None, make_charts=False):
    return {
        "alpha": 0.05,
        "chart_dir": Path(tmpdir),
        "make_charts": make_charts,
        "params": dict(params or {}),
    }


class FakeBridge:
    def __init__(self):
        self.gage = json.loads(
            (FIXTURES / "gage_expected.json").read_text(encoding="utf-8")
        )
        self.written = None
        self.calls = []

    def set_columns(self, columns):
        self.written = {column: list(values) for column, values in columns.items()}

    def gage_rr(self, parts_column=1, opers_column=2, response_column=3, studyvar=6):
        self.calls.append((parts_column, opers_column, response_column, studyvar))
        return dict(self.gage), "gage-raw"


class TestGageRRRunner(unittest.TestCase):
    def test_metrics_from_minitab_fixture(self):
        bridge = FakeBridge()
        with tempfile.TemporaryDirectory() as tmp:
            result = run_gage_rr(bridge, COLUMNS, make_ctx(tmp, params={"studyvar": 6}))
        self.assertEqual(bridge.calls[0], (1, 2, 3, 6.0))
        self.assertEqual(len(bridge.written[1]), len(MEASURES))
        metrics = result["metrics"]
        self.assertEqual(metrics["部件数"], 10)
        self.assertEqual(metrics["操作员数"], 3)
        self.assertEqual(metrics["重复测量次数"], 3)
        self.assertAlmostEqual(metrics["%研究变异（GRR）"], 16.011, places=3)
        self.assertAlmostEqual(metrics["%贡献（GRR）"], 2.563, places=3)
        self.assertEqual(metrics["可区分类别数 NDC"], 8)
        self.assertIn("测量系统", result["conclusion"])
        self.assertIn("可接受", result["conclusion"])

    def test_chart_generated(self):
        bridge = FakeBridge()
        with tempfile.TemporaryDirectory() as tmp:
            result = run_gage_rr(
                bridge, COLUMNS, make_ctx(tmp, params={"studyvar": 6}, make_charts=True)
            )
            self.assertEqual(len(result["charts"]), 3)
            self.assertTrue(all(Path(p).exists() for p in result["charts"]))

    def test_unbalanced_data_rejected(self):
        columns = {
            "部件": np.array(PARTS[:-1]),
            "操作员": np.array(OPERS[:-1]),
            "测量值": np.array(MEASURES[:-1]),
        }
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_gage_rr(FakeBridge(), columns, make_ctx(tmp))

    def test_single_operator_rejected(self):
        mask = [oper == 1 for oper in OPERS]
        columns = {
            "部件": np.array(PARTS)[mask],
            "操作员": np.array(OPERS)[mask],
            "测量值": np.array(MEASURES)[mask],
        }
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_gage_rr(FakeBridge(), columns, make_ctx(tmp))

    def test_single_trial_rejected(self):
        # 每个 部件×操作员 只保留 1 次测量
        seen = set()
        keep = []
        for part, oper in zip(PARTS, OPERS):
            key = (part, oper)
            if key not in seen:
                seen.add(key)
                keep.append(True)
            else:
                keep.append(False)
        columns = {
            "部件": np.array(PARTS)[keep],
            "操作员": np.array(OPERS)[keep],
            "测量值": np.array(MEASURES)[keep],
        }
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_gage_rr(FakeBridge(), columns, make_ctx(tmp))


if __name__ == "__main__":
    unittest.main()
