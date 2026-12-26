# -*- coding: utf-8 -*-
"""高精矢量图标引擎与 SoftUIStyle 原生控件绘制层：彻底消除跨平台 Unicode 缺字方块，提供 HiDPI 抗锯齿矢量图标与原语。"""
from __future__ import annotations

from functools import lru_cache
import math
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QProxyStyle, QStyle, QStyleOption

# 旧版 Unicode 字符到矢量图标名的兼容映射（保持 SoftIconChip 既有调用与单元测试完全兼容）
GLYPH_TO_ICON: dict[str, str] = {
    "✦": "sparkles",
    "◎": "workflow",
    "▤": "database",
    "◈": "sliders",
    "⊞": "table",
    "⚙": "settings",
    "⏷": "filter",
    "❖": "flask",
    "↗": "export",
    "◷": "clock",
    "◐": "chart",
    "◀": "chevron_left",
    "▶": "chevron_right",
}


def _make_pen(color: QColor, width: float = 1.85) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _draw_sparkles(p: QPainter, c: QColor) -> None:
    # 主四角星（实心柔边）+ 右上微小星点
    path = QPainterPath()
    path.moveTo(11.0, 2.5)
    path.quadTo(11.0, 10.2, 18.8, 11.0)
    path.quadTo(11.0, 11.8, 11.0, 19.5)
    path.quadTo(11.0, 11.8, 3.2, 11.0)
    path.quadTo(11.0, 10.2, 11.0, 2.5)
    path.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(c)
    p.drawPath(path)

    small = QPainterPath()
    small.moveTo(18.5, 3.2)
    small.quadTo(18.5, 5.6, 20.9, 5.9)
    small.quadTo(18.5, 6.2, 18.5, 8.6)
    small.quadTo(18.5, 6.2, 16.1, 5.9)
    small.quadTo(18.5, 5.6, 18.5, 3.2)
    small.closeSubpath()
    p.drawPath(small)


def _draw_workflow(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(12.0, 12.0), 8.5, 8.5)
    # 罗盘指针
    diamond = QPainterPath()
    diamond.moveTo(15.6, 8.4)
    diamond.lineTo(13.2, 13.2)
    diamond.lineTo(8.4, 15.6)
    diamond.lineTo(10.8, 10.8)
    diamond.closeSubpath()
    p.setPen(_make_pen(c, 1.5))
    fill = QColor(c)
    fill.setAlpha(60)
    p.setBrush(fill)
    p.drawPath(diamond)


def _draw_database(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(4.5, 3.5, 15.0, 5.0))
    path = QPainterPath()
    path.moveTo(4.5, 6.0)
    path.lineTo(4.5, 18.0)
    path.arcTo(QRectF(4.5, 15.5, 15.0, 5.0), 180.0, 180.0)
    path.lineTo(19.5, 6.0)
    p.drawPath(path)
    mid = QPainterPath()
    mid.moveTo(4.5, 12.0)
    mid.arcTo(QRectF(4.5, 9.5, 15.0, 5.0), 180.0, 180.0)
    p.drawPath(mid)


def _draw_sliders(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(QPointF(4.0, 7.0), QPointF(8.5, 7.0))
    p.drawLine(QPointF(13.5, 7.0), QPointF(20.0, 7.0))
    p.drawEllipse(QPointF(11.0, 7.0), 2.3, 2.3)

    p.drawLine(QPointF(4.0, 12.0), QPointF(14.0, 12.0))
    p.drawLine(QPointF(19.0, 12.0), QPointF(20.0, 12.0))
    p.drawEllipse(QPointF(16.5, 12.0), 2.3, 2.3)

    p.drawLine(QPointF(4.0, 17.0), QPointF(6.5, 17.0))
    p.drawLine(QPointF(11.5, 17.0), QPointF(20.0, 17.0))
    p.drawEllipse(QPointF(9.0, 17.0), 2.3, 2.3)


def _draw_table(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(3.5, 4.0, 17.0, 16.0), 3.0, 3.0)
    p.drawLine(QPointF(3.5, 9.5), QPointF(20.5, 9.5))
    p.drawLine(QPointF(3.5, 14.8), QPointF(20.5, 14.8))
    p.drawLine(QPointF(9.5, 9.5), QPointF(9.5, 20.0))


def _draw_settings(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(12.0, 12.0), 3.2, 3.2)
    p.drawEllipse(QPointF(12.0, 12.0), 6.6, 6.6)
    import math

    for deg in range(0, 360, 45):
        rad = math.radians(deg)
        x1 = 12.0 + math.cos(rad) * 6.8
        y1 = 12.0 + math.sin(rad) * 6.8
        x2 = 12.0 + math.cos(rad) * 9.3
        y2 = 12.0 + math.sin(rad) * 9.3
        p.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def _draw_folder(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(3.5, 7.2)
    path.quadTo(3.5, 5.2, 5.5, 5.2)
    path.lineTo(9.4, 5.2)
    path.lineTo(11.3, 7.6)
    path.lineTo(18.5, 7.6)
    path.quadTo(20.5, 7.6, 20.5, 9.6)
    path.lineTo(20.5, 17.2)
    path.quadTo(20.5, 19.2, 18.5, 19.2)
    path.lineTo(5.5, 19.2)
    path.quadTo(3.5, 19.2, 3.5, 17.2)
    path.closeSubpath()
    p.drawPath(path)


def _draw_clock(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(12.0, 12.0), 8.5, 8.5)
    p.drawLine(QPointF(12.0, 7.2), QPointF(12.0, 12.0))
    p.drawLine(QPointF(12.0, 12.0), QPointF(15.6, 14.0))


def _draw_flask(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(QPointF(8.8, 3.8), QPointF(15.2, 3.8))
    path = QPainterPath()
    path.moveTo(10.0, 3.8)
    path.lineTo(10.0, 9.2)
    path.lineTo(4.8, 17.8)
    path.quadTo(4.0, 19.4, 5.8, 19.6)
    path.lineTo(18.2, 19.6)
    path.quadTo(20.0, 19.4, 19.2, 17.8)
    path.lineTo(14.0, 9.2)
    path.lineTo(14.0, 3.8)
    p.drawPath(path)
    p.drawLine(QPointF(7.4, 15.0), QPointF(16.6, 15.0))


def _draw_filter(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(3.8, 5.0)
    path.lineTo(20.2, 5.0)
    path.lineTo(14.0, 12.4)
    path.lineTo(14.0, 18.8)
    path.lineTo(10.0, 16.8)
    path.lineTo(10.0, 12.4)
    path.closeSubpath()
    p.drawPath(path)


def _draw_export(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(QPointF(12.0, 4.2), QPointF(12.0, 14.8))
    p.drawLine(QPointF(8.2, 8.0), QPointF(12.0, 4.2))
    p.drawLine(QPointF(15.8, 8.0), QPointF(12.0, 4.2))
    path = QPainterPath()
    path.moveTo(4.5, 14.5)
    path.lineTo(4.5, 17.8)
    path.quadTo(4.5, 19.5, 6.2, 19.5)
    path.lineTo(17.8, 19.5)
    path.quadTo(19.5, 19.5, 19.5, 17.8)
    path.lineTo(19.5, 14.5)
    p.drawPath(path)


def _draw_chart(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.9))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(QPointF(4.0, 19.5), QPointF(20.0, 19.5))
    p.drawLine(QPointF(4.0, 4.5), QPointF(4.0, 19.5))
    p.drawLine(QPointF(8.0, 16.5), QPointF(8.0, 12.2))
    p.drawLine(QPointF(12.5, 16.5), QPointF(12.5, 7.8))
    p.drawLine(QPointF(17.0, 16.5), QPointF(17.0, 10.2))


def _draw_expand(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    # 右上箭头
    p.drawLine(QPointF(14.5, 4.5), QPointF(19.5, 4.5))
    p.drawLine(QPointF(19.5, 4.5), QPointF(19.5, 9.5))
    p.drawLine(QPointF(19.5, 4.5), QPointF(13.8, 10.2))
    # 左下箭头
    p.drawLine(QPointF(9.5, 19.5), QPointF(4.5, 19.5))
    p.drawLine(QPointF(4.5, 19.5), QPointF(4.5, 14.5))
    p.drawLine(QPointF(4.5, 19.5), QPointF(10.2, 13.8))


def _draw_compress(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(QPointF(14.2, 9.8), QPointF(19.5, 4.5))
    p.drawLine(QPointF(14.2, 5.2), QPointF(14.2, 9.8))
    p.drawLine(QPointF(14.2, 9.8), QPointF(18.8, 9.8))

    p.drawLine(QPointF(9.8, 14.2), QPointF(4.5, 19.5))
    p.drawLine(QPointF(9.8, 18.8), QPointF(9.8, 14.2))
    p.drawLine(QPointF(9.8, 14.2), QPointF(5.2, 14.2))


def _draw_maximize(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    # 四角取景框
    p.drawLine(QPointF(4.2, 8.8), QPointF(4.2, 4.8))
    p.drawLine(QPointF(4.2, 4.8), QPointF(8.2, 4.8))
    p.drawLine(QPointF(15.8, 4.8), QPointF(19.8, 4.8))
    p.drawLine(QPointF(19.8, 4.8), QPointF(19.8, 8.8))
    p.drawLine(QPointF(19.8, 15.2), QPointF(19.8, 19.2))
    p.drawLine(QPointF(19.8, 19.2), QPointF(15.8, 19.2))
    p.drawLine(QPointF(8.2, 19.2), QPointF(4.2, 19.2))
    p.drawLine(QPointF(4.2, 19.2), QPointF(4.2, 15.2))


def _draw_close(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 2.0))
    p.drawLine(QPointF(6.2, 6.2), QPointF(17.8, 17.8))
    p.drawLine(QPointF(17.8, 6.2), QPointF(6.2, 17.8))


def _draw_chevron_left(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 2.1))
    p.drawLine(QPointF(14.8, 6.0), QPointF(8.8, 12.0))
    p.drawLine(QPointF(8.8, 12.0), QPointF(14.8, 18.0))


def _draw_chevron_right(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 2.1))
    p.drawLine(QPointF(9.2, 6.0), QPointF(15.2, 12.0))
    p.drawLine(QPointF(15.2, 12.0), QPointF(9.2, 18.0))


def _draw_chevron_down(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 2.1))
    p.drawLine(QPointF(6.2, 9.2), QPointF(12.0, 15.0))
    p.drawLine(QPointF(12.0, 15.0), QPointF(17.8, 9.2))


def _draw_upload(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(QPointF(12.0, 15.2), QPointF(12.0, 5.2))
    p.drawLine(QPointF(8.0, 9.2), QPointF(12.0, 5.2))
    p.drawLine(QPointF(16.0, 9.2), QPointF(12.0, 5.2))
    path = QPainterPath()
    path.moveTo(4.2, 14.5)
    path.lineTo(4.2, 17.5)
    path.quadTo(4.2, 19.5, 6.2, 19.5)
    path.lineTo(17.8, 19.5)
    path.quadTo(19.8, 19.5, 19.8, 17.5)
    path.lineTo(19.8, 14.5)
    p.drawPath(path)


def _draw_wand(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.9))
    p.drawLine(QPointF(5.0, 19.0), QPointF(15.5, 8.5))
    p.drawLine(QPointF(17.2, 4.0), QPointF(17.2, 7.2))
    p.drawLine(QPointF(15.6, 5.6), QPointF(18.8, 5.6))
    p.drawLine(QPointF(19.0, 10.0), QPointF(19.0, 12.4))
    p.drawLine(QPointF(17.8, 11.2), QPointF(20.2, 11.2))


def _draw_play(p: QPainter, c: QColor) -> None:
    path = QPainterPath()
    path.moveTo(7.5, 5.2)
    path.lineTo(18.6, 12.0)
    path.lineTo(7.5, 18.8)
    path.closeSubpath()
    p.setPen(_make_pen(c, 1.6))
    p.setBrush(c)
    p.drawPath(path)


def _draw_check(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 2.2))
    p.drawLine(QPointF(5.2, 12.4), QPointF(9.8, 17.0))
    p.drawLine(QPointF(9.8, 17.0), QPointF(18.8, 7.2))


def _draw_zoom_in(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(10.8, 10.8), 6.2, 6.2)
    p.drawLine(QPointF(15.4, 15.4), QPointF(19.8, 19.8))
    p.drawLine(QPointF(10.8, 8.2), QPointF(10.8, 13.4))
    p.drawLine(QPointF(8.2, 10.8), QPointF(13.4, 10.8))


def _draw_zoom_out(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(10.8, 10.8), 6.2, 6.2)
    p.drawLine(QPointF(15.4, 15.4), QPointF(19.8, 19.8))
    p.drawLine(QPointF(8.2, 10.8), QPointF(13.4, 10.8))


def _draw_copy(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(8.5, 8.5, 11.0, 11.5), 2.2, 2.2)
    path = QPainterPath()
    path.moveTo(6.5, 15.5)
    path.lineTo(5.8, 15.5)
    path.quadTo(4.2, 15.5, 4.2, 13.8)
    path.lineTo(4.2, 6.0)
    path.quadTo(4.2, 4.2, 6.0, 4.2)
    path.lineTo(13.8, 4.2)
    path.quadTo(15.5, 4.2, 15.5, 5.8)
    path.lineTo(15.5, 6.5)
    p.drawPath(path)


def _draw_save(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(QPointF(12.0, 4.5), QPointF(12.0, 14.8))
    p.drawLine(QPointF(8.2, 11.2), QPointF(12.0, 15.0))
    p.drawLine(QPointF(15.8, 11.2), QPointF(12.0, 15.0))
    path = QPainterPath()
    path.moveTo(4.5, 15.2)
    path.lineTo(4.5, 18.0)
    path.quadTo(4.5, 19.5, 6.0, 19.5)
    path.lineTo(18.0, 19.5)
    path.quadTo(19.5, 19.5, 19.5, 18.0)
    path.lineTo(19.5, 15.2)
    p.drawPath(path)


def _draw_alert(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(12.0, 4.0)
    path.lineTo(20.2, 18.6)
    path.quadTo(20.8, 19.8, 19.4, 19.8)
    path.lineTo(4.6, 19.8)
    path.quadTo(3.2, 19.8, 3.8, 18.6)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(12.0, 9.6), QPointF(12.0, 13.8))
    p.drawPoint(QPointF(12.0, 16.6))


def _draw_sun(p: QPainter, c: QColor) -> None:
    import math

    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(12.0, 12.0), 4.2, 4.2)
    for deg in range(0, 360, 45):
        rad = math.radians(deg)
        p.drawLine(
            QPointF(12.0 + math.cos(rad) * 6.8, 12.0 + math.sin(rad) * 6.8),
            QPointF(12.0 + math.cos(rad) * 9.2, 12.0 + math.sin(rad) * 9.2),
        )


def _draw_moon(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(15.2, 4.2)
    path.cubicTo(9.5, 4.4, 5.2, 8.8, 5.4, 14.2)
    path.cubicTo(5.6, 18.8, 9.8, 20.6, 14.5, 19.6)
    path.cubicTo(17.1, 19.0, 19.0, 17.2, 19.8, 15.2)
    path.cubicTo(16.4, 16.0, 12.6, 14.0, 12.0, 10.6)
    path.cubicTo(11.6, 8.0, 13.0, 5.6, 15.2, 4.2)
    path.closeSubpath()
    p.drawPath(path)


def _draw_inspect(p: QPainter, c: QColor) -> None:
    p.setPen(_make_pen(c, 1.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(3.8, 4.2, 16.4, 15.6), 3.0, 3.0)
    p.drawLine(QPointF(7.6, 16.0), QPointF(7.6, 12.2))
    p.drawLine(QPointF(12.0, 16.0), QPointF(12.0, 8.2))
    p.drawLine(QPointF(16.4, 16.0), QPointF(16.4, 10.6))


_ICON_DRAWERS: dict[str, Callable[[QPainter, QColor], None]] = {
    "sparkles": _draw_sparkles,
    "workflow": _draw_workflow,
    "database": _draw_database,
    "sliders": _draw_sliders,
    "table": _draw_table,
    "settings": _draw_settings,
    "folder": _draw_folder,
    "clock": _draw_clock,
    "flask": _draw_flask,
    "filter": _draw_filter,
    "export": _draw_export,
    "chart": _draw_chart,
    "expand": _draw_expand,
    "compress": _draw_compress,
    "maximize": _draw_maximize,
    "close": _draw_close,
    "chevron_left": _draw_chevron_left,
    "chevron_right": _draw_chevron_right,
    "chevron_down": _draw_chevron_down,
    "upload": _draw_upload,
    "wand": _draw_wand,
    "play": _draw_play,
    "check": _draw_check,
    "zoom_in": _draw_zoom_in,
    "zoom_out": _draw_zoom_out,
    "copy": _draw_copy,
    "save": _draw_save,
    "alert": _draw_alert,
    "sun": _draw_sun,
    "moon": _draw_moon,
    "inspect": _draw_inspect,
}


def resolve_icon_name(name_or_glyph: str) -> str:
    """将图标名或旧版 Unicode 符号统一解析为内置矢量图标名。"""
    key = (name_or_glyph or "").strip()
    if key in _ICON_DRAWERS:
        return key
    return GLYPH_TO_ICON.get(key, "sparkles")


def draw_vector_icon(painter: QPainter, name: str, rect: QRectF, color: QColor) -> None:
    """在指定矩形区域内按 24×24 逻辑坐标系绘制抗锯齿矢量图标。"""
    drawer = _ICON_DRAWERS.get(resolve_icon_name(name))
    if drawer is None:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    side = min(rect.width(), rect.height())
    ox = rect.x() + (rect.width() - side) / 2.0
    oy = rect.y() + (rect.height() - side) / 2.0
    painter.translate(ox, oy)
    scale = side / 24.0
    painter.scale(scale, scale)
    drawer(painter, color)
    painter.restore()


@lru_cache(maxsize=256)
def vector_pixmap(name: str, color: str = "#475569", size: int = 16, dpr: int = 2) -> QPixmap:
    """生成并缓存 2x HiDPI 抗锯齿矢量 QPixmap。"""
    resolved = resolve_icon_name(name)
    px = max(8, int(size))
    ratio = max(1, int(dpr))
    pm = QPixmap(px * ratio, px * ratio)
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(float(ratio))
    painter = QPainter(pm)
    draw_vector_icon(painter, resolved, QRectF(0.0, 0.0, float(px), float(px)), QColor(color))
    painter.end()
    return pm


def vector_icon(
    name: str,
    color: str = "#475569",
    *,
    disabled_color: str = "#94a3b8",
    active_color: str | None = None,
    size: int = 16,
) -> QIcon:
    """生成带 Normal / Disabled / Active 多态着色的矢量 QIcon。"""
    icon = QIcon()
    icon.addPixmap(vector_pixmap(name, color, size), QIcon.Mode.Normal, QIcon.State.Off)
    icon.addPixmap(vector_pixmap(name, disabled_color, size), QIcon.Mode.Disabled, QIcon.State.Off)
    if active_color:
        icon.addPixmap(vector_pixmap(name, active_color, size), QIcon.Mode.Active, QIcon.State.Off)
        icon.addPixmap(vector_pixmap(name, active_color, size), QIcon.Mode.Selected, QIcon.State.Off)
    return icon


@lru_cache(maxsize=16)
def _quantized_app_pixmap(size: int) -> QPixmap:
    """绘制与主界面 Studio Nav 徽标一致的「量化线场」电光蓝 (#2152e7) 离散竖线应用图标。"""
    px = max(16, int(size))
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    inset = 0.5 if px <= 24 else 1.0
    bg_rect = QRectF(inset, inset, px - inset * 2.0, px - inset * 2.0)
    radius = max(3.5, px * 0.27)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#2152e7"))
    painter.drawRoundedRect(bg_rect, radius, radius)

    # 离散四档量化竖线（严格对齐像素，保证 16px 标题栏与 64px 任务栏同样锐利）
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    painter.setBrush(QColor("#fafaf8"))

    if px <= 24:
        # 小尺寸标题栏（16/20/24px）：5 根严格中心对称量化竖线，确保任意像素倍率均留有清晰间隙
        tiers = (1, 2, 3, 2, 1)
        pad_x = max(2.0, round(px * 0.17))
        pad_y = max(3.0, round(px * 0.24))
        inner_w = px - pad_x * 2.0
        bar_h = max(4.0, px - pad_y * 2.0)
        col_step = inner_w / len(tiers)
        min_gap = 1.0 if px < 22 else 2.0
        max_w = max(1.0, math.floor(col_step - min_gap))
        scale = px / 20.0
        for idx, tier in enumerate(tiers):
            w = max(1.0, min(max_w, float(round(tier * 0.85 * scale))))
            cx = pad_x + (idx + 0.5) * col_step
            x = round(cx - w / 2.0)
            painter.fillRect(QRectF(x, pad_y, w, bar_h), QColor("#fafaf8"))
    else:
        # 标准及高清尺寸（32/48/64/128px）：7 列 × 2 行完整品牌量化线场，保证对称与清晰间隙
        pattern_rows = (
            (1, 2, 3, 4, 3, 2, 1),
            (2, 3, 4, 2, 4, 3, 2),
        )
        pad_x = round(px * 0.14)
        pad_y = round(px * 0.18)
        inner_w = px - pad_x * 2.0
        inner_h = px - pad_y * 2.0
        row_gap = max(2.0, round(px * 0.09))
        row_h = max(3.0, math.floor((inner_h - row_gap) / 2.0))
        col_step = inner_w / 7.0
        min_gap = max(1.0, round(px / 24.0))
        max_w = max(1.0, math.floor(col_step - min_gap))
        for r_idx, row_tiers in enumerate(pattern_rows):
            y = pad_y + r_idx * (row_h + row_gap)
            for c_idx, tier in enumerate(row_tiers):
                w = max(1.0, min(max_w, float(round((tier / 4.0) * max_w))))
                cx = pad_x + (c_idx + 0.5) * col_step
                x = round(cx - w / 2.0)
                painter.fillRect(QRectF(x, y, w, row_h), QColor("#fafaf8"))

    painter.end()
    return pm


def quantized_app_icon() -> QIcon:
    """返回多分辨率「量化线场」窗口/任务栏 QIcon，用于主窗口与全部弹窗标题栏。"""
    icon = QIcon()
    for sz in (16, 20, 24, 32, 48, 64, 128):
        icon.addPixmap(_quantized_app_pixmap(sz))
    return icon


class SoftUIStyle(QProxyStyle):
    """精细化 Qt 原生原语绘制：复选框矢量对勾、下拉框/微调框/菜单按钮细尖角箭头，以及消除虚线焦点框。"""

    def __init__(self, base_style: str = "Fusion"):
        super().__init__(base_style)

    def pixelMetric(self, metric, option=None, widget=None):  # noqa: N802
        if metric in (
            QStyle.PixelMetric.PM_IndicatorWidth,
            QStyle.PixelMetric.PM_IndicatorHeight,
        ):
            return 17
        return super().pixelMetric(metric, option, widget)

    def drawPrimitive(self, element, option: QStyleOption, painter: QPainter, widget=None):  # noqa: N802
        if element == QStyle.PrimitiveElement.PE_FrameFocusRect:
            return

        if element == QStyle.PrimitiveElement.PE_IndicatorCheckBox:
            from .theme import is_dark_theme

            dark = is_dark_theme()
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            rect = QRectF(option.rect).adjusted(0.75, 0.75, -0.75, -0.75)
            enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
            checked = bool(option.state & QStyle.StateFlag.State_On)
            hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
            if checked:
                fill = QColor("#2152e7") if enabled else QColor("#2d302c" if dark else "#d9dbd5")
                painter.setPen(QPen(QColor("#267dff"), 1.2) if (enabled and hovered) else Qt.PenStyle.NoPen)
                painter.setBrush(fill)
                painter.drawRoundedRect(rect, 4.0, 4.0)
                pen = QPen(QColor("#fafaf8"), 1.9)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
                painter.drawLine(QPointF(x + w * 0.24, y + h * 0.52), QPointF(x + w * 0.44, y + h * 0.72))
                painter.drawLine(QPointF(x + w * 0.44, y + h * 0.72), QPointF(x + w * 0.77, y + h * 0.30))
            else:
                if dark:
                    border_col = QColor("#267dff") if (enabled and hovered) else QColor("#3a3e39")
                    bg_col = QColor("#111212")
                    if not enabled:
                        border_col = QColor("#232622")
                else:
                    border_col = QColor("#267dff") if (enabled and hovered) else QColor("#c8cbc3")
                    bg_col = QColor("#fafaf8")
                    if not enabled:
                        border_col = QColor("#e5e6e1")
                painter.setPen(QPen(border_col, 1.35))
                painter.setBrush(bg_col)
                painter.drawRoundedRect(rect, 4.0, 4.0)
            painter.restore()
            return

        if element in (
            QStyle.PrimitiveElement.PE_IndicatorArrowDown,
            QStyle.PrimitiveElement.PE_IndicatorArrowUp,
            QStyle.PrimitiveElement.PE_IndicatorButtonDropDown,
        ):
            from .theme import is_dark_theme

            dark = is_dark_theme()
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
            hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
            if enabled and hovered:
                col = QColor("#267dff")
            elif enabled:
                col = QColor("#92968e" if dark else "#686b64")
            else:
                col = QColor("#4a4e48" if dark else "#c8cbc3")
            r = QRectF(option.rect)
            cx, cy = r.center().x(), r.center().y()
            half_w = min(4.2, max(2.6, r.width() * 0.24))
            half_h = min(2.4, max(1.6, r.height() * 0.16))
            pen = QPen(col, 1.75)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            if element == QStyle.PrimitiveElement.PE_IndicatorArrowUp:
                painter.drawLine(QPointF(cx - half_w, cy + half_h * 0.6), QPointF(cx, cy - half_h))
                painter.drawLine(QPointF(cx, cy - half_h), QPointF(cx + half_w, cy + half_h * 0.6))
            else:
                painter.drawLine(QPointF(cx - half_w, cy - half_h * 0.6), QPointF(cx, cy + half_h))
                painter.drawLine(QPointF(cx, cy + half_h), QPointF(cx + half_w, cy - half_h * 0.6))
            painter.restore()
            return

        super().drawPrimitive(element, option, painter, widget)
