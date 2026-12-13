# -*- coding: utf-8 -*-
"""DOE 设计生成测试：用真实 Minitab fixture 做假桥接，不需要启动 Minitab。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from src.doe import create_design, parse_design_summary  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
DESIGN_FIXTURE = json.loads(
    (FIXTURES / "doe_design.json").read_text(encoding="utf-8")
)


class FakeBridge:
    def __init__(self):
        self.calls = []
        self.fixture = DESIGN_FIXTURE

    def create_factorial_design(self, **kwargs):
        self.calls.append(kwargs)
        return dict(self.fixture)


class TestSummaryParser(unittest.TestCase):
    def test_full_factorial_summary(self):
        summary = parse_design_summary(DESIGN_FIXTURE["summary_text"])
        self.assertEqual(summary["因子数"], 3)
        self.assertEqual(summary["试验次数"], 18)
        self.assertEqual(summary["仿行"], 2)
        self.assertEqual(summary["区组"], 1)
        self.assertEqual(summary["中心点"], 2)

    def test_fractional_summary(self):
        text = (
            "设计摘要\r\n\r\n因子:    4   基本设计:     4, 8   分辨度:    IV\r\n"
            "试验次数:  8   仿行:          1   实施部分:  1/2\r\n"
            "区组:    1   中心点（合计）:     0\r\n"
            "设计生成元: D = ABC\r\n"
        )
        summary = parse_design_summary(text)
        self.assertEqual(summary["因子数"], 4)
        self.assertEqual(summary["试验次数"], 8)
        self.assertEqual(summary["分辨度"], "IV")
        self.assertEqual(summary["实施部分"], "1/2")
        self.assertEqual(summary["设计生成元"], "D = ABC")


class TestCreateDesign(unittest.TestCase):
    def test_creates_excel_and_report(self):
        bridge = FakeBridge()
        with tempfile.TemporaryDirectory() as tmp:
            result = create_design(
                factors=3,
                replicates=2,
                center_points=2,
                randomize=True,
                randomize_base=123,
                bridge=bridge,
                out_root=Path(tmp),
            )
            self.assertEqual(bridge.calls[0]["factors"], 3)
            self.assertEqual(bridge.calls[0]["replicates"], 2)
            self.assertEqual(bridge.calls[0]["center_points"], 2)
            self.assertEqual(bridge.calls[0]["randomize_base"], 123)

            self.assertEqual(len(result["rows"]), 18)
            self.assertEqual(result["factor_names"], ["A", "B", "C"])
            self.assertEqual(result["summary"]["试验次数"], 18)
            xlsx = Path(result["xlsx_path"])
            self.assertTrue(xlsx.exists())
            frame = pd.read_excel(xlsx, sheet_name="DOE设计")
            self.assertEqual(len(frame), 18)
            self.assertIn("响应", frame.columns)
            self.assertIn("标准序", frame.columns)
            report_text = Path(result["report_md"]).read_text(encoding="utf-8")
            self.assertIn("DOE 试验设计", report_text)
            self.assertIn("运行表", report_text)

    def test_invalid_factor_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                create_design(factors=1, bridge=FakeBridge(), out_root=Path(tmp))

    def test_invalid_center_points(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                create_design(
                    factors=3,
                    center_points=99,
                    bridge=FakeBridge(),
                    out_root=Path(tmp),
                )


if __name__ == "__main__":
    unittest.main()
