# -*- coding: utf-8 -*-
"""P1-1 测试：后台任务进度回调与协作式取消（内核 + Qt 工作线程 + 工作台按钮）。"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src import analysis_core as core  # noqa: E402
from src import explorer  # noqa: E402
from src.progress import TaskCancelled, TaskProgress  # noqa: E402

try:
    from PySide6.QtWidgets import QApplication

    from src.ui.widgets import CancellableWorker
    from workbench_qt import QtWorkbench
except ImportError:  # optional dependency
    QApplication = None
    CancellableWorker = None
    QtWorkbench = None


def _frame(n: int = 30) -> pd.DataFrame:
    rng = np.random.default_rng(11)
    x1 = rng.normal(10, 1, n)
    return pd.DataFrame({"X1": x1, "X2": rng.normal(20, 2, n), "Y": 3 * x1 + rng.normal(0, 1, n)})


_PLAN_ANALYSES = [
    {"id": "相关性分析", "label": "相关性 X1-Y", "kind": "method", "engine": "python", "columns": [0, 2]},
    {"id": "相关性分析", "label": "相关性 X2-Y", "kind": "method", "engine": "python", "columns": [1, 2]},
]


def _run_dirs(root: Path) -> list[Path]:
    return [p for p in root.iterdir() if p.is_dir()] if root.exists() else []


class TestTaskProgress(unittest.TestCase):
    def test_monotonic_clamped_and_callback_errors_swallowed(self):
        seen: list[tuple[int, str]] = []
        tp = TaskProgress(lambda p, m: seen.append((p, m)))
        tp.update(10, "a")
        tp.update(5, "b")  # 不允许回退
        tp.update(150, "c")  # 截断到 100
        self.assertEqual([p for p, _ in seen], [10, 10, 100])

        def boom(_p, _m):
            raise ValueError("ui gone")

        TaskProgress(boom).update(50, "x")  # 不应抛出
        self.assertEqual(TaskProgress().span(10, 90, 1, 4), 30.0)

    def test_cancel_event_raises_unless_check_disabled(self):
        ev = threading.Event()
        tp = TaskProgress(cancel_event=ev)
        tp.update(10)
        ev.set()
        tp.update(20, check=False)
        with self.assertRaises(TaskCancelled):
            tp.update(30)
        self.assertIs(core.AnalysisCancelled, TaskCancelled)


class TestKernelProgressAndCancel(unittest.TestCase):
    def test_run_analysis_reports_progress_to_100(self):
        seen: list[int] = []
        with tempfile.TemporaryDirectory() as tmp:
            res = core.run_analysis(
                "demo.xlsx", "Sheet1", ["X1", "Y"], "相关性分析",
                dataframe=_frame(), out_root=Path(tmp), make_charts=False, interpret=False,
                progress_callback=lambda p, _m: seen.append(p),
            )
            self.assertTrue(Path(res["result_json"]).is_file())
        self.assertEqual(seen[-1], 100)
        self.assertEqual(seen, sorted(seen))
        self.assertGreaterEqual(len(seen), 5)

    def test_run_analysis_cancel_mid_run_cleans_report_dir(self):
        ev = threading.Event()

        def cb(p, _m):
            if p >= 25:
                ev.set()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "reports"
            with self.assertRaises(TaskCancelled):
                core.run_analysis(
                    "demo.xlsx", "Sheet1", ["X1", "Y"], "相关性分析",
                    dataframe=_frame(), out_root=root, make_charts=False,
                    progress_callback=cb, cancel_event=ev,
                )
            self.assertEqual(_run_dirs(root), [])

    def test_execute_plan_progress_and_cancel_between_steps(self):
        with tempfile.TemporaryDirectory() as tmp:
            seen: list[tuple[int, str]] = []
            res = explorer.execute_plan(
                _frame(), selected_analyses=_PLAN_ANALYSES, selected_charts=[],
                target_col=2, out_root=Path(tmp) / "ok", interpret=False,
                progress_callback=lambda p, m: seen.append((p, m)),
            )
            self.assertTrue(Path(res["report_md"]).is_file())
            pcts = [p for p, _ in seen]
            self.assertEqual(pcts[-1], 100)
            self.assertEqual(pcts, sorted(pcts))
            self.assertTrue(any("分析 2/2" in m for _, m in seen))

            # 第 1 步执行期间请求取消 → 第 2 步开始前停止，且不残留报告目录
            ev = threading.Event()
            started: list[str] = []

            def cb(_p, m):
                if "分析 1/2" in m:
                    ev.set()
                started.append(m)

            root = Path(tmp) / "cancel"
            with self.assertRaises(TaskCancelled):
                explorer.execute_plan(
                    _frame(), selected_analyses=_PLAN_ANALYSES, selected_charts=[],
                    target_col=2, out_root=root, progress_callback=cb, cancel_event=ev,
                )
            self.assertFalse(any("分析 2/2" in m for m in started))
            self.assertEqual(_run_dirs(root), [])


@unittest.skipIf(QApplication is None, "PySide6 optional dependency is not installed")
class TestQtCancellation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_cancellable_worker_emits_progress_and_cancelled(self):
        def job(*, progress_callback, cancel_event):
            tp = TaskProgress(progress_callback, cancel_event)
            tp.update(40, "step")
            cancel_event.set()
            tp.update(60, "next")
            return "never"

        worker = CancellableWorker(job)
        events: dict[str, list] = {"progress": [], "cancelled": [], "finished": [], "failed": []}
        worker.signals.progress.connect(lambda p, m: events["progress"].append((p, m)))
        worker.signals.cancelled.connect(lambda m: events["cancelled"].append(m))
        worker.signals.finished.connect(lambda r: events["finished"].append(r))
        worker.signals.failed.connect(lambda e: events["failed"].append(e))
        worker.run()
        self.assertEqual(events["progress"][0], (40, "step"))
        self.assertEqual(len(events["cancelled"]), 1)
        self.assertEqual(events["finished"], [])
        self.assertEqual(events["failed"], [])

    def test_workbench_cancel_button_lifecycle(self):
        window = QtWorkbench()
        worker = CancellableWorker(lambda **_k: None)
        window._set_busy("正在分析…", cancellable=True)
        window._connect_cancellable(worker)
        window.active_worker = worker
        self.assertFalse(window.cancel_task_button.isHidden())
        self.assertTrue(window.cancel_task_button.isEnabled())
        self.assertEqual(window.task_progress.maximum(), 100)

        window._on_task_progress(42, "正在执行：相关性分析…")
        self.assertEqual(window.task_progress.value(), 42)
        self.assertIn("42%", window.task_state_label.text())

        self.assertTrue(window.cancel_active_task())
        self.assertTrue(worker.is_cancel_requested)
        self.assertFalse(window.cancel_task_button.isEnabled())

        window._on_task_cancelled("任务已被用户取消")
        self.assertIsNone(window.active_worker)
        self.assertTrue(window.cancel_task_button.isHidden())
        self.assertIn("取消", window.task_state_label.text())

        # 非可取消任务（如读文件）不显示取消按钮
        window._set_busy("正在读取…")
        self.assertTrue(window.cancel_task_button.isHidden())
        window._set_idle("就绪")
        window.close()


if __name__ == "__main__":
    unittest.main()
