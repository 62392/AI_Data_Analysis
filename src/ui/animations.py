# -*- coding: utf-8 -*-
"""Soft UI 柔和动效引擎：统一时长、缓动曲线、减弱动效开关与零残留 Qt 动画原语。"""
from __future__ import annotations

import os

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPropertyAnimation,
    QRect,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QDialog,
    QGraphicsOpacityEffect,
    QProgressBar,
    QWidget,
)

# StyleKit Soft UI 标准动效时长（ms）
DURATION_FAST = 220
DURATION_STANDARD = 300
DURATION_SMOOTH = 360
DURATION_SLOW = 460


def is_reduced_motion() -> bool:
    """检查是否开启了「减弱动效（Reduced Motion）」。"""
    return os.environ.get("WORKBENCH_REDUCED_MOTION", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def effective_duration(ms: int) -> int:
    """减弱动效模式下将动画时长折叠为 0ms（即时到位）。"""
    return 0 if is_reduced_motion() else max(0, int(ms))


def blend_color(c1: QColor, c2: QColor, t: float) -> QColor:
    """在两个 QColor 之间按 t ∈ [0, 1] 线性插值。"""
    u = max(0.0, min(1.0, float(t)))
    return QColor(
        int(round(c1.red() + (c2.red() - c1.red()) * u)),
        int(round(c1.green() + (c2.green() - c1.green()) * u)),
        int(round(c1.blue() + (c2.blue() - c1.blue()) * u)),
        int(round(c1.alpha() + (c2.alpha() - c1.alpha()) * u)),
    )


def fade_in_widget(widget: QWidget, *, duration: int = DURATION_STANDARD) -> QPropertyAnimation | None:
    """为目标控件播放一次平滑淡入，并在结束后自动卸载 QGraphicsOpacityEffect 避免滚动裁剪伪影。"""
    dur = effective_duration(duration)
    if dur <= 0 or widget is None:
        return None
    prev = getattr(widget, "_soft_fade_anim", None)
    if prev is not None:
        prev.stop()
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(0.0)
    widget.setGraphicsEffect(effect)
    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(dur)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _cleanup() -> None:
        if widget.graphicsEffect() is effect:
            widget.setGraphicsEffect(None)
        setattr(widget, "_soft_fade_anim", None)

    anim.finished.connect(_cleanup)
    setattr(widget, "_soft_fade_anim", anim)
    anim.start()
    return anim


def animate_banner_visible(
    banner: QWidget,
    visible: bool,
    *,
    duration: int = DURATION_FAST,
) -> QVariantAnimation | None:
    """平滑展开或收起横幅（展开时立即 setVisible(True) 保证同步状态一致，结束后解除高度上限）。"""
    prev = getattr(banner, "_soft_banner_anim", None)
    if prev is not None:
        prev.stop()
        setattr(banner, "_soft_banner_anim", None)

    dur = effective_duration(duration)
    if dur <= 0:
        banner.setMaximumHeight(16777215)
        banner.setVisible(visible)
        return None

    if visible:
        banner.setMaximumHeight(16777215)
        banner.setVisible(True)
        target_h = max(36, banner.sizeHint().height())
        banner.setMaximumHeight(0)
        anim = QVariantAnimation(banner)
        anim.setDuration(dur)
        anim.setStartValue(0)
        anim.setEndValue(target_h)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(lambda v: banner.setMaximumHeight(max(0, int(v))))

        def _finish_show() -> None:
            banner.setMaximumHeight(16777215)
            setattr(banner, "_soft_banner_anim", None)

        anim.finished.connect(_finish_show)
        setattr(banner, "_soft_banner_anim", anim)
        anim.start()
        return anim

    if not banner.isVisible():
        banner.setMaximumHeight(16777215)
        return None
    start_h = max(1, banner.height())
    anim = QVariantAnimation(banner)
    anim.setDuration(dur)
    anim.setStartValue(start_h)
    anim.setEndValue(0)
    anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
    anim.valueChanged.connect(lambda v: banner.setMaximumHeight(max(0, int(v))))

    def _finish_hide() -> None:
        banner.setVisible(False)
        banner.setMaximumHeight(16777215)
        setattr(banner, "_soft_banner_anim", None)

    anim.finished.connect(_finish_hide)
    setattr(banner, "_soft_banner_anim", anim)
    anim.start()
    return anim


def pulse_status_pill(
    label: QWidget,
    *,
    peak_bg: str | None = None,
    peak_fg: str | None = None,
    rest_bg: str | None = None,
    rest_fg: str | None = None,
    duration: int = 750,
) -> QVariantAnimation | None:
    """为顶栏状态胶囊播放柔和语义色脉冲（自动适配浅色/深色主题）。"""
    from .theme import theme_tokens

    prev = getattr(label, "_soft_pulse_anim", None)
    if prev is not None:
        prev.stop()
        setattr(label, "_soft_pulse_anim", None)
    dur = effective_duration(duration)
    if dur <= 0:
        label.setStyleSheet("")
        return None

    t = theme_tokens()
    c_peak_bg = QColor(peak_bg or t["mint_tint"])
    c_rest_bg = QColor(rest_bg or t["cloud"])
    c_peak_fg = QColor(peak_fg or t["mint_text"])
    c_rest_fg = QColor(rest_fg or t["indigo_text"])
    c_peak_bd = QColor(t["mint_border"])
    c_rest_bd = QColor(t["hairline"])
    anim = QVariantAnimation(label)
    anim.setDuration(dur)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.InOutSine)

    def _apply(val: float) -> None:
        bg = blend_color(c_peak_bg, c_rest_bg, val)
        fg = blend_color(c_peak_fg, c_rest_fg, val)
        bd = blend_color(c_peak_bd, c_rest_bd, val)
        label.setStyleSheet(
            f"background-color: {bg.name()}; color: {fg.name()}; "
            f"border: 1px solid {bd.name()}; border-radius: 16px; padding: 5px 14px 5px 12px; font-size: 8.8pt; font-weight: 500;"
        )

    def _done() -> None:
        label.setStyleSheet("")
        setattr(label, "_soft_pulse_anim", None)

    anim.valueChanged.connect(_apply)
    anim.finished.connect(_done)
    setattr(label, "_soft_pulse_anim", anim)
    _apply(0.0)
    anim.start()
    return anim


class SoftInputFocusAnimator(QObject):
    """为 Soft UI 输入框（QLineEdit / QComboBox / QSpinBox）提供 300ms 雾灰→云白 + 柔光靛蓝外环过渡。"""

    def __init__(
        self,
        widget: QWidget,
        *,
        rest_bg: str = "#f4f7fb",
        focus_bg: str = "#ffffff",
        radius: int = 12,
        padding: str = "4px 12px",
    ):
        super().__init__(widget)
        self._widget = widget
        self._rest_bg = QColor(rest_bg)
        self._focus_bg = QColor(focus_bg)
        self._radius = int(radius)
        self._padding = padding
        self._t = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(DURATION_STANDARD)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._anim.valueChanged.connect(self._apply)
        widget.installEventFilter(self)

    def _apply(self, val: float) -> None:
        from .theme import is_dark_theme, theme_tokens

        t = max(0.0, min(1.0, float(val)))
        self._t = t
        if t <= 0.001:
            self._widget.setStyleSheet("")
            return
        if is_dark_theme():
            tok = theme_tokens("dark")
            rest_c = QColor(tok["cloud"] if self._rest_bg.name().lower() == "#ffffff" else tok["input_bg"])
            focus_c = QColor(tok["cloud"])
            bg = blend_color(rest_c, focus_c, t)
            ring_alpha = int(round(205 * t))
            self._widget.setStyleSheet(
                f"background-color: {bg.name()}; "
                f"border: 1.5px solid rgba(129, 140, 248, {ring_alpha}); "
                f"border-radius: {self._radius}px; "
                f"padding: {self._padding};"
            )
            return
        bg = blend_color(self._rest_bg, self._focus_bg, t)
        ring_alpha = int(round(180 * t))
        self._widget.setStyleSheet(
            f"background-color: {bg.name()}; "
            f"border: 1.5px solid rgba(99, 102, 241, {ring_alpha}); "
            f"border-radius: {self._radius}px; "
            f"padding: {self._padding};"
        )

    def eventFilter(self, obj, event):  # noqa: N802
        widget = getattr(self, "_widget", None)
        if widget is None or obj is not widget:
            return False
        etype = event.type()
        if etype == QEvent.Type.FocusIn:
            self._animate_to(1.0)
        elif etype == QEvent.Type.FocusOut:
            self._animate_to(0.0)
        return super().eventFilter(obj, event)

    def _animate_to(self, target: float) -> None:
        dur = effective_duration(DURATION_STANDARD)
        self._anim.stop()
        if dur <= 0:
            self._apply(target)
            return
        self._anim.setDuration(dur)
        self._anim.setStartValue(self._t)
        self._anim.setEndValue(target)
        self._anim.start()


class SoftDialogEntrance(QObject):
    """为功能弹窗提供轻盈的 240ms 淡入出场动效（自动尊重减弱动效设置，仅在首次显示触发）。"""

    def __init__(self, dialog: QDialog, *, duration: int = DURATION_FAST):
        super().__init__(dialog)
        self._dialog = dialog
        self._duration = int(duration)
        self._played = False
        self._anim: QPropertyAnimation | None = None
        dialog.installEventFilter(self)

    def eventFilter(self, obj, event):  # noqa: N802
        dialog = getattr(self, "_dialog", None)
        if dialog is None or obj is not dialog:
            return False
        if event.type() == QEvent.Type.Show and not getattr(self, "_played", True):
            self._played = True
            dur = effective_duration(self._duration)
            if dur > 0:
                dialog.setWindowOpacity(0.0)
                anim = QPropertyAnimation(dialog, b"windowOpacity", self)
                anim.setDuration(dur)
                anim.setStartValue(0.0)
                anim.setEndValue(1.0)
                anim.setEasingCurve(QEasingCurve.Type.OutCubic)
                self._anim = anim
                anim.start()
        return super().eventFilter(obj, event)


class SmoothProgressBar(QProgressBar):
    """流光平滑进度条：逻辑 value() 立即同步（兼容单元测试），视觉填充 360ms 液态缓动 + 忙碌态柔光流光。"""

    def __init__(
        self,
        *,
        fill_color: str = "#6366f1",
        track_color: str = "#f1f5f9",
        parent=None,
    ):
        super().__init__(parent)
        self._fill_color = QColor(fill_color)
        self._track_color = QColor(track_color)
        self._display_value: float = float(self.value())
        self._shimmer_pos: float = -0.3
        self._val_anim = QVariantAnimation(self)
        self._val_anim.setDuration(DURATION_SMOOTH)
        self._val_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._val_anim.valueChanged.connect(self._on_display_changed)

        self._shimmer_timer = QTimer(self)
        self._shimmer_timer.setInterval(24)
        self._shimmer_timer.timeout.connect(self._tick_shimmer)

    def _on_display_changed(self, value: float) -> None:
        self._display_value = float(value)
        self.update()

    def _tick_shimmer(self) -> None:
        self._shimmer_pos += 0.035
        if self._shimmer_pos > 1.35:
            self._shimmer_pos = -0.35
        self.update()

    def _sync_shimmer_state(self) -> None:
        is_busy = self.isVisible() and (
            (self.minimum() == 0 and self.maximum() == 0)
            or (0 < self.value() < self.maximum())
        )
        if is_busy and not is_reduced_motion():
            if not self._shimmer_timer.isActive():
                self._shimmer_timer.start()
        else:
            if self._shimmer_timer.isActive():
                self._shimmer_timer.stop()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self._sync_shimmer_state()

    def hideEvent(self, event):  # noqa: N802
        super().hideEvent(event)
        self._shimmer_timer.stop()

    def setRange(self, minimum: int, maximum: int) -> None:  # noqa: N802
        super().setRange(minimum, maximum)
        self._sync_shimmer_state()
        self.update()

    def setValue(self, value: int) -> None:  # noqa: N802
        super().setValue(value)
        target = float(self.value())
        dur = effective_duration(DURATION_SMOOTH)
        self._val_anim.stop()
        if dur <= 0:
            self._display_value = target
            self.update()
        else:
            self._val_anim.setDuration(dur)
            self._val_anim.setStartValue(self._display_value)
            self._val_anim.setEndValue(target)
            self._val_anim.start()
        self._sync_shimmer_state()

    def set_colors(self, *, fill_color: str | None = None, track_color: str | None = None) -> None:
        if fill_color:
            self._fill_color = QColor(fill_color)
        if track_color:
            self._track_color = QColor(track_color)
        self.update()

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect())
        if rect.width() <= 0 or rect.height() <= 0:
            return
        vertical = self.orientation() == Qt.Orientation.Vertical
        radius = min(rect.width(), rect.height()) / 2.0

        # 轨道
        track_path = QPainterPath()
        track_path.addRoundedRect(rect, radius, radius)
        painter.fillPath(track_path, self._track_color)
        painter.setClipPath(track_path)

        # 不确定忙碌态：柔光流动画条
        if self.minimum() == 0 and self.maximum() == 0:
            span = rect.height() if vertical else rect.width()
            bar_len = max(24.0, span * 0.36)
            pos = self._shimmer_pos * (span + bar_len) - bar_len
            chunk = QRectF(rect.x(), pos, rect.width(), bar_len) if vertical else QRectF(pos, rect.y(), bar_len, rect.height())
            grad = QLinearGradient(chunk.topLeft(), chunk.bottomLeft() if vertical else chunk.topRight())
            c_edge = QColor(self._fill_color)
            c_edge.setAlpha(45)
            grad.setColorAt(0.0, c_edge)
            grad.setColorAt(0.5, self._fill_color)
            grad.setColorAt(1.0, c_edge)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(grad)
            painter.drawRoundedRect(chunk, radius, radius)
            return

        span_val = max(1.0, float(self.maximum() - self.minimum()))
        ratio = max(0.0, min(1.0, (self._display_value - self.minimum()) / span_val))
        if ratio <= 0.0:
            return

        if vertical:
            fill_h = rect.height() * ratio
            if self.invertedAppearance():
                fill_rect = QRectF(rect.x(), rect.y(), rect.width(), fill_h)
            else:
                fill_rect = QRectF(rect.x(), rect.bottom() - fill_h, rect.width(), fill_h)
        else:
            fill_w = rect.width() * ratio
            fill_rect = QRectF(rect.x(), rect.y(), fill_w, rect.height())

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._fill_color)
        painter.drawRoundedRect(fill_rect, radius, radius)

        # 进行中时的柔白微流光
        if 0.0 < ratio < 1.0 and not is_reduced_motion():
            if not vertical:
                s_w = max(28.0, fill_rect.width() * 0.32)
                sx = fill_rect.left() + self._shimmer_pos * (fill_rect.width() + s_w) - s_w
                shimmer_rect = QRectF(sx, fill_rect.top(), s_w, fill_rect.height())
                sgrad = QLinearGradient(shimmer_rect.topLeft(), shimmer_rect.topRight())
                sgrad.setColorAt(0.0, QColor(255, 255, 255, 0))
                sgrad.setColorAt(0.5, QColor(255, 255, 255, 95))
                sgrad.setColorAt(1.0, QColor(255, 255, 255, 0))
                painter.setBrush(sgrad)
                painter.drawRect(shimmer_rect)
