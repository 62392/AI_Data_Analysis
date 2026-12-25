# -*- coding: utf-8 -*-
"""PDF (.pdf) 报告导出后端。"""
from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from .model import ReportModel, _chart_label, _display

log = logging.getLogger(__name__)

_FONT_LOCK = threading.Lock()
_PDF_FONTS: dict[str, str] | None = None


def _pdf_fonts() -> dict[str, str]:
    """注册 PDF 中文字体：优先微软雅黑，失败回退 STSong-Light。"""
    global _PDF_FONTS
    if _PDF_FONTS is not None:
        return _PDF_FONTS
    with _FONT_LOCK:
        if _PDF_FONTS is not None:
            return _PDF_FONTS
        from reportlab.pdfbase import pdfmetrics

        font_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        regular = font_dir / "msyh.ttc"
        bold = font_dir / "msyhbd.ttc"
        if regular.exists():
            try:
                from reportlab.pdfbase.ttfonts import TTFont

                pdfmetrics.registerFont(
                    TTFont("WorkbenchCN", str(regular), subfontIndex=0)
                )
                if bold.exists():
                    pdfmetrics.registerFont(
                        TTFont("WorkbenchCN-Bold", str(bold), subfontIndex=0)
                    )
                    bold_name = "WorkbenchCN-Bold"
                else:
                    bold_name = "WorkbenchCN"
                _PDF_FONTS = {"regular": "WorkbenchCN", "bold": bold_name}
                return _PDF_FONTS
            except Exception as exc:  # noqa: BLE001
                log.warning("注册微软雅黑失败，回退内置中文字体：%s", exc)

        from reportlab.pdfbase.cidfonts import UnicodeCIDFont

        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        _PDF_FONTS = {"regular": "STSong-Light", "bold": "STSong-Light"}
        return _PDF_FONTS


def _pdf_styles():
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle

    fonts = _pdf_fonts()
    return {
        "title": ParagraphStyle(
            "Title",
            fontName=fonts["bold"],
            fontSize=20,
            leading=26,
            textColor=colors.HexColor("#1F4E79"),
            spaceAfter=4,
        ),
        "subtitle": ParagraphStyle(
            "Subtitle",
            fontName=fonts["regular"],
            fontSize=9,
            leading=13,
            textColor=colors.HexColor("#666666"),
            spaceAfter=10,
        ),
        "h1": ParagraphStyle(
            "H1",
            fontName=fonts["bold"],
            fontSize=14,
            leading=20,
            textColor=colors.HexColor("#1F4E79"),
            spaceBefore=12,
            spaceAfter=6,
            keepWithNext=True,
        ),
        "h2": ParagraphStyle(
            "H2",
            fontName=fonts["bold"],
            fontSize=11,
            leading=16,
            textColor=colors.HexColor("#2F6F9F"),
            spaceBefore=8,
            spaceAfter=3,
            keepWithNext=True,
        ),
        "body": ParagraphStyle(
            "Body", fontName=fonts["regular"], fontSize=10, leading=16, spaceAfter=4
        ),
        "note": ParagraphStyle(
            "Note",
            fontName=fonts["regular"],
            fontSize=8,
            leading=12,
            textColor=colors.HexColor("#777777"),
        ),
        "cell": ParagraphStyle(
            "Cell", fontName=fonts["regular"], fontSize=8, leading=11
        ),
        "cell_small": ParagraphStyle(
            "CellSmall", fontName=fonts["regular"], fontSize=7.5, leading=10
        ),
        "header": ParagraphStyle(
            "Header",
            fontName=fonts["bold"],
            fontSize=8,
            leading=11,
            textColor=colors.white,
        ),
    }


def _pdf_paragraph(text: Any, style) -> Any:
    from reportlab.platypus import Paragraph

    content = escape(str(text)).replace("\n", "<br/>")
    return Paragraph(content, style)


def _pdf_col_widths(columns, rows, available: float) -> list[float]:
    weights = []
    for index, name in enumerate(columns):
        longest = len(str(name))
        for row in rows[:80]:
            if index < len(row):
                longest = max(longest, len(_display(row[index])))
        weights.append(max(longest, 4))
    total = sum(weights) or 1
    widths = [available * weight / total for weight in weights]
    cap = available * 0.45
    widths = [min(width, cap) for width in widths]
    scale = available / (sum(widths) or 1)
    return [width * scale for width in widths]


def _pdf_table(columns, rows, styles, available: float):
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle

    small = len(columns) >= 6
    cell_style = styles["cell_small"] if small else styles["cell"]
    data = [[_pdf_paragraph(column, styles["header"]) for column in columns]]
    for row in rows:
        data.append(
            [
                _pdf_paragraph(
                    _display(row[index] if index < len(row) else ""), cell_style
                )
                for index in range(len(columns))
            ]
        )
    table = Table(
        data,
        colWidths=_pdf_col_widths(columns, rows, available),
        repeatRows=1,
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F4E79")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#B0B0B0")),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#F2F6FA")],
                ),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


def _pdf_image(chart: Path, available: float):
    from PIL import Image as PILImage
    from reportlab.lib.units import cm
    from reportlab.platypus import Image

    with PILImage.open(chart) as image:
        width, height = image.size
    target_width = min(available, 17 * cm)
    target_height = target_width * height / max(1, width)
    if target_height > 13 * cm:
        target_height = 13 * cm
        target_width = target_height * width / max(1, height)
    return Image(str(chart), width=target_width, height=target_height)


def export_pdf(model: ReportModel, path: str | Path) -> Path:
    """导出 PDF 报告。"""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import cm
    from reportlab.platypus import SimpleDocTemplate, Spacer

    fonts = _pdf_fonts()
    styles = _pdf_styles()
    available = A4[0] - 3.6 * cm

    def footer(canvas, document):
        canvas.saveState()
        canvas.setFont(fonts["regular"], 8)
        canvas.setFillColor(colors.HexColor("#888888"))
        canvas.drawString(1.8 * cm, 1.1 * cm, "AI 数据分析工作台")
        canvas.drawRightString(A4[0] - 1.8 * cm, 1.1 * cm, f"第 {document.page} 页")
        canvas.restoreState()

    story = [
        _pdf_paragraph(model.title, styles["title"]),
        _pdf_paragraph(model.subtitle, styles["subtitle"]),
    ]

    story.append(_pdf_paragraph("分析对象" if model.kind == "analysis" else "设计信息", styles["h1"]))
    info_rows = [[label, value] for label, value in model.info]
    story.append(_pdf_table(["项目", "内容"], info_rows, styles, available))

    if model.metrics:
        story.append(
            _pdf_paragraph(
                "统计结果" if model.kind == "analysis" else "设计摘要", styles["h1"]
            )
        )
        story.append(
            _pdf_table(["指标", "数值"], [[k, v] for k, v in model.metrics], styles, available)
        )

    for item in model.sections:
        story.append(_pdf_paragraph(item.title, styles["h2"]))
        story.append(_pdf_table(item.columns, item.rows, styles, available))

    if model.conclusion:
        story.append(_pdf_paragraph("结论", styles["h1"]))
        story.append(_pdf_paragraph(model.conclusion, styles["body"]))

    interpretation = model.interpretation or {}
    if interpretation:
        story.append(_pdf_paragraph("AI 解读与建议", styles["h1"]))
        if interpretation.get("llm_text"):
            story.append(_pdf_paragraph(interpretation["llm_text"], styles["body"]))
            source = "LLM 增强"
        else:
            story.append(
                _pdf_paragraph(interpretation.get("summary") or "", styles["body"])
            )
            highlights = interpretation.get("highlights") or []
            if highlights:
                story.append(_pdf_paragraph("关键要点", styles["h2"]))
                for item in highlights:
                    story.append(_pdf_paragraph(f"• {item}", styles["body"]))
            advice = interpretation.get("advice") or []
            if advice:
                story.append(_pdf_paragraph("建议", styles["h2"]))
                for item in advice:
                    story.append(_pdf_paragraph(f"• {item}", styles["body"]))
            source = "本地规则引擎（离线）"
        story.append(_pdf_paragraph(f"解读来源：{source}。", styles["note"]))

    if model.charts:
        story.append(_pdf_paragraph("图表", styles["h1"]))
        for chart in model.charts:
            story.append(_pdf_image(chart, available))
            story.append(_pdf_paragraph(_chart_label(chart), styles["note"]))
            story.append(Spacer(1, 6))

    if model.raw_log:
        story.append(_pdf_paragraph("原始输出", styles["h1"]))
        story.append(
            _pdf_paragraph(
                f"完整原始输出见：{model.raw_log.name}（与报告位于同一目录）。",
                styles["note"],
            )
        )

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    document = SimpleDocTemplate(
        str(target),
        pagesize=A4,
        leftMargin=1.8 * cm,
        rightMargin=1.8 * cm,
        topMargin=1.6 * cm,
        bottomMargin=1.8 * cm,
        title=model.title,
        author="AI 数据分析工作台",
    )
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return target
