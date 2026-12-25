# -*- coding: utf-8 -*-
"""后台任务进度回调与协作式取消。

设计要点
--------
- 内核函数（``run_analysis`` / ``execute_plan``）只依赖本模块，不依赖 Qt，
  CLI、MCP、桌面 UI 共用同一套进度/取消协议；
- 取消是"协作式"的：内核在每个步骤边界调用 ``check_cancelled()``，
  正在执行的单个统计调用（尤其是 Minitab COM）不会被强行打断，
  而是在该步骤完成后立即停止并清理本次报告目录；
- 进度回调异常绝不影响分析本身。
"""
from __future__ import annotations

import logging
import threading
from typing import Callable

log = logging.getLogger(__name__)

ProgressCallback = Callable[[int, str], None]


class TaskCancelled(RuntimeError):
    """用户主动取消后台任务。"""

    def __init__(self, message: str = "任务已被用户取消"):
        super().__init__(message)


class TaskProgress:
    """把 ``progress_callback(percent, message)`` 与 ``cancel_event`` 封装为一个轻量句柄。"""

    def __init__(
        self,
        callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ):
        self._callback = callback
        self._cancel_event = cancel_event
        self._last_percent = 0

    @property
    def cancelled(self) -> bool:
        return bool(self._cancel_event is not None and self._cancel_event.is_set())

    def check_cancelled(self) -> None:
        if self.cancelled:
            raise TaskCancelled()

    def update(self, percent: float, message: str = "", *, check: bool = True) -> None:
        """上报进度（0–100，单调不减）；``check=True`` 时随后检查是否已请求取消。"""
        pct = int(max(self._last_percent, min(100, round(float(percent)))))
        self._last_percent = pct
        if self._callback is not None:
            try:
                self._callback(pct, str(message))
            except Exception as exc:  # noqa: BLE001 - 回调失败不能中断分析
                log.debug("进度回调失败：%s", exc)
        if check:
            self.check_cancelled()

    def span(self, start: float, end: float, index: int, total: int) -> float:
        """把第 ``index``/``total`` 个步骤映射到 [start, end] 区间内的百分比。"""
        if total <= 0:
            return float(end)
        ratio = max(0.0, min(1.0, index / total))
        return float(start) + (float(end) - float(start)) * ratio
