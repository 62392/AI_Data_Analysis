# -*- coding: utf-8 -*-
"""Minitab 引擎方法（过程能力 / 控制图）的 runner 测试。

用测试 fixture 里的真实 Minitab 结果做假桥接层，不需要启动 Minitab。
"""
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

from src.methods import run_capability, run_imr, run_xbar_r  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
META = json.loads((FIXTURES / "fixture_meta.json").read_text(encoding="utf-8"))
CAP_VALUES = META["cap_values"]
SPC_VALUES = META["spc_values"]


def make_ctx(tmpdir, params=None, make_charts=False):
    return {
        "alpha": 0.05,
        "chart_dir": Path(tmpdir),
        "make_charts": make_charts,
        "params": dict(params or {}),
    }


class FakeBridge:
    """模拟 MinitabBridge 的能力/控制图接口（返回 fixture 结果）。"""

    def __init__(self):
        self.cap_metrics = json.loads(
            (FIXTURES / "capa_expected.json").read_text(encoding="utf-8")
        )
        self.xbar_data = json.loads(
            (FIXTURES / "xbar_r.json").read_text(encoding="utf-8")
        )
        self.imr_data = json.loads(
            (FIXTURES / "imr.json").read_text(encoding="utf-8")
        )
        self.written = None
        self.calls = []

    def set_column(self, values, column=1):
        self.written = list(values)

    def capability(self, column=1, lsl=None, usl=None, target=None, subgroup=1):
        self.calls.append(("capability", lsl, usl, target, subgroup))
        return dict(self.cap_metrics), "capa-raw"

    def xbar_r(self, column=1, subgroup=5):
        self.calls.append(("xbar_r", subgroup))
        return self.xbar_data

    def imr(self, column=1):
        self.calls.append(("imr",))
        return self.imr_data


class TestCapabilityRunner(unittest.TestCase):
    def test_reads_minitab_metrics(self):
        bridge = FakeBridge()
        with tempfile.TemporaryDirectory() as tmp:
            result = run_capability(
                bridge,
                {"测量值": np.array(CAP_VALUES, dtype=float)},
                make_ctx(tmp, params={"lsl": 44, "usl": 56, "target": 50, "subgroup": 1}),
            )
        self.assertEqual(bridge.calls[0], ("capability", 44, 56, 50, 1))
        self.assertEqual(len(bridge.written), len(CAP_VALUES))
        metrics = result["metrics"]
        self.assertAlmostEqual(metrics["Cp"], 1.01474, places=5)
        self.assertAlmostEqual(metrics["Cpk"], 0.999521, places=5)
        self.assertAlmostEqual(metrics["Ppk"], 0.962279, places=5)
        self.assertEqual(metrics["PPM 合计（预期）"], 10000)
        self.assertIn("过程能力", result["conclusion"])
        self.assertIn("Cpk", result["conclusion"])

    def test_chart_generated(self):
        bridge = FakeBridge()
        with tempfile.TemporaryDirectory() as tmp:
            result = run_capability(
                bridge,
                {"测量值": np.array(CAP_VALUES, dtype=float)},
                make_ctx(tmp, params={"lsl": 44, "usl": 56}, make_charts=True),
            )
            self.assertEqual(len(result["charts"]), 2)
            self.assertTrue(all(Path(p).exists() for p in result["charts"]))

    def test_missing_spec_limits_rejected(self):
        bridge = FakeBridge()
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_capability(
                    bridge,
                    {"测量值": np.array(CAP_VALUES, dtype=float)},
                    make_ctx(tmp, params={}),
                )

    def test_too_few_values_rejected(self):
        bridge = FakeBridge()
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_capability(
                    bridge,
                    {"测量值": np.array([1.0, 2.0, 3.0])},
                    make_ctx(tmp, params={"lsl": 1, "usl": 5}),
                )


class TestXbarRRunner(unittest.TestCase):
    def test_metrics_and_chart(self):
        bridge = FakeBridge()
        with tempfile.TemporaryDirectory() as tmp:
            result = run_xbar_r(
                bridge,
                {"测量值": np.array(SPC_VALUES, dtype=float)},
                make_ctx(tmp, params={"subgroup": 5}, make_charts=True),
            )
            self.assertEqual(len(result["charts"]), 2)
            self.assertTrue(all(Path(p).exists() for p in result["charts"]))
        self.assertEqual(result["metrics"]["子组数"], len(bridge.xbar_data["points"]))
        self.assertEqual(result["metrics"]["子组大小"], 5)
        self.assertIn("Xbar 中心线", result["metrics"])
        self.assertIn("Xbar-R", result["conclusion"])

    def test_out_of_control_point_detected(self):
        data = {
            "chart": "Xbar-R",
            "subgroup": 5,
            "center": [10.0, 2.0],
            "limits": [8.0, 12.0, 0.0, 4.0],
            "points": [[10.0, 2.0], [13.5, 1.0], [9.0, 5.0]],
        }

        class SimpleBridge:
            def set_column(self, values, column=1):
                pass

            def xbar_r(self, column=1, subgroup=5):
                return data

        with tempfile.TemporaryDirectory() as tmp:
            result = run_xbar_r(
                SimpleBridge(),
                {"测量值": np.arange(15, dtype=float)},
                make_ctx(tmp, params={"subgroup": 5}),
            )
        self.assertEqual(result["metrics"]["Xbar 图超限点数"], [2])
        self.assertEqual(result["metrics"]["R 图超限点数"], [3])
        self.assertIn("特殊原因", result["conclusion"])
        self.assertIn("规则1", result["conclusion"])

    def test_rule2_violation_detected(self):
        # 连续 9 个子组均值略高于中心线 → 触发规则 2（同侧）
        data = {
            "chart": "Xbar-R",
            "subgroup": 5,
            "center": [10.0, 2.0],
            "limits": [8.0, 12.0, 0.0, 4.0],
            "points": [[10.2, 2.0] for _ in range(9)],
        }

        class SimpleBridge:
            def set_column(self, values, column=1):
                pass

            def xbar_r(self, column=1, subgroup=5):
                return data

        with tempfile.TemporaryDirectory() as tmp:
            result = run_xbar_r(
                SimpleBridge(),
                {"测量值": np.arange(45, dtype=float)},
                make_ctx(tmp, params={"subgroup": 5}),
            )
        self.assertIn("规则2", result["conclusion"])
        self.assertTrue(result["metrics"]["Xbar 图判异规则"])

    def test_invalid_subgroup_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_xbar_r(
                    FakeBridge(),
                    {"测量值": np.arange(20, dtype=float)},
                    make_ctx(tmp, params={"subgroup": 1}),
                )

    def test_insufficient_data_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_xbar_r(
                    FakeBridge(),
                    {"测量值": np.arange(8, dtype=float)},
                    make_ctx(tmp, params={"subgroup": 5}),
                )


class TestImrRunner(unittest.TestCase):
    def test_metrics_and_chart(self):
        bridge = FakeBridge()
        with tempfile.TemporaryDirectory() as tmp:
            result = run_imr(
                bridge,
                {"测量值": np.array(SPC_VALUES, dtype=float)},
                make_ctx(tmp, make_charts=True),
            )
            self.assertEqual(len(result["charts"]), 2)
            self.assertTrue(all(Path(p).exists() for p in result["charts"]))
        self.assertEqual(result["metrics"]["子组数"], len(bridge.imr_data["points"]))
        self.assertEqual(result["metrics"]["子组大小"], 1)
        self.assertIn("I 中心线", result["metrics"])
        self.assertIn("I-MR", result["conclusion"])


class TestBridgeConcurrencyLock(unittest.TestCase):
    def test_lock_released_on_dispatch_failure_and_context_exit(self):
        from unittest import mock
        from src import mtb_bridge

        # 失败路径：Dispatch 抛异常后互斥锁必须被释放，不能死锁
        with mock.patch.object(mtb_bridge, "list_minitab_pids", return_value=set()), mock.patch.object(
            mtb_bridge.pythoncom, "CoInitialize"
        ), mock.patch.object(mtb_bridge.pythoncom, "CoUninitialize"), mock.patch.object(
            mtb_bridge.win32com.client, "Dispatch", side_effect=RuntimeError("no minitab")
        ):
            with self.assertRaises(mtb_bridge.BridgeError):
                mtb_bridge.MinitabBridge()
        self.assertTrue(mtb_bridge._MINITAB_LOCK.acquire(blocking=False))
        mtb_bridge._MINITAB_LOCK.release()

        # 正常路径：with 语句退出时自动 shutdown 并释放互斥锁
        fake_app = mock.MagicMock()
        fake_app.Version = "22.4"
        with mock.patch.object(mtb_bridge, "list_minitab_pids", return_value=set()), mock.patch.object(
            mtb_bridge.pythoncom, "CoInitialize"
        ), mock.patch.object(mtb_bridge.pythoncom, "CoUninitialize"), mock.patch.object(
            mtb_bridge.win32com.client, "Dispatch", return_value=fake_app
        ), mock.patch.object(mtb_bridge.MinitabBridge, "_detect_spawned_pids", return_value=set()):
            with mtb_bridge.MinitabBridge() as bridge:
                self.assertFalse(mtb_bridge._MINITAB_LOCK.acquire(blocking=False))
                self.assertEqual(bridge.version, "22.4")
        self.assertTrue(mtb_bridge._MINITAB_LOCK.acquire(blocking=False))
        mtb_bridge._MINITAB_LOCK.release()


if __name__ == "__main__":
    unittest.main()
