# -*- coding: utf-8 -*-
"""解析器金标准测试：用真实 Minitab 输出样本验证文本解析不回归。

运行（项目根目录）：
    .venv\\Scripts\\python.exe -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.methods import _normality_conclusion  # noqa: E402
from src.mtb_bridge import (  # noqa: E402
    BridgeError,
    parse_describe,
    parse_numeric_table,
    parse_p_value,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class TestPValueParser(unittest.TestCase):
    def test_normal_p_value(self):
        text = read_fixture("print_p_normal.txt")
        result = parse_p_value(text)
        self.assertEqual(result["p_text"], "0.968")
        self.assertAlmostEqual(result["p_value"], 0.968)
        self.assertFalse(result["is_upper_bound"])

    def test_small_p_value_keeps_less_than(self):
        text = read_fixture("print_p_small.txt")
        result = parse_p_value(text)
        self.assertEqual(result["p_text"], "<0.005")
        self.assertAlmostEqual(result["p_value"], 0.005)
        self.assertTrue(result["is_upper_bound"])

    def test_scientific_notation(self):
        result = parse_p_value("数据\r\n\r\n行  C2\r\n1  1.5E-03\r\n")
        self.assertEqual(result["p_text"], "1.5E-03")
        self.assertAlmostEqual(result["p_value"], 0.0015)

    def test_leading_spaces(self):
        result = parse_p_value("行  C2\n1     0.032\n")
        self.assertAlmostEqual(result["p_value"], 0.032)

    def test_malformed_raises(self):
        with self.assertRaises(BridgeError):
            parse_p_value("数据\r\n\r\n行  C2\r\n1  *\r\n")

    def test_out_of_range_rejected(self):
        with self.assertRaises(BridgeError):
            parse_p_value("1  1.234\n")


class TestDescribeParser(unittest.TestCase):
    def test_real_minitab_output(self):
        raw = read_fixture("describe_c1.txt")
        expected = json.loads(
            (FIXTURES / "describe_c1_expected.json").read_text(encoding="utf-8")
        )
        parsed = parse_describe(raw, column=1)
        self.assertEqual(parsed, expected)
        self.assertEqual(parsed["N"], 10)
        self.assertEqual(parsed["N*"], 0)
        self.assertAlmostEqual(parsed["Mean"], 24.5)
        self.assertAlmostEqual(parsed["StDev"], 8.87255)

    def test_does_not_match_other_column(self):
        raw = "统计量\n\nC10  5  0  1.0  0.5  0.8  0.1  0.5  0.9  1.1  1.5\n"
        with self.assertRaises(BridgeError):
            parse_describe(raw, column=1)
        metrics = parse_describe(raw, column=10)
        self.assertEqual(metrics["N"], 5)


class TestNumericTableParser(unittest.TestCase):
    def test_multi_column_with_missing_values(self):
        text = (
            "数据\r\n\r\n行      C10       C11\r\n"
            "1  1.01474  0.999521\r\n"
            "2  *  0.5\r\n"
        )
        self.assertEqual(
            parse_numeric_table(text),
            [[1.01474, 0.999521], [None, 0.5]],
        )

    def test_ignores_headers_and_notes(self):
        text = (
            "数据\n\n行  C20  C21\n"
            "1  10.0495  2.40471\n"
            "* 注 * 一个或多个变量未定义。\n"
        )
        self.assertEqual(parse_numeric_table(text), [[10.0495, 2.40471]])

    def test_empty_text(self):
        self.assertEqual(parse_numeric_table(""), [])
        self.assertEqual(parse_numeric_table("* 错误 * 列中没有数据。"), [])

    def test_capability_fixture_values(self):
        raw = read_fixture("capa_print.txt")
        expected = json.loads(
            (FIXTURES / "capa_expected.json").read_text(encoding="utf-8")
        )
        row = parse_numeric_table(raw)[0]
        keys = ("CP", "CPK", "PP", "PPK", "CPM", "PPMT", "SDT", "SDO", "STARGET")
        metrics = dict(zip(keys, row))
        for key in ("CP", "CPK", "PP", "PPK", "CPM", "SDT", "SDO"):
            self.assertAlmostEqual(metrics[key], expected[key], places=6)

    def test_control_chart_fixture_points(self):
        points = parse_numeric_table(read_fixture("xbar_r_points.txt"))
        expected = json.loads(
            (FIXTURES / "xbar_r.json").read_text(encoding="utf-8")
        )["points"]
        self.assertEqual(len(points), len(expected))
        self.assertAlmostEqual(points[0][0], expected[0][0], places=6)


class TestNormalityConclusion(unittest.TestCase):
    def test_reject_when_upper_bound_below_alpha(self):
        p = {"p_text": "<0.005", "p_value": 0.005, "is_upper_bound": True}
        text = _normality_conclusion(p, alpha=0.05, n=50)
        self.assertIn("拒绝正态性假设", text)

    def test_no_false_rejection_at_tiny_alpha(self):
        # "<0.005" 不能当成精确的 0.005 与 α=0.001 比较
        p = {"p_text": "<0.005", "p_value": 0.005, "is_upper_bound": True}
        text = _normality_conclusion(p, alpha=0.001, n=50)
        self.assertIn("无法精确判定", text)
        self.assertNotIn("拒绝正态性假设", text)

    def test_not_reject_for_large_p(self):
        p = {"p_text": "0.968", "p_value": 0.968, "is_upper_bound": False}
        text = _normality_conclusion(p, alpha=0.05, n=10)
        self.assertIn("不能拒绝正态性假设", text)

    def test_small_sample_note(self):
        p = {"p_text": "0.968", "p_value": 0.968, "is_upper_bound": False}
        self.assertIn("样本量较小", _normality_conclusion(p, alpha=0.05, n=10))


if __name__ == "__main__":
    unittest.main()
