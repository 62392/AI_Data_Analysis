# -*- coding: utf-8 -*-
"""通用桌面 UI 基础控件 — StyleKit「量化线场」(quantized-line-field) 完整组件实现。

包含：
- QuantizedLineFieldWidget：核心生成式四档竖线画布（严格 1/2/3/4px，三档底色 Pale/Blue/Night，缓慢漂移 + 8px 阻尼弹簧脉冲 + 减弱动效遵守）
- SoftCard / SoftCardShell（17px 圆角，静态无阴影，悬停 8% 轻阴影）
- SoftPrimaryButton（电光蓝 #2152e7 全圆角胶囊，无渐变）
- SoftStepButton（等宽 01–04 坐标徽章）、StatusPillLabel、EmptyStateCard、DropOverlay、CopyableTableView、Delegates 等
"""
from __future__ import annotations

import math
import re
import threading

import numpy as np
import pandas as pd
from PySide6.QtCore import (
    QAbstractTableModel,
    QEasingCurve,
    QModelIndex,
    QObject,
    QPointF,
    QRect,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QStyleOption,
    QStyledItemDelegate,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from .. import analysis_core as core
from ..common import clean_label
from ..progress import TaskCancelled
from .animations import (
    DURATION_FAST,
    DURATION_SMOOTH,
    DURATION_STANDARD,
    blend_color,
    effective_duration,
    is_reduced_motion,
)
from .icons import draw_vector_icon, resolve_icon_name, vector_icon
from .theme import is_dark_theme, theme_tokens

_FACTOR_TAG_RE = re.compile(r"^(?P<head>.+?)[（(](?P<meta>[^）)]+)[）)]$")

# 严格四档量化线宽（px）—— 不允许连续线宽或渐变线
QUANTIZED_LINE_WIDTHS: tuple[int, int, int, int] = (1, 2, 3, 4)

_FIELD_SURFACES: dict[str, tuple[str, str]] = {
    "pale": ("#eeeeeb", "#202220"),
    "blue": ("#2152e7", "#fafaf8"),
    "night": ("#111212", "#fafaf8"),
}


class QuantizedLineFieldWidget(QWidget):
    """「量化线场」生成式竖线画布：将程序化标记明暗严格量化为 1/2/3/4px 四档竖线。

    - 三档规范底色：``"pale"`` (#eeeeeb)、``"blue"`` (#2152e7)、``"night"`` (#111212)
    - 线色自动取底色对比色（浅底用墨色 #202220，深底用纸白 #fafaf8）
    - 缓慢水平漂移，严格遵守 ``is_reduced_motion()``（减弱动效模式下零漂移）
    - 鼠标悬停触发 8px 振幅的阻尼弹簧脉冲位移（无大幅位移或旋转）
    """

    QUANTIZED_WIDTHS = QUANTIZED_LINE_WIDTHS

    def __init__(
        self,
        *,
        surface: str = "pale",
        pattern: str = "wave",
        columns: int = 24,
        rows: int = 6,
        corner_radius: float = 17.0,
        drift_enabled: bool = True,
        hover_spring: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self._surface = surface if surface in _FIELD_SURFACES else "pale"
        self._pattern = pattern
        self._columns = max(5, int(columns))
        self._rows = max(1, int(rows))
        self._corner_radius = float(corner_radius)
        self._drift_enabled = bool(drift_enabled)
        self._hover_spring = bool(hover_spring)
        self._phase: float = 0.0
        self._spring_t: float = 0.0
        self._spring_active: bool = False
        self._spring_offset: float = 0.0
        self._last_widths_used: set[int] = set()

        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    @property
    def surface(self) -> str:
        return self._surface

    @property
    def drift_enabled(self) -> bool:
        return bool(self._drift_enabled)

    @property
    def hover_spring(self) -> bool:
        return bool(self._hover_spring)

    @property
    def last_widths_used(self) -> set[int]:
        return set(self._last_widths_used)

    @property
    def spring_offset(self) -> float:
        return float(self._spring_offset)

    def set_surface(self, surface: str) -> None:
        if surface in _FIELD_SURFACES and surface != self._surface:
            self._surface = surface
            self.update()

    def trigger_spring_impulse(self) -> None:
        """触发一次 8px 振幅带衰减的阻尼弹簧位移（减少动效模式下静默忽略）。"""
        if is_reduced_motion():
            self._spring_offset = 0.0
            self._spring_active = False
            return
        self._spring_t = 0.0
        self._spring_active = True
        if self.isVisible() and not self._timer.isActive():
            self._timer.start()

    def _sync_timer(self) -> None:
        should_run = self.isVisible() and (not is_reduced_motion()) and (
            self._drift_enabled or self._spring_active
        )
        if should_run:
            if not self._timer.isActive():
                self._timer.start()
        else:
            if self._timer.isActive():
                self._timer.stop()
            if is_reduced_motion():
                self._spring_active = False
                self._spring_offset = 0.0

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event):  # noqa: N802
        super().hideEvent(event)
        self._timer.stop()

    def enterEvent(self, event):  # noqa: N802
        super().enterEvent(event)
        if self._hover_spring:
            self.trigger_spring_impulse()

    def _tick(self) -> None:
        if is_reduced_motion():
            self._spring_active = False
            self._spring_offset = 0.0
            self._timer.stop()
            self.update()
            return
        if self._drift_enabled:
            self._phase = (self._phase + 0.022) % (math.tau * 8.0)
        if self._spring_active:
            self._spring_t += 0.033
            # 阻尼弹簧：A=8px, ζ*ω=5.2, ω_d=15.5 rad/s
            val = 8.0 * math.exp(-5.2 * self._spring_t) * math.sin(15.5 * self._spring_t)
            if self._spring_t > 0.85 or abs(val) < 0.06 and self._spring_t > 0.35:
                self._spring_active = False
                self._spring_offset = 0.0
            else:
                self._spring_offset = val
        if not self._drift_enabled and not self._spring_active:
            self._timer.stop()
        self.update()

    def _sample_brightness(self, u: float, v: float, phase: float) -> float:
        """采样程序化标记明暗值 b ∈ [0, 1]（后续严格量化到 4 档整数线宽）。"""
        if self._pattern == "brand":
            # 菱形标徽 + 倾斜光圈对位
            dx = abs(u - 0.5) * 2.0
            dy = abs(v - 0.5) * 2.0
            diamond = max(0.0, 1.0 - (dx + dy) * 0.85)
            wave = 0.22 * math.sin(u * math.tau + phase * 0.5)
            return max(0.0, min(1.0, diamond + 0.18 + wave))
        if self._pattern == "data":
            # 钟形统计分布曲线场
            center = 0.5 + 0.08 * math.sin(phase * 0.4)
            bell = math.exp(-((u - center) ** 2) / 0.095)
            vert = 1.0 - abs(v - (1.0 - bell * 0.72)) * 1.35
            return max(0.0, min(1.0, vert * 0.85 + 0.12))
        if self._pattern == "analysis":
            # 同心干涉波纹场（径向采样）
            r = math.hypot((u - 0.5) * 2.1, (v - 0.5) * 1.8)
            rings = 0.5 + 0.5 * math.cos(r * 5.2 - phase * 0.7)
            env = math.exp(-r * 0.55)
            return max(0.0, min(1.0, rings * env + 0.14))
        # 默认 wave：双频漂移机械线场
        w1 = 0.5 + 0.5 * math.sin(u * math.tau * 1.5 + phase * 0.65 + v * 1.4)
        w2 = 0.5 + 0.5 * math.cos(u * math.tau * 0.75 - phase * 0.4 + v * 2.2)
        return max(0.0, min(1.0, 0.58 * w1 + 0.42 * w2))

    @classmethod
    def quantize_width(cls, brightness: float) -> int:
        """将 [0, 1] 亮度严格量化为 {1, 2, 3, 4} 四档离散整数线宽。"""
        b = max(0.0, min(1.0, float(brightness)))
        if b < 0.28:
            return cls.QUANTIZED_WIDTHS[0]
        if b < 0.54:
            return cls.QUANTIZED_WIDTHS[1]
        if b < 0.78:
            return cls.QUANTIZED_WIDTHS[2]
        return cls.QUANTIZED_WIDTHS[3]

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect())
        if rect.width() <= 4 or rect.height() <= 4:
            return

        bg_hex, line_hex = _FIELD_SURFACES.get(self._surface, _FIELD_SURFACES["pale"])
        clip = QPainterPath()
        radius = min(self._corner_radius, rect.width() / 2.0, rect.height() / 2.0)
        clip.addRoundedRect(rect, radius, radius)
        painter.setClipPath(clip)
        painter.fillPath(clip, QColor(bg_hex))

        # 若为浅底 pale，保留极细 1px #d9dbd5 边线与纸面区分
        if self._surface == "pale":
            painter.setPen(QPen(QColor("#d9dbd5"), 1.0))
            painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

        pad_x = max(6.0, min(16.0, rect.width() * 0.08))
        pad_y = max(5.0, min(12.0, rect.height() * 0.14))
        inner = rect.adjusted(pad_x, pad_y, -pad_x, -pad_y)
        if inner.width() <= 4 or inner.height() <= 4:
            return

        n_cols = self._columns
        n_rows = self._rows
        col_step = inner.width() / max(1, n_cols - 1) if n_cols > 1 else inner.width()
        row_h = inner.height() / n_rows
        v_gap = max(2.0, row_h * 0.20) if n_rows > 1 else 0.0
        line_col = QColor(line_hex)
        used: set[int] = set()

        for c in range(n_cols):
            u = c / max(1, n_cols - 1) if n_cols > 1 else 0.5
            x = inner.left() + c * col_step + self._spring_offset
            for r in range(n_rows):
                v = (r + 0.5) / n_rows
                brightness = self._sample_brightness(u, v, self._phase)
                w_px = self.quantize_width(brightness)
                used.add(w_px)
                y1 = inner.top() + r * row_h + v_gap * 0.5
                y2 = inner.top() + (r + 1) * row_h - v_gap * 0.5
                if y2 <= y1:
                    continue
                pen = QPen(line_col, float(w_px))
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                painter.setPen(pen)
                painter.drawLine(QPointF(x, y1), QPointF(x, y2))

        self._last_widths_used = used


def apply_soft_shadow(
    widget: QWidget,
    *,
    blur: float = 24.0,
    offset_y: float = 8.0,
    color: QColor | None = None,
) -> QGraphicsDropShadowEffect:
    """保留兼容工具函数；量化线场下阴影极轻（<= 8% 墨色透明度）。"""
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(float(blur))
    effect.setOffset(0.0, float(offset_y))
    effect.setColor(color or QColor(32, 34, 32, 20))
    widget.setGraphicsEffect(effect)
    return effect


class SoftIconChip(QLabel):
    """量化线场图标徽章：1px 极细线框、Pale/Blue/Night/Red 语义色，悬停描边切换检测蓝 #267dff。"""

    _PALETTES = {
        "indigo": (QColor("#eeeeeb"), QColor("#eeeeeb"), QColor("#2152e7"), QColor("#d9dbd5")),
        "mint": (QColor("#eeeeeb"), QColor("#eeeeeb"), QColor("#202220"), QColor("#d9dbd5")),
        "amber": (QColor("#fafaf8"), QColor("#fafaf8"), QColor("#ec353e"), QColor("#ec353e")),
        "blossom": (QColor("#fafaf8"), QColor("#fafaf8"), QColor("#ec353e"), QColor("#ec353e")),
        "slate": (QColor("#eeeeeb"), QColor("#eeeeeb"), QColor("#686b64"), QColor("#d9dbd5")),
        "blue": (QColor("#2152e7"), QColor("#2152e7"), QColor("#fafaf8"), QColor("#2152e7")),
        "night": (QColor("#111212"), QColor("#111212"), QColor("#fafaf8"), QColor("#111212")),
    }
    _DARK_PALETTES = {
        "indigo": (QColor("#1b1d1b"), QColor("#1b1d1b"), QColor("#fafaf8"), QColor("#2d302c")),
        "mint": (QColor("#1b1d1b"), QColor("#1b1d1b"), QColor("#fafaf8"), QColor("#2d302c")),
        "amber": (QColor("#1e1617"), QColor("#1e1617"), QColor("#ff6b72"), QColor("#ec353e")),
        "blossom": (QColor("#1e1617"), QColor("#1e1617"), QColor("#ff6b72"), QColor("#ec353e")),
        "slate": (QColor("#1b1d1b"), QColor("#1b1d1b"), QColor("#92968e"), QColor("#2d302c")),
        "blue": (QColor("#2152e7"), QColor("#2152e7"), QColor("#fafaf8"), QColor("#2152e7")),
        "night": (QColor("#111212"), QColor("#111212"), QColor("#fafaf8"), QColor("#2d302c")),
    }

    def __init__(self, glyph: str, *, variant: str = "indigo", size: int = 36, font_pt: int = 12, parent=None):
        super().__init__("", parent)
        self.setObjectName("iconChip")
        self.setProperty("chipVariant", variant)
        self._variant = variant
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon_name = resolve_icon_name(glyph)
        self._radius = size // 2
        self._font_pt = font_pt
        self._hover_t = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(DURATION_FAST)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_hover_t)
        self._apply_style(0.0)

    def _active_palette(self):
        table = self._DARK_PALETTES if is_dark_theme() else self._PALETTES
        return table.get(self._variant, table["indigo"])

    def _on_hover_t(self, val: float) -> None:
        self._hover_t = max(0.0, min(1.0, float(val)))
        self._apply_style(self._hover_t)
        self.update()

    def _apply_style(self, t: float) -> None:
        rest_bg, _hover_bg, fg, ring_base = self._active_palette()
        border_col = blend_color(ring_base, QColor("#267dff"), t)
        self.setStyleSheet(
            f"background-color: {rest_bg.name()}; color: {fg.name()}; "
            f"border: 1px solid {border_col.name()}; border-radius: {self._radius}px; "
            f"font-size: {self._font_pt}pt; font-weight: 500;"
        )

    def _animate_to(self, target: float) -> None:
        dur = effective_duration(DURATION_FAST)
        self._anim.stop()
        if dur <= 0:
            self._on_hover_t(target)
            return
        self._anim.setDuration(dur)
        self._anim.setStartValue(self._hover_t)
        self._anim.setEndValue(target)
        self._anim.start()

    def enterEvent(self, event):  # noqa: N802
        super().enterEvent(event)
        self._animate_to(1.0)

    def leaveEvent(self, event):  # noqa: N802
        super().leaveEvent(event)
        self._animate_to(0.0)

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        rest_bg, _hover_bg, fg, ring_base = self._active_palette()
        border_col = blend_color(ring_base, QColor("#267dff"), self._hover_t)
        painter.setPen(QPen(border_col, 1.15))
        painter.setBrush(rest_bg)
        painter.drawEllipse(rect)

        icon_side = rect.width() * 0.52
        icon_rect = QRectF(
            rect.center().x() - icon_side / 2.0,
            rect.center().y() - icon_side / 2.0,
            icon_side,
            icon_side,
        )
        draw_vector_icon(painter, self._icon_name, icon_rect, fg)


class SoftCard(QFrame):
    """量化线场 17px 圆角主卡片（静态零阴影，1px #d9dbd5 描边，悬停可触发 8% 轻阴影）。"""

    def __init__(self, *, hover_glow: bool = True, parent=None):
        super().__init__(parent)
        self.setObjectName("softCard")
        self._hover_glow = hover_glow
        self._shell: SoftCardShell | None = None

    def enterEvent(self, event):  # noqa: N802
        super().enterEvent(event)
        if self._hover_glow and self._shell is not None:
            self._shell.set_hovered(True)

    def leaveEvent(self, event):  # noqa: N802
        super().leaveEvent(event)
        if self._hover_glow and self._shell is not None:
            self._shell.set_hovered(False)


class SoftCardShell(QWidget):
    """量化线场卡片壳层：静态严格无阴影（Elevation: none），仅在 hover 时呈现规范的 8% 墨色轻阴影。"""

    def __init__(
        self,
        card: QFrame,
        *,
        pad_left: int = 4,
        pad_top: int = 4,
        pad_right: int = 4,
        pad_bottom: int = 6,
        radius: int = 17,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("cardShell")
        self._card = card
        self._radius = int(radius)
        self._hover_t = 0.0
        if isinstance(card, SoftCard):
            card._shell = self
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(DURATION_STANDARD)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_value)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(pad_left, pad_top, pad_right, pad_bottom)
        layout.setSpacing(0)
        layout.addWidget(card)

    def set_hovered(self, hovered: bool) -> None:
        dur = effective_duration(DURATION_STANDARD)
        target = 1.0 if hovered else 0.0
        self._anim.stop()
        if dur <= 0:
            self._on_anim_value(target)
            return
        self._anim.setDuration(dur)
        self._anim.setStartValue(self._hover_t)
        self._anim.setEndValue(target)
        self._anim.start()

    def _on_anim_value(self, value: float) -> None:
        self._hover_t = max(0.0, min(1.0, float(value)))
        self.update()

    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        if self._hover_t <= 0.01:
            return
        rect = self._card.geometry()
        if not rect.isValid():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        # 仅 hover 态渲染规范的 0 12px 32px rgba(32, 34, 32, 0.08) 轻阴影
        t = self._hover_t
        for spread, y_off, base_alpha in ((1, 3, 7), (3, 6, 6), (6, 9, 4), (9, 12, 3)):
            alpha = int(round(base_alpha * t))
            if alpha <= 0:
                continue
            painter.setBrush(QColor(32, 34, 32, alpha))
            srect = rect.adjusted(-spread, y_off - spread // 2, spread, y_off + spread)
            painter.drawRoundedRect(srect, self._radius + spread * 0.35, self._radius + spread * 0.35)


def wrap_soft_card(
    card: QFrame,
    *,
    pad_left: int = 4,
    pad_top: int = 4,
    pad_right: int = 4,
    pad_bottom: int = 6,
) -> SoftCardShell:
    """用 17px 圆角 SoftCardShell 包裹卡片（静态无投影，悬停 8% 轻阴影）。"""
    return SoftCardShell(
        card,
        pad_left=pad_left,
        pad_top=pad_top,
        pad_right=pad_right,
        pad_bottom=pad_bottom,
        radius=17,
    )


def build_card_header(
    title: str,
    *,
    glyph: str,
    variant: str = "indigo",
    subtitle: str | None = None,
    chip_size: int = 32,
) -> tuple[QHBoxLayout, SoftIconChip, QLabel]:
    """构建量化线场标准卡片头：1px 极细图标徽章 + 衬线标题（可选无衬线副标题）。"""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 2)
    row.setSpacing(10)
    chip = SoftIconChip(glyph, variant=variant, size=chip_size, font_pt=11)
    row.addWidget(chip, 0)
    title_lbl = ElidedLabel(title, elide_mode=Qt.TextElideMode.ElideRight)
    title_lbl.setObjectName("cardTitle")
    if subtitle:
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        col.addWidget(title_lbl)
        sub_lbl = QLabel(subtitle)
        sub_lbl.setObjectName("muted")
        col.addWidget(sub_lbl)
        row.addLayout(col, 1)
    else:
        row.addWidget(title_lbl, 1)
    return row, chip, title_lbl


class SoftPrimaryButton(QPushButton):
    """量化线场主行动按钮：电光蓝 #2152e7 实心全圆角胶囊（无渐变、无重阴影，聚焦显示 2px 检测蓝外环）。"""

    _C_REST = QColor("#2152e7")
    _C_HOVER = QColor("#1b45c7")
    _C_PRESS = QColor("#1638a3")
    _C_DISABLED_LIGHT = QColor("#d9dbd5")
    _C_DISABLED_DARK = QColor("#2d302c")

    def __init__(self, text: str = "", *, icon_name: str | None = None, parent=None):
        super().__init__(text, parent)
        self.setObjectName("primaryButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._icon_name = icon_name
        self._hover_t = 0.0
        self._press_t = 0.0
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(DURATION_FAST)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._on_hover_changed)

        self._press_anim = QVariantAnimation(self)
        self._press_anim.setDuration(100)
        self._press_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._press_anim.valueChanged.connect(self._on_press_changed)

    def _on_hover_changed(self, value: float) -> None:
        self._hover_t = max(0.0, min(1.0, float(value)))
        self.update()

    def _on_press_changed(self, value: float) -> None:
        self._press_t = max(0.0, min(1.0, float(value)))
        self.update()

    def _animate_hover(self, target: float) -> None:
        dur = effective_duration(DURATION_FAST)
        self._hover_anim.stop()
        if dur <= 0:
            self._on_hover_changed(target)
            return
        self._hover_anim.setDuration(dur)
        self._hover_anim.setStartValue(self._hover_t)
        self._hover_anim.setEndValue(target)
        self._hover_anim.start()

    def _animate_press(self, target: float) -> None:
        dur = effective_duration(100)
        self._press_anim.stop()
        if dur <= 0:
            self._on_press_changed(target)
            return
        self._press_anim.setDuration(dur)
        self._press_anim.setStartValue(self._press_t)
        self._press_anim.setEndValue(target)
        self._press_anim.start()

    def setEnabled(self, enabled: bool) -> None:  # noqa: N802
        super().setEnabled(enabled)
        if not enabled:
            self._hover_t = 0.0
            self._press_t = 0.0
        self.update()

    def enterEvent(self, event):  # noqa: N802
        super().enterEvent(event)
        if self.isEnabled():
            self._animate_hover(1.0)

    def leaveEvent(self, event):  # noqa: N802
        super().leaveEvent(event)
        if self.isEnabled():
            self._animate_hover(0.0)
            if self._press_t > 0.0:
                self._animate_press(0.0)

    def mousePressEvent(self, event):  # noqa: N802
        super().mousePressEvent(event)
        if self.isEnabled():
            self._animate_press(1.0)

    def mouseReleaseEvent(self, event):  # noqa: N802
        super().mouseReleaseEvent(event)
        if self.isEnabled():
            self._animate_press(0.0)

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        full = QRectF(self.rect())
        if full.width() <= 4 or full.height() <= 4:
            return

        inset = 2.0 + 1.0 * self._press_t
        rect = full.adjusted(inset, inset, -inset, -inset)
        radius = rect.height() / 2.0

        # 键盘焦点 1.5px 检测蓝外环（offset 2px）
        if self.hasFocus() and self.isEnabled():
            painter.setPen(QPen(QColor("#267dff"), 1.6))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            outer_r = full.adjusted(0.8, 0.8, -0.8, -0.8)
            painter.drawRoundedRect(outer_r, outer_r.height() / 2.0, outer_r.height() / 2.0)

        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)

        if not self.isEnabled():
            fill = self._C_DISABLED_DARK if is_dark_theme() else self._C_DISABLED_LIGHT
            fg = QColor("#62665f" if is_dark_theme() else "#686b64")
        else:
            fill = blend_color(self._C_REST, self._C_HOVER, self._hover_t)
            fill = blend_color(fill, self._C_PRESS, self._press_t)
            fg = QColor("#fafaf8")

        painter.fillPath(path, fill)
        if self.isEnabled() and self._hover_t > 0.05:
            painter.setPen(QPen(QColor(38, 125, 255, int(round(200 * self._hover_t))), 1.2))
            painter.drawRoundedRect(rect, radius, radius)

        font = self.font()
        font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)
        text = self.text()
        fm = QFontMetrics(font)
        max_text_w = max(24.0, rect.width() - (42.0 if self._icon_name else 20.0))
        elided_text = fm.elidedText(text, Qt.TextElideMode.ElideRight, int(max_text_w))
        text_w = fm.horizontalAdvance(elided_text)

        if self._icon_name:
            icon_sz = 14.0
            gap = 7.0
            total_w = icon_sz + gap + text_w
            start_x = rect.center().x() - total_w / 2.0
            icon_rect = QRectF(start_x, rect.center().y() - icon_sz / 2.0, icon_sz, icon_sz)
            draw_vector_icon(painter, self._icon_name, icon_rect, fg)
            text_rect = QRectF(start_x + icon_sz + gap, rect.top(), text_w + 4.0, rect.height())
            painter.setPen(fg)
            painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), elided_text)
        else:
            painter.setPen(fg)
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), elided_text)


class SoftStepButton(QPushButton):
    """左侧工作流量化步骤按钮：等宽 01–04 坐标徽章、电光蓝激活态、墨色完成态与检测蓝悬停边线。"""

    def __init__(self, number: str, label: str, parent=None):
        super().__init__(f"{number}  {label}", parent)
        self._step_number = number
        self._step_label = label
        self._hovered = False
        self.setObjectName("stepButton")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enterEvent(self, event):  # noqa: N802
        super().enterEvent(event)
        self._hovered = True
        self.update()

    def leaveEvent(self, event):  # noqa: N802
        super().leaveEvent(event)
        self._hovered = False
        self.update()

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.8, 0.8, -0.8, -0.8)
        if rect.width() <= 4 or rect.height() <= 4:
            return

        compact = str(self.property("compact") or "").lower() == "true"
        state = str(self.property("stepState") or "upcoming")
        checked = self.isChecked()
        enabled = self.isEnabled()
        dark = is_dark_theme()
        tok = theme_tokens()

        if checked:
            painter.setPen(QPen(QColor("#2152e7"), 1.2))
            painter.setBrush(QColor(tok["surface_subtle"]))
            painter.drawRoundedRect(rect, 12.0, 12.0)
        elif self._hovered and enabled:
            painter.setPen(QPen(QColor("#267dff"), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect, 12.0, 12.0)

        badge_sz = 26.0 if compact else 22.0
        bx = rect.center().x() - badge_sz / 2.0 if compact else rect.left() + 9.0
        by = rect.center().y() - badge_sz / 2.0
        badge_rect = QRectF(bx, by, badge_sz, badge_sz)

        if checked:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#2152e7"))
            painter.drawEllipse(badge_rect)
            badge_fg = QColor("#fafaf8")
            draw_check = False
        elif state == "complete":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#fafaf8" if dark else "#202220"))
            painter.drawEllipse(badge_rect)
            badge_fg = QColor("#111212" if dark else "#fafaf8")
            draw_check = True
        else:
            painter.setPen(QPen(QColor(tok["rule"]), 1.1))
            painter.setBrush(QColor(tok["cloud"]))
            painter.drawEllipse(badge_rect)
            badge_fg = QColor(tok["muted"] if enabled else tok["muted_soft"])
            draw_check = False

        if draw_check:
            icon_rect = badge_rect.adjusted(4.5, 4.5, -4.5, -4.5)
            draw_vector_icon(painter, "check", icon_rect, badge_fg)
        else:
            num_font = QFont("Consolas", 8)
            num_font.setPointSizeF(7.8 if not compact else 8.1)
            num_font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(num_font)
            painter.setPen(badge_fg)
            painter.drawText(badge_rect, int(Qt.AlignmentFlag.AlignCenter), self._step_number)

        if not compact:
            label_font = QFont(self.font())
            label_font.setPointSizeF(8.9)
            label_font.setWeight(QFont.Weight.DemiBold if checked else QFont.Weight.Medium)
            painter.setFont(label_font)
            if not enabled:
                text_col = QColor(tok["muted_soft"])
            elif checked:
                text_col = QColor("#fafaf8" if dark else "#2152e7")
            elif state == "complete":
                text_col = QColor(tok["text"])
            elif self._hovered:
                text_col = QColor(tok["text"])
            else:
                text_col = QColor(tok["muted"])
            painter.setPen(text_col)
            text_rect = QRectF(
                badge_rect.right() + 9.0,
                rect.top(),
                max(10.0, rect.right() - badge_rect.right() - 14.0),
                rect.height(),
            )
            elided = QFontMetrics(label_font).elidedText(
                self._step_label, Qt.TextElideMode.ElideRight, int(text_rect.width())
            )
            painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), elided)


class NoWheelComboBox(QComboBox):
    """忽略未展开时的鼠标滚轮事件，自绘右侧尖角箭头（悬停/聚焦转检测蓝 #267dff）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event):  # noqa: N802
        event.ignore()

    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        dark = is_dark_theme()
        if not self.isEnabled():
            col = QColor("#4a4e48" if dark else "#c8cbc3")
        elif self.hasFocus() or self.underMouse():
            col = QColor("#267dff")
        else:
            col = QColor("#92968e" if dark else "#686b64")
        r = QRectF(self.rect())
        cx = r.right() - 14.0
        cy = r.center().y() + 0.5
        pen = QPen(col, 1.65)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawLine(QPointF(cx - 3.8, cy - 1.8), QPointF(cx, cy + 2.0))
        painter.drawLine(QPointF(cx, cy + 2.0), QPointF(cx + 3.8, cy - 1.8))


class NoWheelSpinBox(QSpinBox):
    """忽略鼠标滚轮事件，自绘上下微调尖角箭头（悬停/聚焦转检测蓝 #267dff）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event):  # noqa: N802
        event.ignore()

    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        dark = is_dark_theme()
        if not self.isEnabled():
            col = QColor("#4a4e48" if dark else "#c8cbc3")
        elif self.hasFocus() or self.underMouse():
            col = QColor("#267dff")
        else:
            col = QColor("#92968e" if dark else "#686b64")
        r = QRectF(self.rect())
        cx = r.right() - 12.0
        cy = r.center().y()
        pen = QPen(col, 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawLine(QPointF(cx - 3.0, cy - 2.2), QPointF(cx, cy - 5.2))
        painter.drawLine(QPointF(cx, cy - 5.2), QPointF(cx + 3.0, cy - 2.2))
        painter.drawLine(QPointF(cx - 3.0, cy + 2.2), QPointF(cx, cy + 5.2))
        painter.drawLine(QPointF(cx, cy + 5.2), QPointF(cx + 3.0, cy + 2.2))


class CheckableItemDelegate(QStyledItemDelegate):
    """多选因子列表委托：电光蓝复选框 + 1px 建筑描边 + 等宽语义微标签（数值/分类/序号）。"""

    BOX_SIZE = 16
    LEFT_PAD = 8
    TEXT_GAP = 9

    @staticmethod
    def _split_display(text: str) -> tuple[str, str, tuple[QColor, QColor, QColor] | None]:
        m = _FACTOR_TAG_RE.match(text.strip())
        if not m:
            return text, "", None
        head = m.group("head").strip()
        meta = m.group("meta").strip()
        dark = is_dark_theme()
        if "数值" in meta:
            return (
                head,
                meta,
                (QColor("#1c2230"), QColor("#fafaf8"), QColor("#2152e7"))
                if dark
                else (QColor("#fafaf8"), QColor("#2152e7"), QColor("#2152e7")),
            )
        if "分类" in meta:
            return (
                head,
                meta,
                (QColor("#1b1d1b"), QColor("#fafaf8"), QColor("#3a3e39"))
                if dark
                else (QColor("#eeeeeb"), QColor("#202220"), QColor("#c8cbc3")),
            )
        if "序号" in meta or "ID" in meta or "常量" in meta:
            return (
                head,
                meta,
                (QColor("#191b19"), QColor("#92968e"), QColor("#2d302c"))
                if dark
                else (QColor("#fafaf8"), QColor("#686b64"), QColor("#d9dbd5")),
            )
        return text, "", None

    def paint(self, painter: QPainter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        dark = is_dark_theme()
        tok = theme_tokens()
        rect = option.rect.adjusted(2, 2, -2, -2)

        if selected:
            painter.setPen(QPen(QColor("#2152e7"), 1.0))
            painter.setBrush(QColor(tok["selection_bg"]))
            painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 9.0, 9.0)
        elif hovered:
            painter.setPen(QPen(QColor("#267dff"), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 9.0, 9.0)

        box_x = rect.left() + self.LEFT_PAD
        box_y = rect.center().y() - self.BOX_SIZE // 2
        box_rect = QRect(box_x, box_y, self.BOX_SIZE, self.BOX_SIZE)
        if selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#2152e7"))
            painter.drawRoundedRect(box_rect, 4, 4)
            pen = QPen(QColor("#fafaf8"), 1.9)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawLine(box_x + 4, box_y + 8, box_x + 7, box_y + 11)
            painter.drawLine(box_x + 7, box_y + 11, box_x + 12, box_y + 5)
        else:
            painter.setPen(QPen(QColor("#267dff" if hovered else tok["hairline_strong"]), 1.3))
            painter.setBrush(QColor(tok["input_bg"]))
            painter.drawRoundedRect(box_rect, 4, 4)

        raw_text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        head_text, meta_text, pill_colors = self._split_display(raw_text)

        right_limit = rect.right() - 8
        if meta_text and pill_colors is not None and rect.width() >= 190:
            pill_bg, pill_fg, pill_bd = pill_colors
            pill_font = QFont("Consolas", 8)
            pill_font.setPointSizeF(7.4)
            pfm = QFontMetrics(pill_font)
            short_meta = meta_text if pfm.horizontalAdvance(meta_text) <= 108 else pfm.elidedText(
                meta_text, Qt.TextElideMode.ElideRight, 108
            )
            pill_w = pfm.horizontalAdvance(short_meta) + 12
            pill_h = 19
            pill_rect = QRectF(
                right_limit - pill_w,
                rect.center().y() - pill_h / 2.0,
                pill_w,
                pill_h,
            )
            painter.setPen(QPen(pill_bd, 0.9))
            painter.setBrush(pill_bg)
            painter.drawRoundedRect(pill_rect, 9.5, 9.5)
            painter.setFont(pill_font)
            painter.setPen(pill_fg)
            painter.drawText(pill_rect, int(Qt.AlignmentFlag.AlignCenter), short_meta)
            right_limit = int(pill_rect.left()) - 6
            display_text = head_text
        else:
            display_text = raw_text

        text_rect = QRect(
            box_rect.right() + self.TEXT_GAP,
            rect.top(),
            max(10, right_limit - box_rect.right() - self.TEXT_GAP),
            rect.height(),
        )
        font = QFont(option.font)
        font.setWeight(QFont.Weight.DemiBold if selected else QFont.Weight.Normal)
        painter.setFont(font)
        if selected:
            painter.setPen(QColor("#fafaf8" if dark else "#2152e7"))
        else:
            painter.setPen(QColor(tok["text"]))
        elided = QFontMetrics(font).elidedText(display_text, Qt.TextElideMode.ElideRight, text_rect.width())
        painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), elided)
        painter.restore()

    def sizeHint(self, option, index):  # noqa: N802
        base = super().sizeHint(option, index)
        return QSize(base.width() + self.BOX_SIZE + self.LEFT_PAD + self.TEXT_GAP + 10, max(34, base.height() + 8))


class CheckableFactorList(QListWidget):
    """带直观复选框与关键词过滤辅助方法的多选因子列表（保持 MultiSelection 与 isSelected 语义）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        self.setItemDelegate(CheckableItemDelegate(self))
        self.setMouseTracking(True)

    def apply_filter(self, keyword: str) -> int:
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
        opt = QStyleOption()
        opt.initFrom(self)
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_Widget, opt, painter, self)
        metrics = QFontMetrics(self.font())
        rect = self.contentsRect()
        elided = metrics.elidedText(self.text(), self._elide_mode, max(10, rect.width()))
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(rect, int(self.alignment() | Qt.AlignmentFlag.AlignVCenter), elided)


class StatusPillLabel(ElidedLabel):
    """Studio Nav 等宽坐标状态胶囊：左侧绘制精简语义圆点（电光蓝 / 信号红 / 墨灰）。"""

    def _dot_color(self) -> QColor:
        t = self.text()
        if any(k in t for k in ("失败", "错误", "提示", "取消", "更改")):
            return QColor("#ec353e")
        if any(k in t for k in ("完成", "已加载", "已生成", "已保存", "已排除", "已根据", "正在", "已复制")):
            return QColor("#2152e7")
        return QColor("#686b64")

    def sizeHint(self):  # noqa: N802
        base = super().sizeHint()
        return QSize(base.width() + 18, base.height())

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        opt = QStyleOption()
        opt.initFrom(self)
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_Widget, opt, painter, self)

        rect = self.contentsRect()
        dot_col = self._dot_color()
        cx = rect.left() + 5.5
        cy = rect.center().y() + 0.5
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(dot_col)
        painter.drawEllipse(QPointF(cx, cy), 3.0, 3.0)

        text_rect = rect.adjusted(15, 0, 0, 0)
        metrics = QFontMetrics(self.font())
        elided = metrics.elidedText(self.text(), self._elide_mode, max(10, text_rect.width()))
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), elided)


class EmptyStateCard(QFrame):
    """量化线场 17px 空状态引导卡片：内嵌四档竖线生成式标识条 + 衬线标题 + 等宽格式标签 + 胶囊按钮。"""

    def __init__(
        self,
        *,
        icon_name: str,
        variant: str = "indigo",
        title: str,
        description: str,
        badges: tuple[str, ...] = (),
        action_text: str | None = None,
        action_callback=None,
        subtle: bool = False,
        field_surface: str | None = None,
        field_pattern: str = "data",
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("emptyStateCard")
        if subtle:
            self.setProperty("emptyTone", "subtle")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 14, 24, 14)
        outer.setSpacing(7)
        outer.addStretch(1)

        self.line_field: QuantizedLineFieldWidget | None = None
        if field_surface:
            field = QuantizedLineFieldWidget(
                surface=field_surface,
                pattern=field_pattern,
                columns=20,
                rows=3,
                corner_radius=12.0,
                parent=self,
            )
            field.setFixedSize(168, 46)
            outer.addWidget(field, 0, Qt.AlignmentFlag.AlignHCenter)
            self.line_field = field
        else:
            chip = SoftIconChip(icon_name, variant=variant, size=38, font_pt=13)
            outer.addWidget(chip, 0, Qt.AlignmentFlag.AlignHCenter)

        title_lbl = QLabel(title)
        title_lbl.setObjectName("emptyTitle")
        title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(title_lbl)

        desc_lbl = QLabel(description)
        desc_lbl.setObjectName("emptyDesc")
        desc_lbl.setWordWrap(True)
        desc_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        desc_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        outer.addWidget(desc_lbl)

        if badges:
            badge_row = QHBoxLayout()
            badge_row.setSpacing(6)
            badge_row.addStretch(1)
            for b in badges:
                lbl = QLabel(b)
                lbl.setObjectName("formatPill")
                badge_row.addWidget(lbl)
            badge_row.addStretch(1)
            outer.addLayout(badge_row)

        self.action_button: QPushButton | None = None
        if action_text:
            btn = QPushButton(action_text)
            btn.setObjectName("secondaryButton")
            btn.setIcon(vector_icon("folder", "#2152e7", size=14))
            btn.setIconSize(QSize(14, 14))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if action_callback is not None:
                btn.clicked.connect(action_callback)
            outer.addSpacing(2)
            outer.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
            self.action_button = btn

        outer.addStretch(1)


class DropOverlay(QWidget):
    """拖入 Excel / CSV 悬停工作台时的量化线场引导蒙层（2px 检测蓝 #267dff 扫描框 + 纸面/暗夜卡）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._file_name = ""
        self.hide()

    def show_for_file(self, file_name: str = "") -> None:
        self._file_name = file_name
        if self.parentWidget() is not None:
            self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()
        self.update()

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        dark = is_dark_theme()
        full = QRectF(self.rect())
        painter.fillRect(full, QColor(17, 18, 18, 214) if dark else QColor(250, 250, 248, 214))

        inset = full.adjusted(22, 22, -22, -22)
        pen = QPen(QColor("#267dff"), 2.0, Qt.PenStyle.DashLine)
        pen.setDashPattern([6.0, 5.0])
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(inset, 17.0, 17.0)

        card_w = min(380.0, inset.width() - 40.0)
        card_h = 148.0
        card = QRectF(
            inset.center().x() - card_w / 2.0,
            inset.center().y() - card_h / 2.0,
            card_w,
            card_h,
        )
        painter.setPen(QPen(QColor("#2152e7"), 1.2))
        painter.setBrush(QColor("#151715" if dark else "#fafaf8"))
        painter.drawRoundedRect(card, 17.0, 17.0)

        icon_bg = QRectF(card.center().x() - 22.0, card.top() + 20.0, 44.0, 44.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#2152e7"))
        painter.drawEllipse(icon_bg)
        draw_vector_icon(painter, "upload", icon_bg.adjusted(10.0, 10.0, -10.0, -10.0), QColor("#fafaf8"))

        title_font = QFont("Georgia", 12)
        painter.setFont(title_font)
        painter.setPen(QColor("#fafaf8" if dark else "#202220"))
        painter.drawText(
            QRectF(card.left() + 16.0, icon_bg.bottom() + 10.0, card.width() - 32.0, 24.0),
            int(Qt.AlignmentFlag.AlignCenter),
            "松开鼠标，立即导入数据文件",
        )

        sub_font = QFont("Consolas", 9)
        painter.setFont(sub_font)
        painter.setPen(QColor("#2152e7" if not dark else "#fafaf8") if self._file_name else QColor("#686b64"))
        sub_text = self._file_name or ".xlsx · .xlsm · .csv"
        elided = QFontMetrics(sub_font).elidedText(sub_text, Qt.TextElideMode.ElideMiddle, int(card.width() - 36))
        painter.drawText(
            QRectF(card.left() + 16.0, icon_bg.bottom() + 36.0, card.width() - 32.0, 22.0),
            int(Qt.AlignmentFlag.AlignCenter),
            elided,
        )


class CopyableTableView(QTableView):
    """支持 Ctrl+C 制表符格式复制（直接粘贴进 Excel）与右键快捷菜单的数据预览表。"""

    copied = Signal(int, int)
    inspect_column_requested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

    def keyPressEvent(self, event):  # noqa: N802
        if event.matches(QKeySequence.StandardKey.Copy):
            if self.copy_selection_to_clipboard(include_headers=False):
                event.accept()
                return
        super().keyPressEvent(event)

    def copy_selection_to_clipboard(self, *, include_headers: bool = False) -> bool:
        sel_model = self.selectionModel()
        model = self.model()
        if sel_model is None or model is None:
            return False
        indexes = sel_model.selectedIndexes()
        if not indexes:
            cur = self.currentIndex()
            if not cur.isValid():
                return False
            indexes = [cur]

        rows = sorted({idx.row() for idx in indexes})
        cols = sorted({idx.column() for idx in indexes})
        selected_set = {(idx.row(), idx.column()) for idx in indexes}

        def _clean_cell(val) -> str:
            text = "" if val is None else str(val)
            return text.replace("\t", " ").replace("\r\n", " ").replace("\n", " ")

        lines: list[str] = []
        if include_headers:
            headers = [
                _clean_cell(model.headerData(c, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole))
                for c in cols
            ]
            lines.append("\t".join(headers))
        for r in rows:
            row_cells = []
            for c in cols:
                if (r, c) in selected_set:
                    val = model.data(model.index(r, c), Qt.ItemDataRole.DisplayRole)
                    row_cells.append(_clean_cell(val))
                else:
                    row_cells.append("")
            lines.append("\t".join(row_cells))

        clipboard = QApplication.clipboard()
        if clipboard is None:
            return False
        clipboard.setText("\n".join(lines))
        self.copied.emit(len(rows), len(cols))
        return True

    def _show_context_menu(self, pos) -> None:
        model = self.model()
        if model is None or model.rowCount() <= 0 or model.columnCount() <= 0:
            return
        idx = self.indexAt(pos)
        col = idx.column() if idx.isValid() else (self.currentIndex().column() if self.currentIndex().isValid() else -1)
        menu = QMenu(self)
        act_copy = QAction("复制所选单元格 (Ctrl+C)", menu)
        act_copy.triggered.connect(lambda: self.copy_selection_to_clipboard(include_headers=False))
        act_copy_hdr = QAction("复制所选单元格（含表头）", menu)
        act_copy_hdr.triggered.connect(lambda: self.copy_selection_to_clipboard(include_headers=True))
        menu.addAction(act_copy)
        menu.addAction(act_copy_hdr)
        if col >= 0:
            menu.addSeparator()
            col_name = str(model.headerData(col, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole) or f"第 {col + 1} 列")
            act_inspect = QAction(f"查看「{col_name}」列完整体检…", menu)
            act_inspect.triggered.connect(lambda _c=False, c_idx=col: self.inspect_column_requested.emit(c_idx))
            menu.addAction(act_inspect)
        menu.exec(self.viewport().mapToGlobal(pos))


class HistoryItemDelegate(QStyledItemDelegate):
    """历史报告弹窗双行卡片委托：1px 建筑标尺描边、电光蓝选中态、检测蓝悬停边线与等宽坐标时间戳。"""

    def paint(self, painter: QPainter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        dark = is_dark_theme()
        tok = theme_tokens()
        rect = option.rect.adjusted(2, 3, -2, -3)

        if selected:
            painter.setPen(QPen(QColor("#2152e7"), 1.25))
            painter.setBrush(QColor(tok["selection_bg"]))
        elif hovered:
            painter.setPen(QPen(QColor("#267dff"), 1.0))
            painter.setBrush(QColor(tok["cloud"]))
        else:
            painter.setPen(QPen(QColor(tok["rule"]), 1.0))
            painter.setBrush(QColor(tok["cloud"]))
        painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 12.0, 12.0)

        meta = index.data(Qt.ItemDataRole.UserRole + 2)
        if not isinstance(meta, dict):
            super().paint(painter, option, index)
            painter.restore()
            return

        method = str(meta.get("method") or "未知记录")
        n_text = str(meta.get("n_text") or "")
        file_name = str(meta.get("file_name") or "")
        stamp = str(meta.get("stamp") or "")
        conclusion = str(meta.get("conclusion") or "")

        inner = rect.adjusted(12, 8, -12, -8)
        top_h = 22

        stamp_font = QFont("Consolas", 8)
        stamp_font.setPointSizeF(7.9)
        sfm = QFontMetrics(stamp_font)
        stamp_w = sfm.horizontalAdvance(stamp) + 4 if stamp else 0
        if stamp:
            painter.setFont(stamp_font)
            painter.setPen(QColor(tok["muted"]))
            painter.drawText(
                QRect(inner.right() - stamp_w, inner.top(), stamp_w, top_h),
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                stamp,
            )

        title_font = QFont(option.font)
        title_font.setPointSizeF(9.3)
        title_font.setWeight(QFont.Weight.DemiBold)
        tfm = QFontMetrics(title_font)
        max_title_w = max(80, inner.width() - stamp_w - 10)
        cursor_x = inner.left()
        title_elided = tfm.elidedText(method, Qt.TextElideMode.ElideRight, max_title_w)
        painter.setFont(title_font)
        painter.setPen(QColor("#fafaf8" if dark else "#2152e7") if selected else QColor(tok["text"]))
        painter.drawText(
            QRect(cursor_x, inner.top(), max_title_w, top_h),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            title_elided,
        )
        cursor_x += tfm.horizontalAdvance(title_elided) + 8

        if n_text and cursor_x + 48 < inner.right() - stamp_w:
            pill_font = QFont("Consolas", 8)
            pill_font.setPointSizeF(7.6)
            pfm = QFontMetrics(pill_font)
            pw = pfm.horizontalAdvance(n_text) + 12
            prect = QRectF(cursor_x, inner.top() + 2, pw, 18)
            painter.setPen(QPen(QColor("#2152e7"), 0.9))
            painter.setBrush(QColor(tok["cloud"]))
            painter.drawRoundedRect(prect, 9.0, 9.0)
            painter.setFont(pill_font)
            painter.setPen(QColor("#fafaf8" if dark else "#2152e7"))
            painter.drawText(prect, int(Qt.AlignmentFlag.AlignCenter), n_text)
            cursor_x += int(pw) + 8

        if file_name and cursor_x + 40 < inner.right() - stamp_w:
            file_font = QFont("Consolas", 8)
            file_font.setPointSizeF(8.0)
            ffm = QFontMetrics(file_font)
            rem = inner.right() - stamp_w - cursor_x - 8
            f_elided = ffm.elidedText(file_name, Qt.TextElideMode.ElideMiddle, max(20, rem))
            painter.setFont(file_font)
            painter.setPen(QColor(tok["muted"]))
            painter.drawText(
                QRect(cursor_x, inner.top(), max(20, rem), top_h),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                f_elided,
            )

        if conclusion:
            sub_font = QFont(option.font)
            sub_font.setPointSizeF(8.4)
            sub_fm = QFontMetrics(sub_font)
            sub_rect = QRect(inner.left(), inner.top() + top_h + 3, inner.width(), max(16, inner.height() - top_h - 3))
            painter.setFont(sub_font)
            painter.setPen(QColor(tok["text_secondary"]))
            painter.drawText(
                sub_rect,
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                sub_fm.elidedText(conclusion, Qt.TextElideMode.ElideRight, sub_rect.width()),
            )
        painter.restore()

    def sizeHint(self, option, index):  # noqa: N802
        meta = index.data(Qt.ItemDataRole.UserRole + 2)
        has_sub = isinstance(meta, dict) and bool(meta.get("conclusion"))
        return QSize(320, 60 if has_sub else 42)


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
            parts.append(
                f"有效 {prof.get('non_null', 0):,} · 缺失 {prof.get('missing', 0):,} · 唯一值 {prof.get('n_unique', 0):,}"
            )
            if prof.get("summary_tag"):
                parts.append(f"体检摘要：{prof['summary_tag']}")
            if prof.get("outlier_count"):
                parts.append(f"潜在离群点：{prof['outlier_count']} 处")
            parts.append("双击列头查看完整分布与统计卡片")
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
            dark = is_dark_theme()
            if abs_row in self._highlight_rows:
                return QBrush(QColor("#2a1719" if dark else "#fdf1f2"))
            if is_missing:
                return QBrush(QColor("#1b1d1b" if dark else "#eeeeeb"))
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
    """支持进度上报与协作式取消的后台任务。"""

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
