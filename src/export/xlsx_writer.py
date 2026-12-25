# -*- coding: utf-8 -*-
"""Excel (.xlsx) 报告导出后端。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .model import ReportModel, _chart_label, _display

_INVALID_SHEET = re.compile(r"[\[\]:*?/\\]")


def _sheet_title(base: str, used: set[str]) -> str:
    title = _INVALID_SHEET.sub("_", str(base or "Sheet"))[:31] or "Sheet"
    candidate = title
    index = 2
    while candidate in used:
        suffix = f"_{index}"
        candidate = title[: 31 - len(suffix)] + suffix
        index += 1
    used.add(candidate)
    return candidate


def _excel_value(value: Any):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, list):
        return "；".join(_display(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def _excel_table(worksheet, columns, rows, start_row: int = 1):
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    thin = Side(style="thin", color="B0B0B0")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(name="Microsoft YaHei", bold=True, color="FFFFFF", size=10)
    body_font = Font(name="Microsoft YaHei", size=9)

    for column_index, name in enumerate(columns, 1):
        cell = worksheet.cell(row=start_row, column=column_index, value=str(name))
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border

    for row_index, row in enumerate(rows, start_row + 1):
        for column_index in range(1, len(columns) + 1):
            value = row[column_index - 1] if column_index - 1 < len(row) else ""
            cell = worksheet.cell(
                row=row_index, column=column_index, value=_excel_value(value)
            )
            cell.font = body_font
            cell.border = border
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    worksheet.freeze_panes = worksheet.cell(row=start_row + 1, column=1)
    for column_index, name in enumerate(columns, 1):
        width = len(str(name)) * 2
        for row in rows[:200]:
            if column_index - 1 < len(row):
                width = max(width, len(_display(row[column_index - 1])))
        worksheet.column_dimensions[get_column_letter(column_index)].width = min(
            max(width + 2, 8), 60
        )


def _excel_images(worksheet, charts: list[Path]) -> None:
    from openpyxl.drawing.image import Image as ExcelImage
    from openpyxl.styles import Font
    from PIL import Image as PILImage

    worksheet.column_dimensions["A"].width = 4
    for letter in "BCDEFGHIJK":
        worksheet.column_dimensions[letter].width = 12
    row = 2
    for chart in charts:
        worksheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=11)
        caption = worksheet.cell(row=row, column=1, value=_chart_label(chart))
        caption.font = Font(
            name="Microsoft YaHei", bold=True, size=10, color="1F4E79"
        )
        row += 1
        with PILImage.open(chart) as image:
            width, height = image.size
        target_width = 760
        target_height = max(1, int(height * target_width / max(1, width)))
        picture = ExcelImage(str(chart))
        picture.width = target_width
        picture.height = target_height
        worksheet.add_image(picture, f"B{row}")
        row += max(20, int(target_height / 18) + 3)


def export_xlsx(model: ReportModel, path: str | Path) -> Path:
    """导出 Excel 报告：概览、指标、各详细表格、图表、原始输出。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    workbook = Workbook()
    used: set[str] = set()

    overview = workbook.active
    overview.title = _sheet_title("概览", used)
    overview.merge_cells("A1:D1")
    title_cell = overview["A1"]
    title_cell.value = model.title
    title_cell.font = Font(name="Microsoft YaHei", size=16, bold=True, color="1F4E79")
    title_cell.alignment = Alignment(vertical="center")
    overview.row_dimensions[1].height = 28
    overview.merge_cells("A2:D2")
    overview["A2"].value = model.subtitle
    overview["A2"].font = Font(name="Microsoft YaHei", size=9, color="666666")
    overview.column_dimensions["A"].width = 18
    overview.column_dimensions["B"].width = 90
    overview.column_dimensions["C"].width = 18
    overview.column_dimensions["D"].width = 18

    label_fill = PatternFill("solid", fgColor="DCE6F1")
    label_font = Font(name="Microsoft YaHei", bold=True, size=9)
    body_font = Font(name="Microsoft YaHei", size=9)
    thin = Side(style="thin", color="D0D0D0")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    row = 4
    for label, value in model.info:
        label_cell = overview.cell(row=row, column=1, value=label)
        label_cell.fill = label_fill
        label_cell.font = label_font
        label_cell.border = border
        value_cell = overview.cell(row=row, column=2, value=value)
        value_cell.font = body_font
        value_cell.alignment = Alignment(vertical="top", wrap_text=True)
        value_cell.border = border
        overview.merge_cells(start_row=row, start_column=2, end_row=row, end_column=4)
        row += 1

    def write_block(heading: str, text: str) -> None:
        nonlocal row
        row += 1
        heading_cell = overview.cell(row=row, column=1, value=heading)
        heading_cell.font = Font(
            name="Microsoft YaHei", bold=True, size=11, color="1F4E79"
        )
        row += 1
        overview.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
        text_cell = overview.cell(row=row, column=1, value=text)
        text_cell.font = body_font
        text_cell.alignment = Alignment(vertical="top", wrap_text=True)
        lines = max(1, len(text) // 80 + text.count("\n") + 1)
        overview.row_dimensions[row].height = min(150, 15 * lines)
        row += 1

    if model.conclusion:
        write_block("结论", model.conclusion)

    interpretation = model.interpretation or {}
    if interpretation:
        if interpretation.get("llm_text"):
            text = str(interpretation["llm_text"])
        else:
            parts = [str(interpretation.get("summary") or "")]
            highlights = interpretation.get("highlights") or []
            if highlights:
                parts.append("关键要点：")
                parts.extend(f"· {item}" for item in highlights)
            advice = interpretation.get("advice") or []
            if advice:
                parts.append("建议：")
                parts.extend(f"· {item}" for item in advice)
            text = "\n".join(parts)
        write_block("AI 解读与建议", text)

    if model.metrics:
        metrics_sheet = workbook.create_sheet(_sheet_title("指标", used))
        _excel_table(metrics_sheet, ["指标", "数值"], [[k, v] for k, v in model.metrics])

    for item in model.sections:
        sheet = workbook.create_sheet(_sheet_title(item.title, used))
        _excel_table(sheet, item.columns, item.rows)

    if model.charts:
        chart_sheet = workbook.create_sheet(_sheet_title("图表", used))
        _excel_images(chart_sheet, model.charts)

    if model.raw_log:
        raw_sheet = workbook.create_sheet(_sheet_title("原始输出", used))
        try:
            text = model.raw_log.read_text(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            text = ""
        for index, line in enumerate(text.splitlines() or [""], 1):
            raw_sheet.cell(row=index, column=1, value=line)
        raw_sheet.column_dimensions["A"].width = 120

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(target)
    return target
