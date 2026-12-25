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
    QRect,
    QRunnable,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QListWidget,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QStyledItemDelegate,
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


class CheckableItemDelegate(QStyledItemDelegate):
    """在多选列表中直接基于选中态绘制清晰复选框，兼顾直觉勾选与原生的 isSelected() 语义。"""

    BOX_SIZE = 15
    LEFT_PAD = 7
    TEXT_GAP = 8

    def paint(self, painter: QPainter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        rect = option.rect.adjusted(1, 1, -1, -1)

        if selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#DDF1EE"))
            painter.drawRoundedRect(rect, 4, 4)
        elif hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#F1F6FA"))
            painter.drawRoundedRect(rect, 4, 4)

        box_x = rect.left() + self.LEFT_PAD
        box_y = rect.center().y() - self.BOX_SIZE // 2
        box_rect = QRect(box_x, box_y, self.BOX_SIZE, self.BOX_SIZE)
        if selected:
            painter.setPen(QPen(QColor("#0F766E"), 1.2))
            painter.setBrush(QColor("#0F766E"))
            painter.drawRoundedRect(box_rect, 3, 3)
            pen = QPen(QColor("#FFFFFF"), 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawLine(box_x + 3, box_y + 8, box_x + 6, box_y + 11)
            painter.drawLine(box_x + 6, box_y + 11, box_x + 12, box_y + 4)
        else:
            painter.setPen(QPen(QColor("#94A3B8"), 1.2))
            painter.setBrush(QColor("#FFFFFF"))
            painter.drawRoundedRect(box_rect, 3, 3)

        text_rect = QRect(
            box_rect.right() + self.TEXT_GAP,
            rect.top(),
            max(10, rect.right() - box_rect.right() - self.TEXT_GAP - 6),
            rect.height(),
        )
        font = option.font
        font.setBold(selected)
        painter.setFont(font)
        painter.setPen(QColor("#123B37") if selected else QColor("#1E293B"))
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        elided = QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, text_rect.width())
        painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), elided)
        painter.restore()

    def sizeHint(self, option, index):  # noqa: N802
        base = super().sizeHint(option, index)
        return QSize(base.width() + self.BOX_SIZE + self.LEFT_PAD + self.TEXT_GAP + 8, max(28, base.height() + 4))


class CheckableFactorList(QListWidget):
    """带直观复选框与关键词过滤辅助方法的多选因子列表（保持 MultiSelection 与 isSelected 语义）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        self.setItemDelegate(CheckableItemDelegate(self))
        self.setMouseTracking(True)

    def apply_filter(self, keyword: str) -> int:
        """按关键字过滤可见项（不清除已选状态），返回当前可见项数量。"""
        needle = (keyword or "").strip().lower()
        visible = 0
        for i in range(self.count()):
            item = self.item(i)
            matched = (not needle) or (needle in item.text().lower())
            item.setHidden(not matched)
            if matched:
                visible += 1
        return visible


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
    """轻量级表格模型：按需渲染可见单元格，支持表尾偏移行号、缺失值提示、列体检悬停与异常行高亮。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._frame = pd.DataFrame()
        self._headers: list[str] = []
        self._header_tooltips: list[str] = []
        self._row_offset: int = 0
        self._highlight_rows: set[int] = set()

    def set_dataframe(
        self,
        frame: pd.DataFrame | None,
        *,
        row_offset: int = 0,
        column_profiles: list[dict] | None = None,
        highlight_rows: set[int] | None = None,
    ) -> None:
        self.beginResetModel()
        if frame is None or frame.empty:
            self._frame = pd.DataFrame()
            self._headers = []
            self._header_tooltips = []
            self._row_offset = 0
            self._highlight_rows = set()
        else:
            self._frame = frame.reset_index(drop=True)
            self._headers = [clean_label(name) or str(name) for name in self._frame.columns]
            self._row_offset = max(0, int(row_offset))
            self._highlight_rows = set(highlight_rows or ())
            self._header_tooltips = self._build_header_tooltips(column_profiles)
        self.endResetModel()

    def _build_header_tooltips(self, profiles: list[dict] | None) -> list[str]:
        if not profiles or len(profiles) != len(self._headers):
            return list(self._headers)
        tips: list[str] = []
        for idx, header in enumerate(self._headers):
            prof = profiles[idx]
            parts = [f"列 {idx + 1}：{header}"]
            kind_label = {"numeric": "数值列", "category": "分类列", "id": "序号/ID 列", "constant": "常量列"}.get(
                str(prof.get("kind") or ""), str(prof.get("kind") or "未知")
            )
            parts.append(f"类型：{kind_label}")
            parts.append(f"有效 {prof.get('non_null', 0):,} · 缺失 {prof.get('missing', 0):,} · 唯一值 {prof.get('n_unique', 0):,}")
            if prof.get("summary_tag"):
                parts.append(f"体检摘要：{prof['summary_tag']}")
            if prof.get("outlier_count"):
                parts.append(f"潜在离群点：{prof['outlier_count']} 处")
            tips.append("\n".join(parts))
        return tips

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
        abs_row = self._row_offset + r

        if role == Qt.ItemDataRole.DisplayRole:
            if is_missing:
                return ""
            if isinstance(value, (float, np.floating)):
                return f"{float(value):.6g}"
            if isinstance(value, np.integer):
                return str(int(value))
            return str(value)

        if role == Qt.ItemDataRole.ToolTipRole:
            base = "缺失值 (NaN)" if is_missing else str(value)
            if abs_row in self._highlight_rows:
                return f"{base}\n⚠ 疑似末尾合计/汇总行（第 {abs_row + 1} 行）"
            return base

        if role == Qt.ItemDataRole.BackgroundRole:
            if abs_row in self._highlight_rows:
                return QBrush(QColor("#FEF3C7"))
            if is_missing:
                return QBrush(QColor("#F4F6F9"))
            return None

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
            return str(self._row_offset + section + 1)
        if role == Qt.ItemDataRole.ToolTipRole and orientation == Qt.Orientation.Horizontal:
            return self._header_tooltips[section] if 0 <= section < len(self._header_tooltips) else ""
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
