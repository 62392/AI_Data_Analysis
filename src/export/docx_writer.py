# -*- coding: utf-8 -*-
"""Word (.docx) 报告导出后端。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .model import ReportModel, _chart_label, _display


def _word_eastasia(rpr, name: str = "微软雅黑") -> None:
    """设置东亚字体；rFonts 元素不存在时创建。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    rfonts = rpr.rFonts
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)


def _word_set_run(run, size=None, bold=None, color=None, name="Microsoft YaHei"):
    from docx.shared import Pt, RGBColor

    run.font.name = name
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if color is not None:
        run.font.color.rgb = RGBColor.from_string(color)
    _word_eastasia(run._element.get_or_add_rPr())


def _word_shade(cell, color: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tc_pr = cell._tc.get_or_add_tcPr()
    shading = OxmlElement("w:shd")
    shading.set(qn("w:fill"), color)
    tc_pr.append(shading)


def _word_cell_text(cell, text: str, *, bold=False, size=9, color=None):
    cell.text = ""
    paragraph = cell.paragraphs[0]
    for index, line in enumerate(str(text).split("\n")):
        if index:
            paragraph = cell.add_paragraph()
        run = paragraph.add_run(line)
        _word_set_run(run, size=size, bold=bold, color=color)


def _word_heading(doc, text: str, level: int = 1):
    paragraph = doc.add_heading(level=level)
    run = paragraph.add_run(text)
    _word_set_run(
        run,
        size=16 if level == 1 else 12.5,
        bold=True,
        color="1F4E79" if level == 1 else "2F6F9F",
    )
    return paragraph


def _word_paragraph(doc, text: str, *, size=10.5, bold=False, color=None, align=None):
    paragraph = doc.add_paragraph()
    if align is not None:
        paragraph.alignment = align
    run = paragraph.add_run(str(text))
    _word_set_run(run, size=size, bold=bold, color=color)
    return paragraph


def _word_table(doc, columns: list[str], rows: list[list[Any]], font_size=9):
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.shared import Cm

    table = doc.add_table(rows=1, cols=len(columns))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True

    for index, column in enumerate(columns):
        cell = table.rows[0].cells[index]
        _word_cell_text(cell, column, bold=True, size=font_size, color="FFFFFF")
        _word_shade(cell, "1F4E79")

    for row in rows:
        cells = table.add_row().cells
        for index, column in enumerate(columns):
            value = row[index] if index < len(row) else ""
            _word_cell_text(cells[index], _display(value), size=font_size)

    # 表格常用宽度：留出页边距后铺满
    for column in table.columns:
        column.width = Cm(17.0 / max(1, len(columns)))
    return table


def export_docx(model: ReportModel, path: str | Path) -> Path:
    """导出 Word 报告。"""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Inches, Pt, RGBColor

    document = Document()
    section = document.sections[0]
    section.top_margin = Cm(2)
    section.bottom_margin = Cm(2)
    section.left_margin = Cm(2)
    section.right_margin = Cm(2)

    normal = document.styles["Normal"]
    normal.font.name = "Microsoft YaHei"
    normal.font.size = Pt(10.5)
    _word_eastasia(normal.element.get_or_add_rPr())

    _word_paragraph(
        document,
        model.title,
        size=22,
        bold=True,
        color="1F4E79",
        align=WD_ALIGN_PARAGRAPH.CENTER,
    )
    _word_paragraph(
        document,
        model.subtitle,
        size=9,
        color="666666",
        align=WD_ALIGN_PARAGRAPH.CENTER,
    )

    _word_heading(document, "分析对象" if model.kind == "analysis" else "设计信息")
    info_table = document.add_table(rows=0, cols=2)
    info_table.style = "Table Grid"
    for label, value in model.info:
        cells = info_table.add_row().cells
        _word_cell_text(cells[0], label, bold=True, size=9)
        _word_shade(cells[0], "DCE6F1")
        _word_cell_text(cells[1], value, size=9)

    if model.metrics:
        _word_heading(document, "统计结果" if model.kind == "analysis" else "设计摘要")
        _word_table(document, ["指标", "数值"], [[k, v] for k, v in model.metrics])

    if model.sections:
        _word_heading(document, "详细结果")
        for item in model.sections:
            _word_paragraph(document, item.title, size=11.5, bold=True, color="2F6F9F")
            _word_table(document, item.columns, item.rows, font_size=8.5)

    if model.conclusion:
        _word_heading(document, "结论")
        _word_paragraph(document, model.conclusion, size=10.5)

    interpretation = model.interpretation or {}
    if interpretation:
        _word_heading(document, "AI 解读与建议")
        llm_text = interpretation.get("llm_text")
        if llm_text:
            _word_paragraph(document, str(llm_text))
            source = "LLM 增强"
        else:
            _word_paragraph(document, str(interpretation.get("summary") or ""))
            highlights = interpretation.get("highlights") or []
            if highlights:
                _word_paragraph(document, "关键要点", bold=True, size=10.5)
                for item in highlights:
                    document.add_paragraph(str(item), style="List Bullet")
            advice = interpretation.get("advice") or []
            if advice:
                _word_paragraph(document, "建议", bold=True, size=10.5)
                for item in advice:
                    document.add_paragraph(str(item), style="List Bullet")
            source = "本地规则引擎（离线）"
        _word_paragraph(document, f"解读来源：{source}。", size=8, color="777777")

    if model.charts:
        _word_heading(document, "图表")
        for chart in model.charts:
            document.add_picture(str(chart), width=Inches(6.2))
            document.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
            _word_paragraph(
                document,
                _chart_label(chart),
                size=8,
                color="666666",
                align=WD_ALIGN_PARAGRAPH.CENTER,
            )

    if model.raw_log:
        _word_heading(document, "原始输出")
        _word_paragraph(
            document,
            f"完整原始输出见：{model.raw_log.name}（与报告位于同一目录）。",
            size=9,
            color="555555",
        )

    footer = section.footer.paragraphs[0]
    footer.text = "由 AI 数据分析工作台自动生成"
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in footer.runs:
        run.font.size = Pt(8)
        run.font.color.rgb = RGBColor(0x88, 0x88, 0x88)

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    document.save(target)
    return target
