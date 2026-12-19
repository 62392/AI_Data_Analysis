# -*- coding: utf-8 -*-
"""控制图 8 条判异规则测试（纯逻辑，不需要 Minitab）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import spc  # noqa: E402

CENTER = 0.0
SIGMA = 1.0
UCL = 3.0
LCL = -3.0


def detect(values):
    return spc.detect_rules(values, CENTER, SIGMA, UCL, LCL)


class TestSigmaEstimate(unittest.TestCase):
    def test_symmetric_limits(self):
        self.assertAlmostEqual(spc.estimate_sigma(10.0, 13.0, 7.0), 1.0)

    def test_r_chart_asymmetric_limits(self):
        sigma = spc.estimate_sigma(2.4, 5.08, 0.0)
        self.assertAlmostEqual(sigma, (5.08 - 2.4) / 3.0)

    def test_missing_limits(self):
        self.assertIsNone(spc.estimate_sigma(None, 3.0, -3.0))
        self.assertIsNone(spc.estimate_sigma(0.0))


class TestRules(unittest.TestCase):
    def test_rule1_beyond_limits(self):
        violations = detect([0.0, 0.0, 3.5, 0.0])
        self.assertEqual(violations.get(1), [3])

    def test_rule2_nine_same_side(self):
        violations = detect([0.3] * 9)
        self.assertEqual(violations.get(2), [9])

    def test_rule3_six_increasing(self):
        values = [-2.5, -1.8, -1.1, -0.4, 0.3, 1.0]
        violations = detect(values)
        self.assertEqual(violations.get(3), [6])

    def test_rule4_fourteen_alternating(self):
        values = [0.2 if i % 2 == 0 else -0.2 for i in range(14)]
        violations = detect(values)
        self.assertEqual(violations.get(4), [14])

    def test_rule5_two_of_three_beyond_2sigma(self):
        violations = detect([2.5, 0.0, 2.5])
        self.assertEqual(violations.get(5), [3])

    def test_rule6_four_of_five_beyond_1sigma(self):
        values = [1.5, -0.5, 1.5, 1.5, 1.5]
        violations = detect(values)
        self.assertEqual(violations.get(6), [5])

    def test_rule7_fifteen_within_1sigma(self):
        values = [0.1, 0.2, -0.3, 0.4, -0.2, 0.3, -0.1, 0.5, -0.4, 0.2, 0.1, -0.2, 0.3, 0.0, 0.2]
        violations = detect(values)
        self.assertEqual(violations.get(7), [15])

    def test_rule8_eight_beyond_1sigma_same_side(self):
        violations = detect([1.5] * 8)
        self.assertIn(8, violations)
        self.assertEqual(violations[8], [8])

    def test_rule8_eight_beyond_1sigma_either_side(self):
        # 连续 8 个点落在 ±1σ 之外（交替两侧，Minitab Test 8 混合模式）
        violations = detect([1.5, -1.5] * 4)
        self.assertIn(8, violations)
        self.assertEqual(violations[8], [8])

    def test_stable_process_has_no_violation(self):
        values = [0.2, -0.2, 0.2, -0.2, 0.2, -0.2]
        self.assertEqual(detect(values), {})
        self.assertEqual(spc.detect_rules([None] * 5, CENTER, SIGMA, UCL, LCL), {})

    def test_missing_values_keep_original_positions(self):
        values = [None, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4, 0.4]
        violations = detect(values)
        # 第 1 个缺失，剩余 9 个点仍构成规则 2；触发点为原始第 10 点
        self.assertEqual(violations.get(2), [10])


class TestDescriptions(unittest.TestCase):
    def test_describe_violations(self):
        violations = {1: [3], 2: [9, 10]}
        lines = spc.describe_violations(violations)
        self.assertEqual(len(lines), 2)
        self.assertIn("规则1", lines[0])
        self.assertIn("点 3", lines[0])
        self.assertIn("规则2", lines[1])

    def test_has_violations(self):
        self.assertFalse(spc.has_violations({}))
        self.assertTrue(spc.has_violations({1: [2]}))


if __name__ == "__main__":
    unittest.main()
