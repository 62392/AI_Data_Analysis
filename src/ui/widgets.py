# -*- coding: utf-8 -*-
"""通用桌面 UI 基础控件（Soft UI 卡片、柔光主按钮、高精矢量图标徽章、步骤导航按钮、状态胶囊、空状态与表格模型）。"""
from __future__ import annotations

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
    QLinearGradient,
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
from .animations import DURATION_SMOOTH, DURATION_STANDARD, blend_color, effective_duration
from .icons import draw_vector_icon, resolve_icon_name, vector_icon
from .theme import is_dark_theme, theme_tokens

_FACTOR_TAG_RE = re.compile(r"^(?P<head>.+?)[（(](?P<meta>[^）)]+)[）)]$")


def apply_soft_shadow(
    widget: QWidget,
    *,
    blur: float = 28.0,
    offset_y: float = 8.0,
    color: QColor | None = None,
) -> QGraphicsDropShadowEffect:
    """为卡片或主按钮挂接柔和彩色投影（Soft UI Elevation）。"""
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(float(blur))
    effect.setOffset(0.0, float(offset_y))
    effect.setColor(color or QColor(148, 163, 184, 62))
    widget.setGraphicsEffect(effect)
    return effect


class SoftIconChip(QLabel):
    """柔和界面风高精矢量圆形图标块（999px 圆角、柔和底色渐变、抗锯齿几何矢量图标；兼容旧 Unicode 入参）。"""

    _PALETTES = {
        "indigo": (QColor("#eef2ff"), QColor("#e0e7ff"), QColor("#6366f1"), QColor("#c7d2fe")),
        "mint": (QColor("#ecfdf5"), QColor("#d1fae5"), QColor("#10b981"), QColor("#a7f3d0")),
        "amber": (QColor("#fffbeb"), QColor("#fef3c7"), QColor("#f59e0b"), QColor("#fde68a")),
        "blossom": (QColor("#fdf2f8"), QColor("#fce7f3"), QColor("#ec4899"), QColor("#fbcfe8")),
        "slate": (QColor("#f1f5f9"), QColor("#e2e8f0"), QColor("#64748b"), QColor("#cbd5e1")),
    }
    _DARK_PALETTES = {
        "indigo": (QColor("#242c54"), QColor("#2d3768"), QColor("#a5b4fc"), QColor("#3f4b86")),
        "mint": (QColor("#11322a"), QColor("#174439"), QColor("#34d399"), QColor("#1f5a4b")),
        "amber": (QColor("#332610"), QColor("#453315"), QColor("#fbbf24"), QColor("#61481c")),
        "blossom": (QColor("#3b1b30"), QColor("#4c223d"), QColor("#f472b6"), QColor("#6e2e54")),
        "slate": (QColor("#243249"), QColor("#2f405c"), QColor("#94a3b8"), QColor("#3b4c68")),
    }

    def __init__(self, glyph: str, *, variant: str = "indigo", size: int = 36, font_pt: int = 12, parent=None):
        super().__init__("", parent)
        self.setObjectName("iconChip")
        self.setProperty("chipVariant", variant)
        self._variant = variant
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon_name = resolve_icon_name(glyph)
        self._rest_bg, self._hover_bg, self._fg, self._ring = self._PALETTES.get(
            variant, self._PALETTES["indigo"]
        )
        self._radius = size // 2
        self._font_pt = font_pt
        self._hover_t = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(DURATION_STANDARD)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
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
        rest_bg, hover_bg, fg, _ring = self._active_palette()
        bg = blend_color(rest_bg, hover_bg, t)
        self.setStyleSheet(
            f"background-color: {bg.name()}; color: {fg.name()}; "
            f"border: none; border-radius: {self._radius}px; font-size: {self._font_pt}pt; font-weight: 700;"
        )

    def _animate_to(self, target: float) -> None:
        dur = effective_duration(DURATION_STANDARD)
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
        rect = QRectF(self.rect()).adjusted(0.6, 0.6, -0.6, -0.6)
        rest_bg, hover_bg, fg, ring_base = self._active_palette()
        bg = blend_color(rest_bg, hover_bg, self._hover_t)
        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0.0, bg.lighter(108 if is_dark_theme() else 103))
        grad.setColorAt(1.0, bg)
        ring = QColor(ring_base)
        ring.setAlpha(int(round(135 + 80 * self._hover_t)))
        painter.setPen(QPen(ring, 1.0))
        painter.setBrush(grad)
        painter.drawEllipse(rect)

        icon_side = rect.width() * 0.54
        icon_rect = QRectF(
            rect.center().x() - icon_side / 2.0,
            rect.center().y() - icon_side / 2.0,
            icon_side,
            icon_side,
        )
        draw_vector_icon(painter, self._icon_name, icon_rect, fg)


class SoftCard(QFrame):
    """柔和界面风功能卡片（云白填充、22px 大圆角、极细瓷感描边；外层 SoftCardShell 绘制多层柔和环境投影）。"""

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
    """为 SoftCard 渲染多层平滑柔和投影（不依赖容器级 QGraphicsDropShadowEffect，确保嵌套滚动区零裁剪伪影）。"""

    def __init__(
        self,
        card: QFrame,
        *,
        pad_left: int = 8,
        pad_top: int = 6,
        pad_right: int = 8,
        pad_bottom: int = 12,
        radius: int = 22,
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
        self._anim.setDuration(360)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._anim.valueChanged.connect(self._on_anim_value)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(pad_left, pad_top, pad_right, pad_bottom)
        layout.setSpacing(0)
        layout.addWidget(card)

    def set_hovered(self, hovered: bool) -> None:
        dur = effective_duration(DURATION_SMOOTH)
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
        rect = self._card.geometry()
        if not rect.isValid():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        t = self._hover_t
        if is_dark_theme():
            r, g, b = 2, 6, 23
            layers = (
                (1, 2, 22),
                (3, 5, 16),
                (6, 8, 12),
                (9, 11, 8),
                (12, 14, 5),
            )
        else:
            r = int(round(15 + (99 - 15) * t))
            g = int(round(23 + (102 - 23) * t))
            b = int(round(42 + (241 - 42) * t))
            layers = (
                (1, 2, 7),
                (3, 5, 6),
                (6, 8, 5),
                (9, 11, 3),
                (12, 14, 2),
            )
        for spread, y_off, base_alpha in layers:
            alpha = int(round(base_alpha * (1.0 + 0.30 * t)))
            painter.setBrush(QColor(r, g, b, min(255, alpha)))
            srect = rect.adjusted(-spread, y_off - spread // 2, spread, y_off + spread)
            painter.drawRoundedRect(srect, self._radius + spread * 0.45, self._radius + spread * 0.45)


def wrap_soft_card(
    card: QFrame,
    *,
    pad_left: int = 8,
    pad_top: int = 6,
    pad_right: int = 8,
    pad_bottom: int = 12,
) -> SoftCardShell:
    """用 SoftCardShell 包裹卡片以绘制无裁剪伪影的 Soft UI 彩色柔光阴影。"""
    return SoftCardShell(
        card,
        pad_left=pad_left,
        pad_top=pad_top,
        pad_right=pad_right,
        pad_bottom=pad_bottom,
    )


def build_card_header(
    title: str,
    *,
    glyph: str,
    variant: str = "indigo",
    subtitle: str | None = None,
    chip_size: int = 34,
) -> tuple[QHBoxLayout, SoftIconChip, QLabel]:
    """构建柔和卡片标准头部：高精矢量图标徽章 + 700 字重标题（可选副标题）。"""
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
    """柔和界面风主行动按钮（靛蓝渐变填充、14px 圆角、彩色柔光投影 + 300ms 上浮与按压缩放物理动效）。"""

    _C_REST = QColor("#6366f1")
    _C_REST_END = QColor("#4f46e5")
    _C_HOVER = QColor("#4f46e5")
    _C_PRESS = QColor("#4338ca")
    _C_DISABLED = QColor("#cbd5e1")

    def __init__(self, text: str = "", *, icon_name: str | None = None, parent=None):
        super().__init__(text, parent)
        self.setObjectName("primaryButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._icon_name = icon_name
        self._shadow = apply_soft_shadow(self, blur=24.0, offset_y=8.0, color=QColor(99, 102, 241, 66))
        self._hover_t = 0.0
        self._press_t = 0.0
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(DURATION_STANDARD)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._hover_anim.valueChanged.connect(self._on_hover_changed)

        self._press_anim = QVariantAnimation(self)
        self._press_anim.setDuration(120)
        self._press_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._press_anim.valueChanged.connect(self._on_press_changed)

    def _sync_shadow(self) -> None:
        if not self.isEnabled():
            self._shadow.setBlurRadius(8.0)
            self._shadow.setOffset(0.0, 2.0)
            self._shadow.setColor(QColor(148, 163, 184, 24))
            return
        ht, pt = self._hover_t, self._press_t
        blur = (22.0 + 12.0 * ht) * (1.0 - 0.60 * pt) + 8.0 * pt
        y_off = (7.0 + 4.0 * ht) * (1.0 - 0.75 * pt) + 2.0 * pt
        alpha = int(round((64.0 + 30.0 * ht) * (1.0 - 0.30 * pt)))
        self._shadow.setBlurRadius(blur)
        self._shadow.setOffset(0.0, y_off)
        self._shadow.setColor(QColor(99, 102, 241, alpha))

    def _on_hover_changed(self, value: float) -> None:
        self._hover_t = max(0.0, min(1.0, float(value)))
        self._sync_shadow()
        self.update()

    def _on_press_changed(self, value: float) -> None:
        self._press_t = max(0.0, min(1.0, float(value)))
        self._sync_shadow()
        self.update()

    def _animate_hover(self, target: float) -> None:
        dur = effective_duration(DURATION_STANDARD)
        self._hover_anim.stop()
        if dur <= 0:
            self._on_hover_changed(target)
            return
        self._hover_anim.setDuration(dur)
        self._hover_anim.setStartValue(self._hover_t)
        self._hover_anim.setEndValue(target)
        self._hover_anim.start()

    def _animate_press(self, target: float) -> None:
        dur = effective_duration(120)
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
        self._sync_shadow()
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

        lift_y = -2.0 * self._hover_t * (1.0 - self._press_t)
        press_inset_x = full.width() * 0.015 * self._press_t
        press_inset_y = full.height() * 0.03 * self._press_t
        rect = full.adjusted(
            1.0 + press_inset_x,
            2.0 + lift_y + press_inset_y,
            -1.0 - press_inset_x,
            -2.0 + lift_y - press_inset_y,
        )
        radius = min(14.0, rect.height() / 2.0)

        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)

        if not self.isEnabled():
            painter.fillPath(path, QColor("#334155") if is_dark_theme() else self._C_DISABLED)
        else:
            c_top = blend_color(self._C_REST, self._C_HOVER, self._hover_t)
            c_top = blend_color(c_top, self._C_PRESS, self._press_t)
            c_bot = blend_color(self._C_REST_END, self._C_PRESS, max(self._hover_t * 0.5, self._press_t))
            grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            grad.setColorAt(0.0, c_top)
            grad.setColorAt(1.0, c_bot)
            painter.fillPath(path, grad)
            # 顶部 1px 精致柔白高光线
            painter.setPen(QPen(QColor(255, 255, 255, 42), 1.0))
            painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

        if self.isEnabled() and self._press_t > 0.02:
            painter.save()
            painter.setClipPath(path)
            inset_grad = QLinearGradient(
                rect.topLeft(), rect.topLeft() + (rect.bottomLeft() - rect.topLeft()) * 0.35
            )
            inset_grad.setColorAt(0.0, QColor(30, 27, 75, int(round(72 * self._press_t))))
            inset_grad.setColorAt(1.0, QColor(30, 27, 75, 0))
            painter.fillRect(rect, inset_grad)
            painter.restore()

        if self.hasFocus() and self.isEnabled():
            painter.setPen(QPen(QColor(255, 255, 255, 175), 1.6))
            painter.drawRoundedRect(
                rect.adjusted(2.0, 2.0, -2.0, -2.0), max(2.0, radius - 2.0), max(2.0, radius - 2.0)
            )

        font = self.font()
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        text = self.text()
        fm = QFontMetrics(font)
        max_text_w = max(24.0, rect.width() - (42.0 if self._icon_name else 20.0))
        elided_text = fm.elidedText(text, Qt.TextElideMode.ElideRight, int(max_text_w))
        text_w = fm.horizontalAdvance(elided_text)

        if self._icon_name:
            icon_sz = 15.0
            gap = 7.0
            total_w = icon_sz + gap + text_w
            start_x = rect.center().x() - total_w / 2.0
            icon_rect = QRectF(start_x, rect.center().y() - icon_sz / 2.0, icon_sz, icon_sz)
            draw_vector_icon(painter, self._icon_name, icon_rect, QColor("#ffffff"))
            text_rect = QRectF(start_x + icon_sz + gap, rect.top(), text_w + 4.0, rect.height())
            painter.setPen(QColor("#ffffff"))
            painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), elided_text)
        else:
            painter.setPen(QColor("#ffffff"))
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), elided_text)


class SoftStepButton(QPushButton):
    """左侧工作流精致步骤按钮：自绘圆形序号/完成对勾徽章与激活浮起卡片，完全兼容 text()/stepState/compact 语义。"""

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

        # 背景胶囊
        if checked:
            painter.setPen(QPen(QColor("#3b4c68" if dark else "#dbe3ee"), 1.0))
            painter.setBrush(QColor("#1e293b" if dark else "#ffffff"))
            painter.drawRoundedRect(rect, 13.0, 13.0)
        elif self._hovered and enabled:
            painter.setPen(QPen(QColor("#334155" if dark else "#e2e8f0"), 1.0))
            painter.setBrush(QColor(30, 41, 59, 210) if dark else QColor(255, 255, 255, 195))
            painter.drawRoundedRect(rect, 13.0, 13.0)

        # 圆形步骤序号 / 对勾徽章
        badge_sz = 26.0 if compact else 22.0
        if compact:
            bx = rect.center().x() - badge_sz / 2.0
        else:
            bx = rect.left() + 9.0
        by = rect.center().y() - badge_sz / 2.0
        badge_rect = QRectF(bx, by, badge_sz, badge_sz)

        if checked:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#6366f1"))
            painter.drawEllipse(badge_rect)
            badge_fg = QColor("#ffffff")
            draw_check = False
        elif state == "complete":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#10b981"))
            painter.drawEllipse(badge_rect)
            badge_fg = QColor("#ffffff")
            draw_check = True
        else:
            painter.setPen(QPen(QColor("#475569" if dark else "#cbd5e1"), 1.2))
            if dark:
                painter.setBrush(QColor("#243249") if self._hovered else QColor("#162033"))
                badge_fg = QColor("#cbd5e1") if enabled else QColor("#64748b")
            else:
                painter.setBrush(QColor("#ffffff") if self._hovered else QColor("#f8fafc"))
                badge_fg = QColor("#64748b") if enabled else QColor("#94a3b8")
            painter.drawEllipse(badge_rect)
            draw_check = False

        if draw_check:
            icon_rect = badge_rect.adjusted(4.5, 4.5, -4.5, -4.5)
            draw_vector_icon(painter, "check", icon_rect, badge_fg)
        else:
            num_font = QFont(self.font())
            num_font.setPointSizeF(7.8 if not compact else 8.2)
            num_font.setWeight(QFont.Weight.Bold)
            painter.setFont(num_font)
            painter.setPen(badge_fg)
            painter.drawText(badge_rect, int(Qt.AlignmentFlag.AlignCenter), self._step_number)

        if not compact:
            label_font = QFont(self.font())
            label_font.setPointSizeF(9.1)
            label_font.setWeight(QFont.Weight.DemiBold if (checked or state == "complete") else QFont.Weight.Medium)
            painter.setFont(label_font)
            if not enabled:
                text_col = QColor("#64748b" if dark else "#94a3b8")
            elif checked:
                text_col = QColor("#c7d2fe" if dark else "#3730a3")
            elif state == "complete":
                text_col = QColor("#6ee7b7" if dark else "#065f46")
            elif self._hovered:
                text_col = QColor("#f1f5f9" if dark else "#0f172a")
            else:
                text_col = QColor("#94a3b8" if dark else "#64748b")
            painter.setPen(text_col)
            text_rect = QRectF(badge_rect.right() + 9.0, rect.top(), max(10.0, rect.right() - badge_rect.right() - 14.0), rect.height())
            elided = QFontMetrics(label_font).elidedText(
                self._step_label, Qt.TextElideMode.ElideRight, int(text_rect.width())
            )
            painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), elided)


class NoWheelComboBox(QComboBox):
    """忽略未展开时的鼠标滚轮事件，并自绘抗锯齿右侧下拉尖角箭头，杜绝下拉框无箭头问题。"""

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
            col = QColor("#475569" if dark else "#cbd5e1")
        elif self.hasFocus() or self.underMouse():
            col = QColor("#a5b4fc" if dark else "#4f46e5")
        else:
            col = QColor("#94a3b8" if dark else "#64748b")
        r = QRectF(self.rect())
        cx = r.right() - 14.0
        cy = r.center().y() + 0.5
        pen = QPen(col, 1.75)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawLine(QPointF(cx - 3.8, cy - 1.8), QPointF(cx, cy + 2.0))
        painter.drawLine(QPointF(cx, cy + 2.0), QPointF(cx + 3.8, cy - 1.8))


class NoWheelSpinBox(QSpinBox):
    """忽略鼠标滚轮事件，并自绘精致微调上下尖角箭头，确保数字步进器触感明确。"""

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
            col = QColor("#475569" if dark else "#cbd5e1")
        elif self.hasFocus() or self.underMouse():
            col = QColor("#a5b4fc" if dark else "#4f46e5")
        else:
            col = QColor("#94a3b8" if dark else "#64748b")
        r = QRectF(self.rect())
        cx = r.right() - 12.0
        cy = r.center().y()
        pen = QPen(col, 1.55)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        # 上箭头
        painter.drawLine(QPointF(cx - 3.0, cy - 2.2), QPointF(cx, cy - 5.2))
        painter.drawLine(QPointF(cx, cy - 5.2), QPointF(cx + 3.0, cy - 2.2))
        # 下箭头
        painter.drawLine(QPointF(cx - 3.0, cy + 2.2), QPointF(cx, cy + 5.2))
        painter.drawLine(QPointF(cx, cy + 5.2), QPointF(cx + 3.0, cy + 2.2))


class CheckableItemDelegate(QStyledItemDelegate):
    """在多选列表中基于选中态绘制 Soft UI 靛蓝复选框与语义类型微标签（数值/分类/序号），兼顾原生 isSelected() 语义。"""

    BOX_SIZE = 16
    LEFT_PAD = 8
    TEXT_GAP = 9

    @staticmethod
    def _split_display(text: str) -> tuple[str, str, tuple[QColor, QColor] | None]:
        m = _FACTOR_TAG_RE.match(text.strip())
        if not m:
            return text, "", None
        head = m.group("head").strip()
        meta = m.group("meta").strip()
        dark = is_dark_theme()
        if "数值" in meta:
            return head, meta, (QColor("#242c54"), QColor("#a5b4fc")) if dark else (QColor("#eef2ff"), QColor("#4f46e5"))
        if "分类" in meta:
            return head, meta, (QColor("#11322a"), QColor("#6ee7b7")) if dark else (QColor("#ecfdf5"), QColor("#059669"))
        if "序号" in meta or "ID" in meta or "常量" in meta:
            return head, meta, (QColor("#243249"), QColor("#94a3b8")) if dark else (QColor("#f1f5f9"), QColor("#64748b"))
        return text, "", None

    def paint(self, painter: QPainter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        dark = is_dark_theme()
        rect = option.rect.adjusted(2, 2, -2, -2)

        if selected:
            painter.setPen(QPen(QColor("#3f4b86" if dark else "#c7d2fe"), 1.0))
            painter.setBrush(QColor("#242c54" if dark else "#eef2ff"))
            painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 9.0, 9.0)
        elif hovered:
            painter.setPen(QPen(QColor("#334155" if dark else "#e2e8f0"), 1.0))
            painter.setBrush(QColor("#1e293b" if dark else "#ffffff"))
            painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 9.0, 9.0)

        box_x = rect.left() + self.LEFT_PAD
        box_y = rect.center().y() - self.BOX_SIZE // 2
        box_rect = QRect(box_x, box_y, self.BOX_SIZE, self.BOX_SIZE)
        if selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#6366f1"))
            painter.drawRoundedRect(box_rect, 5, 5)
            pen = QPen(QColor("#ffffff"), 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawLine(box_x + 4, box_y + 8, box_x + 7, box_y + 11)
            painter.drawLine(box_x + 7, box_y + 11, box_x + 12, box_y + 5)
        else:
            painter.setPen(QPen(QColor("#475569" if dark else "#cbd5e1"), 1.5))
            painter.setBrush(QColor("#111a2c" if dark else "#ffffff"))
            painter.drawRoundedRect(box_rect, 5, 5)

        raw_text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        head_text, meta_text, pill_colors = self._split_display(raw_text)

        right_limit = rect.right() - 8
        if meta_text and pill_colors is not None and rect.width() >= 190:
            pill_bg, pill_fg = pill_colors
            pill_font = QFont(option.font)
            pill_font.setPointSizeF(7.7)
            pill_font.setWeight(QFont.Weight.DemiBold)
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
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush((QColor("#1e293b") if dark else QColor("#ffffff")) if selected else pill_bg)
            painter.drawRoundedRect(pill_rect, 7.0, 7.0)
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
            painter.setPen(QColor("#e0e7ff" if dark else "#3730a3"))
        else:
            painter.setPen(QColor("#e2e8f0" if dark else "#0f172a"))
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
        opt = QStyleOption()
        opt.initFrom(self)
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_Widget, opt, painter, self)
        metrics = QFontMetrics(self.font())
        rect = self.contentsRect()
        elided = metrics.elidedText(self.text(), self._elide_mode, max(10, rect.width()))
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(rect, int(self.alignment() | Qt.AlignmentFlag.AlignVCenter), elided)


class StatusPillLabel(ElidedLabel):
    """顶栏状态胶囊：左侧自动绘制语义实时圆点与柔光环，右侧自动省略长文本，保持 text() 原语义。"""

    def _dot_color(self) -> QColor:
        t = self.text()
        if any(k in t for k in ("失败", "错误")):
            return QColor("#ec4899")
        if any(k in t for k in ("提示", "取消", "更改")):
            return QColor("#f59e0b")
        if any(k in t for k in ("完成", "已加载", "已生成", "已保存", "已排除", "已根据")):
            return QColor("#10b981")
        if "正在" in t:
            return QColor("#6366f1")
        return QColor("#94a3b8")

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
        halo = QColor(dot_col)
        halo.setAlpha(42)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QPointF(cx, cy), 5.5, 5.5)
        painter.setBrush(dot_col)
        painter.drawEllipse(QPointF(cx, cy), 3.1, 3.1)

        text_rect = rect.adjusted(16, 0, 0, 0)
        metrics = QFontMetrics(self.font())
        elided = metrics.elidedText(self.text(), self._elide_mode, max(10, text_rect.width()))
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), elided)


class EmptyStateCard(QFrame):
    """精细空状态引导卡片：用于未导入数据时的拖放区与未运行分析时的结果引导区。"""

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
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("emptyStateCard")
        if subtle:
            self.setProperty("emptyTone", "subtle")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 14, 24, 14)
        outer.setSpacing(6)
        outer.addStretch(1)

        chip = SoftIconChip(icon_name, variant=variant, size=40, font_pt=13)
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
            btn.setIcon(vector_icon("folder", "#4338ca", size=14))
            btn.setIconSize(QSize(14, 14))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if action_callback is not None:
                btn.clicked.connect(action_callback)
            outer.addSpacing(2)
            outer.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
            self.action_button = btn

        outer.addStretch(1)


class DropOverlay(QWidget):
    """拖入 Excel / CSV 悬停工作台时的柔光半透明引导蒙层，提供明确的放手导入反馈。"""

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
        painter.fillRect(full, QColor(15, 23, 42, 210) if dark else QColor(241, 245, 249, 198))

        inset = full.adjusted(22, 22, -22, -22)
        pen = QPen(QColor("#818cf8" if dark else "#6366f1"), 2.2, Qt.PenStyle.DashLine)
        pen.setDashPattern([7.0, 5.0])
        painter.setPen(pen)
        painter.setBrush(QColor(36, 44, 84, 185) if dark else QColor(238, 242, 255, 215))
        painter.drawRoundedRect(inset, 24.0, 24.0)

        # 中央提示卡片
        card_w = min(380.0, inset.width() - 40.0)
        card_h = 152.0
        card = QRectF(
            inset.center().x() - card_w / 2.0,
            inset.center().y() - card_h / 2.0,
            card_w,
            card_h,
        )
        painter.setPen(QPen(QColor("#3f4b86" if dark else "#c7d2fe"), 1.2))
        painter.setBrush(QColor("#1e293b" if dark else "#ffffff"))
        painter.drawRoundedRect(card, 20.0, 20.0)

        icon_bg = QRectF(card.center().x() - 24.0, card.top() + 20.0, 48.0, 48.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#242c54" if dark else "#eef2ff"))
        painter.drawEllipse(icon_bg)
        draw_vector_icon(
            painter, "upload", icon_bg.adjusted(11.0, 11.0, -11.0, -11.0), QColor("#a5b4fc" if dark else "#4f46e5")
        )

        title_font = QFont(self.font())
        title_font.setPointSizeF(11.0)
        title_font.setWeight(QFont.Weight.Bold)
        painter.setFont(title_font)
        painter.setPen(QColor("#f1f5f9" if dark else "#0f172a"))
        painter.drawText(
            QRectF(card.left() + 16.0, icon_bg.bottom() + 10.0, card.width() - 32.0, 24.0),
            int(Qt.AlignmentFlag.AlignCenter),
            "松开鼠标，立即导入数据文件",
        )

        sub_font = QFont(self.font())
        sub_font.setPointSizeF(8.8)
        painter.setFont(sub_font)
        painter.setPen(QColor("#a5b4fc" if dark else "#4f46e5") if self._file_name else QColor("#94a3b8" if dark else "#64748b"))
        sub_text = self._file_name or "支持 .xlsx · .xlsm · .csv"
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
        """将当前选中单元格区域整理为 TSV 文本并写入剪贴板，支持粘贴到 Excel / WPS。"""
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
    """历史报告弹窗精致双行卡片委托：突出分析方法、样本量微标签、右对齐时间戳与结论摘要。"""

    def paint(self, painter: QPainter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        dark = is_dark_theme()
        rect = option.rect.adjusted(2, 3, -2, -3)

        if selected:
            painter.setPen(QPen(QColor("#6366f1" if dark else "#a5b4fc"), 1.2))
            painter.setBrush(QColor("#242c54" if dark else "#eef2ff"))
        elif hovered:
            painter.setPen(QPen(QColor("#3b4c68" if dark else "#dbe3ee"), 1.0))
            painter.setBrush(QColor("#243249" if dark else "#ffffff"))
        else:
            painter.setPen(QPen(QColor("#263449" if dark else "#eef2f6"), 1.0))
            painter.setBrush(QColor("#1e293b" if dark else "#ffffff"))
        painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 11.0, 11.0)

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

        # 右上时间戳
        stamp_font = QFont(option.font)
        stamp_font.setPointSizeF(8.2)
        sfm = QFontMetrics(stamp_font)
        stamp_w = sfm.horizontalAdvance(stamp) + 4 if stamp else 0
        if stamp:
            painter.setFont(stamp_font)
            painter.setPen(QColor("#94a3b8"))
            painter.drawText(
                QRect(inner.right() - stamp_w, inner.top(), stamp_w, top_h),
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                stamp,
            )

        # 左上方法名 + 样本量微胶囊 + 文件名
        title_font = QFont(option.font)
        title_font.setPointSizeF(9.5)
        title_font.setWeight(QFont.Weight.DemiBold)
        tfm = QFontMetrics(title_font)
        max_title_w = max(80, inner.width() - stamp_w - 10)
        cursor_x = inner.left()
        title_elided = tfm.elidedText(method, Qt.TextElideMode.ElideRight, max_title_w)
        painter.setFont(title_font)
        if selected:
            painter.setPen(QColor("#e0e7ff" if dark else "#3730a3"))
        else:
            painter.setPen(QColor("#f1f5f9" if dark else "#0f172a"))
        painter.drawText(
            QRect(cursor_x, inner.top(), max_title_w, top_h),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            title_elided,
        )
        cursor_x += tfm.horizontalAdvance(title_elided) + 8

        if n_text and cursor_x + 48 < inner.right() - stamp_w:
            pill_font = QFont(option.font)
            pill_font.setPointSizeF(7.8)
            pill_font.setWeight(QFont.Weight.DemiBold)
            pfm = QFontMetrics(pill_font)
            pw = pfm.horizontalAdvance(n_text) + 12
            prect = QRectF(cursor_x, inner.top() + 2, pw, 18)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush((QColor("#1e293b") if dark else QColor("#ffffff")) if selected else QColor("#242c54" if dark else "#eef2ff"))
            painter.drawRoundedRect(prect, 7.0, 7.0)
            painter.setFont(pill_font)
            painter.setPen(QColor("#a5b4fc" if dark else "#4f46e5"))
            painter.drawText(prect, int(Qt.AlignmentFlag.AlignCenter), n_text)
            cursor_x += int(pw) + 8

        if file_name and cursor_x + 40 < inner.right() - stamp_w:
            file_font = QFont(option.font)
            file_font.setPointSizeF(8.3)
            ffm = QFontMetrics(file_font)
            rem = inner.right() - stamp_w - cursor_x - 8
            f_elided = ffm.elidedText(file_name, Qt.TextElideMode.ElideMiddle, max(20, rem))
            painter.setFont(file_font)
            painter.setPen(QColor("#94a3b8" if dark else "#64748b"))
            painter.drawText(
                QRect(cursor_x, inner.top(), max(20, rem), top_h),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                f_elided,
            )

        # 第二行结论摘要
        if conclusion:
            sub_font = QFont(option.font)
            sub_font.setPointSizeF(8.5)
            sub_fm = QFontMetrics(sub_font)
            sub_rect = QRect(inner.left(), inner.top() + top_h + 3, inner.width(), max(16, inner.height() - top_h - 3))
            painter.setFont(sub_font)
            painter.setPen(QColor("#cbd5e1" if dark else "#475569"))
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
                return QBrush(QColor("#332610" if dark else "#fffbeb"))
            if is_missing:
                return QBrush(QColor("#162033" if dark else "#f1f5f9"))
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
