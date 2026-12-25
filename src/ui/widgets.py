# -*- coding: utf-8 -*-
"""通用桌面 UI 基础控件、轻量表格模型与后台工作线程。"""
from __future__ import annotations

import threading

import numpy as np
import pandas as pd
from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QObject,
    QRunnable,
    Qt,
    Signal,
)
from PySide6.QtGui import QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QSizePolicy,
    QSpinBox,
)

from .. import analysis_core as core
from ..common import clean_label
from ..progress import TaskCancelled


class NoWheelComboBox(QComboBox):
    """忽略未展开时的鼠标滚轮事件，让滚轮自然透传给外层滚动区，防止滚动页面时误改选项。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event):  # noqa: N802
        event.ignore()


class NoWheelSpinBox(QSpinBox):
    """忽略鼠标滚轮事件，让滚轮自然透传给外层滚动区，防止误改表头行号或数值参数。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event):  # noqa: N802
        event.ignore()


class ElidedLabel(QLabel):
    """宽度受限时自动按省略号绘制文本，避免超长路径撑破窗口布局；text() 仍返回完整内容。"""

    def __init__(self, text: str = "", parent=None, elide_mode=Qt.TextElideMode.ElideMiddle):
        super().__init__(text, parent)
        self._elide_mode = elide_mode
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        metrics = QFontMetrics(self.font())
        rect = self.contentsRect()
        elided = metrics.elidedText(self.text(), self._elide_mode, max(10, rect.width()))
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(rect, int(self.alignment() | Qt.AlignmentFlag.AlignVCenter), elided)


class DataFramePreviewModel(QAbstractTableModel):
    """轻量级表格模型：按需渲染可见单元格，避免为大表预览创建数千个 QStandardItem。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._frame = pd.DataFrame()
        self._headers: list[str] = []

    def set_dataframe(self, frame: pd.DataFrame | None) -> None:
        self.beginResetModel()
        if frame is None or frame.empty:
            self._frame = pd.DataFrame()
            self._headers = []
        else:
            self._frame = frame.reset_index(drop=True)
            self._headers = [clean_label(name) or str(name) for name in self._frame.columns]
        self.endResetModel()

    def clear(self) -> None:
        self.set_dataframe(None)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._frame)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._headers)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        r, c = index.row(), index.column()
        value = self._frame.iat[r, c]
        is_container = isinstance(value, (list, tuple, dict, set, np.ndarray))
        is_missing = (not is_container) and bool(pd.isna(value))
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            if is_missing:
                return ""
            if isinstance(value, (float, np.floating)):
                return f"{float(value):.6g}" if role == Qt.ItemDataRole.DisplayRole else str(value)
            if isinstance(value, np.integer):
                return str(int(value))
            return str(value)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if (
                isinstance(value, (int, float, np.number))
                and not isinstance(value, (bool, np.bool_))
                and not is_missing
            ):
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role == Qt.ItemDataRole.DisplayRole:
            if orientation == Qt.Orientation.Horizontal:
                return self._headers[section] if 0 <= section < len(self._headers) else ""
            return str(section + 1)
        if role == Qt.ItemDataRole.ToolTipRole and orientation == Qt.Orientation.Horizontal:
            return self._headers[section] if 0 <= section < len(self._headers) else ""
        return None


class AnalysisSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(int, str)
    cancelled = Signal(str)


class CancellableWorker(QRunnable):
    """支持进度上报与协作式取消的后台任务。

    自动向目标函数注入 ``progress_callback`` 与 ``cancel_event`` 关键字参数；
    进度经 ``signals.progress(int, str)`` 跨线程投递到 UI，
    取消后发出 ``signals.cancelled`` 而非 ``failed``。
    """

    cancellable = True

    def __init__(self, function, *args, **kwargs):
        super().__init__()
        self.function = function
        self.args = args
        self.kwargs = kwargs
        self.signals = AnalysisSignals()
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    @property
    def is_cancel_requested(self) -> bool:
        return self.cancel_event.is_set()

    def _emit_progress(self, percent: int, message: str) -> None:
        self.signals.progress.emit(int(percent), str(message))

    def run(self):
        try:
            result = self.function(
                *self.args,
                progress_callback=self._emit_progress,
                cancel_event=self.cancel_event,
                **self.kwargs,
            )
        except TaskCancelled as exc:
            self.signals.cancelled.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            self.signals.finished.emit(result)


class AnalysisWorker(CancellableWorker):
    def __init__(self, kwargs):
        super().__init__(core.run_analysis, **kwargs)


class DesignWorker(QRunnable):
    def __init__(self, kwargs):
        super().__init__()
        self.kwargs = kwargs
        self.signals = AnalysisSignals()

    def run(self):
        try:
            from .. import doe

            self.signals.finished.emit(doe.create_design(**self.kwargs))
        except Exception as exc:  # noqa: BLE001
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")


class CallableWorker(QRunnable):
    def __init__(self, function, *args, **kwargs):
        super().__init__()
        self.function = function
        self.args = args
        self.kwargs = kwargs
        self.signals = AnalysisSignals()

    def run(self):
        try:
            self.signals.finished.emit(self.function(*self.args, **self.kwargs))
        except Exception as exc:  # noqa: BLE001
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")
