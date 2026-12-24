# -*- coding: utf-8 -*-
"""报告导出：把一次分析 / DOE 设计的结果导出为 Word、Excel、PDF。

设计原则
--------
- 导出是"按需"的：分析主流程仍只写 ``result.json`` + ``report.md``；
- 三种格式共用同一个 ``ReportModel``，保证内容一致；
- 重依赖（python-docx / reportlab / openpyxl）在对应函数内部延迟导入，
  普通分析启动不受影响；
- PDF 优先使用系统微软雅黑，失败时回退 reportlab 内置的 STSong-Light 中文字体。
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence
from xml.sax.saxutils import escape

from .common import format_metric_value, log_progress

log = logging.getLogger(__name__)

DEFAULT_FORMATS = ("docx", "xlsx", "pdf")
_FORMAT_ALIASES = {
    "word": "docx",
    "doc": "docx",
    "docx": "docx",
    "excel": "xlsx",
    "xls": "xlsx",
    "xlsx": "xlsx",
    "pdf": "pdf",
}
_FONT_LOCK = threading.Lock()
_PDF_FONTS: dict[str, str] | None = None

_CHART_LABELS = {
    "describe": "描述性统计图",
    "describe_histogram": "描述性统计 · 直方图",
    "describe_boxplot": "描述性统计 · 箱线图",
    "describe_run_chart": "描述性统计 · 运行图",
    "normality": "正态性检验图",
    "normality_histogram": "正态性检验 · 直方图与拟合",
    "normality_qq": "正态性检验 · Q-Q 图",
    "normality_boxplot": "正态性检验 · 箱线图",
    "capability": "过程能力图",
    "capability_distribution": "过程能力 · 分布与规格限",
    "capability_indices": "过程能力 · 能力指数图",
    "imr": "I-MR 控制图",
    "i_chart": "I 控制图（单值）",
    "mr_chart": "MR 控制图（移动极差）",
    "xbar_r": "Xbar-R 控制图",
    "xbar_chart": "Xbar 控制图（子组均值）",
    "r_chart": "R 控制图（子组极差）",
    "correlation": "相关性散点图",
    "regression": "回归拟合图",
    "regression_fit": "回归分析 · 散点与拟合线",
    "regression_residual": "回归分析 · 残差 vs 拟合值",
    "regression_qq": "回归分析 · 残差 Q-Q 图",
    "one_sample_t": "单样本 t 检验图",
    "two_sample_t": "双样本 t 检验图",
    "paired_t": "配对 t 检验图",
    "paired_t_diff_hist": "配对 t 检验 · 差值分布图",
    "paired_t_change": "配对 t 检验 · 配对前后变化图",
    "anova": "方差分析图",
    "mann_whitney": "Mann-Whitney U 检验图",
    "kruskal_wallis": "Kruskal-Wallis 检验图",
    "gage_rr": "Gage R&R 图",
    "gage_rr_components": "Gage R&R · 方差分量贡献率",
    "gage_rr_by_operator": "Gage R&R · 按操作员测量值",
    "gage_rr_by_part": "Gage R&R · 各部件均值折线",
    "doe_pareto": "DOE 效应 Pareto 图",
    "doe_main_effects": "DOE 主效应图",
    "doe_interactions": "DOE 交互作用图",
    "histogram_fit": "分布直方图与正态拟合",
    "run_chart": "顺序运行图",
    "qq_plot": "正态 Q-Q 概率图",
    "grouped_boxplot": "分组箱线散点图",
    "two_group_boxplot": "两列分布对比箱线图",
    "interval_plot": "分组均值区间图",
    "grouped_histogram": "分组分布对比图",
    "grouped_scatter": "散点拟合图",
    "multi_vari": "多变量图（Multi-Vari）",
    "corr_heatmap": "数值变量相关性热力图",
    "corr_r_p_bar": "各因素相关系数 r & P 值对照图",
    "screening_pareto": "多因子关键原因筛查排序图",
    "multireg_actual_vs_pred": "多元回归 · 实际值与拟合值对比图",
    "multireg_coef_t": "多元回归 · 因子 t 值与共线性诊断图",
    "sixpack": "过程能力六合一汇总图（拼接版）",
}


def _chart_label(chart: Path) -> str:
    return _CHART_LABELS.get(chart.stem, chart.stem)


@dataclass
class ReportSection:
    title: str
    columns: list[str]
    rows: list[list[Any]] = field(default_factory=list)


@dataclass
class ReportModel:
    kind: str  # "analysis" | "doe_design"
    title: str
    subtitle: str
    info: list[tuple[str, str]]
    metrics: list[tuple[str, str]]
    sections: list[ReportSection]
    conclusion: str
    interpretation: dict
    charts: list[Path]
    raw_log: Path | None
    run_dir: Path
    generated_at: str


# ---------------------------------------------------------------------------
# 结果模型
# ---------------------------------------------------------------------------
def _display(value: Any) -> str:
    """表格单元格的展示文本。"""
    if value is None:
        return "—"
    if isinstance(value, list):
        return "；".join(_display(item) for item in value) if value else "无"
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, default=str)
    return format_metric_value(value)


def _analysis_model(result: dict, run_dir: Path) -> ReportModel:
    input_info = result.get("input") or {}
    columns = input_info.get("columns") or []
    info = [
        ("数据文件", str(input_info.get("file", ""))),
        ("工作表", str(input_info.get("sheet", ""))),
        ("分析列", "、".join(str(column) for column in columns)),
        ("有效样本量", str(input_info.get("n", ""))),
        ("分析引擎", str(result.get("engine", ""))),
        ("显著性水平 α", str(result.get("alpha", ""))),
    ]
    row_filters = input_info.get("row_filters") or []
    if row_filters:
        details = []
        for rule in row_filters:
            column = rule.get("column_name") or f"第{int(rule.get('column', 0)) + 1}列"
            value = rule.get("value")
            details.append(
                f"{column} {rule.get('operator', '')}"
                + (f" {value}" if value not in (None, "") else "")
            )
        info.append(("数据筛选（AND）", "；".join(details)))
    params = {
        key: value
        for key, value in (result.get("params") or {}).items()
        if value is not None
    }
    if params:
        info.append(
            ("方法参数", "、".join(f"{key} = {value}" for key, value in params.items()))
        )
    if result.get("duration_sec") is not None:
        info.append(("分析耗时", f"{result['duration_sec']} 秒"))
    generated_at = str(result.get("finished_at") or result.get("started_at") or "")
    if generated_at:
        info.append(("生成时间", generated_at))

    metrics = [
        (str(name), format_metric_value(value))
        for name, value in (result.get("metrics") or {}).items()
    ]

    sections = []
    for table in result.get("tables") or []:
        table_columns = [str(column) for column in table.get("columns") or []]
        table_rows = [list(row) for row in table.get("rows") or []]
        if table_columns and table_rows:
            sections.append(
                ReportSection(
                    title=str(table.get("title") or "详细结果"),
                    columns=table_columns,
                    rows=table_rows,
                )
            )

    charts = [
        Path(path)
        for path in (result.get("charts") or [])
        if path and Path(path).exists()
    ]
    raw = result.get("raw_log")
    raw_path = Path(raw) if raw and Path(raw).exists() else None
    subtitle = f"分析引擎：{result.get('engine', '')}"
    if generated_at:
        subtitle += f"　|　生成时间：{generated_at}"

    return ReportModel(
        kind="analysis",
        title=f"{result.get('method', '数据分析')}报告",
        subtitle=subtitle,
        info=info,
        metrics=metrics,
        sections=sections,
        conclusion=str(result.get("conclusion") or ""),
        interpretation=result.get("interpretation") or {},
        charts=charts,
        raw_log=raw_path,
        run_dir=run_dir,
        generated_at=generated_at,
    )


def _doe_design_model(result: dict, run_dir: Path) -> ReportModel:
    summary = result.get("summary") or {}
    factor_names = [str(name) for name in result.get("factor_names") or []]
    columns = [str(column) for column in result.get("columns") or []]
    rows = [list(row) for row in result.get("rows") or []]

    info = [
        ("设计类型", "2 水平全因子 / 部分因子设计"),
        ("因子数", str(summary.get("因子数", len(factor_names)))),
        ("试验次数", str(summary.get("试验次数", len(rows)))),
        ("仿行", str(summary.get("仿行", ""))),
        ("中心点", str(summary.get("中心点", ""))),
        ("随机化", str(summary.get("随机化", ""))),
    ]
    generated_at = str(result.get("finished_at") or result.get("started_at") or "")
    if generated_at:
        info.append(("生成时间", generated_at))

    metrics = [
        (str(name), format_metric_value(value)) for name, value in summary.items()
    ]
    sections = []
    if factor_names:
        sections.append(
            ReportSection(
                title="因子与水平",
                columns=["因子", "低水平", "中心水平", "高水平"],
                rows=[[name, "-1", "0", "+1"] for name in factor_names],
            )
        )
    if columns and rows:
        sections.append(ReportSection(title="运行表", columns=columns, rows=rows))

    raw = result.get("raw_log")
    raw_path = Path(raw) if raw and Path(raw).exists() else None
    subtitle = "DOE 试验设计"
    if factor_names:
        subtitle += f"　|　因子：{'、'.join(factor_names)}"

    return ReportModel(
        kind="doe_design",
        title="DOE 试验设计报告",
        subtitle=subtitle,
        info=info,
        metrics=metrics,
        sections=sections,
        conclusion=(
            "设计已生成。请按「运行序」执行试验，并把每次测量结果填入「响应」列；"
            "中心点行用于检验曲率，不要跳过。因子列的 -1 / +1 是编码水平，"
            "请按实际工艺参数对应低/高水平执行。"
        ),
        interpretation={},
        charts=[],
        raw_log=raw_path,
        run_dir=run_dir,
        generated_at=generated_at,
    )


def build_report_model(result: dict, run_dir: str | Path | None = None) -> ReportModel:
    """把 result.json 的内容转换成统一的报告模型。"""
    path = _resolve_run_dir(result, run_dir)
    if isinstance(result.get("metrics"), dict):
        return _analysis_model(result, path)
    if isinstance(result.get("summary"), dict) and isinstance(result.get("rows"), list):
        return _doe_design_model(result, path)
    raise ValueError(
        "无法识别报告格式：既没有 metrics（分析结果），也没有 summary/rows（DOE 设计）"
    )


def _resolve_run_dir(result: dict, run_dir: str | Path | None) -> Path:
    if run_dir is not None:
        path = Path(run_dir)
    elif result.get("run_dir"):
        path = Path(result["run_dir"])
    elif result.get("report_md"):
        path = Path(result["report_md"]).parent
    elif result.get("result_json"):
        path = Path(result["result_json"]).parent
    else:
        raise ValueError("无法确定报告目录：请在 result 中提供 run_dir，或显式传入 run_dir")
    path = path.expanduser().resolve()
    if not path.is_dir():
        raise FileNotFoundError(f"报告目录不存在：{path}")
    return path


def normalize_formats(formats) -> list[str]:
    """把 "docx,pdf" / ["word", "excel"] 等写法规范化为格式列表。"""
    if formats is None:
        return list(DEFAULT_FORMATS)
    if isinstance(formats, str):
        items = [part for part in re.split(r"[,，\s]+", formats) if part.strip()]
    else:
        items = [str(part).strip() for part in formats if str(part).strip()]
    normalized: list[str] = []
    for item in items:
        fmt = _FORMAT_ALIASES.get(item.lower())
        if fmt is None:
            raise ValueError(
                f"不支持的导出格式：{item!r}（可选：docx、xlsx、pdf）"
            )
        if fmt not in normalized:
            normalized.append(fmt)
    if not normalized:
        raise ValueError("至少需要选择一种导出格式（docx、xlsx、pdf）")
    return normalized


# ---------------------------------------------------------------------------
# 公共导出入口
# ---------------------------------------------------------------------------
def export_report(
    result: dict,
    formats: Sequence[str] | str | None = None,
    run_dir: str | Path | None = None,
    out_dir: str | Path | None = None,
) -> dict[str, str]:
    """把一次分析 / DOE 设计导出为指定格式，返回 ``{格式: 文件路径}``。"""
    run_path = _resolve_run_dir(result, run_dir)
    selected = normalize_formats(formats)
    model = build_report_model(result, run_path)

    target_dir = Path(out_dir).expanduser().resolve() if out_dir else run_path
    target_dir.mkdir(parents=True, exist_ok=True)
    log_progress(log, "导出", f"开始导出报告（格式：{'、'.join(f.upper() for f in selected)}）→ {target_dir}")

    exports: dict[str, str] = {}
    for fmt in selected:
        target = target_dir / f"report.{fmt}"
        if fmt == "docx":
            export_docx(model, target)
        elif fmt == "xlsx":
            export_xlsx(model, target)
        elif fmt == "pdf":
            export_pdf(model, target)
        exports[fmt] = str(target)
        log_progress(log, "导出", f"已生成 {fmt.upper()}：{target.name}")

    result["exports"] = exports
    _record_exports(run_path, exports)
    log_progress(log, "完成", f"报告导出完成（共 {len(exports)} 个文件）")
    return exports


def _record_exports(run_dir: Path, exports: dict[str, str]) -> None:
    """把导出路径回写到 result.json（存在时）。"""
    result_file = run_dir / "result.json"
    if not result_file.exists():
        return
    try:
        data = json.loads(result_file.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - 回写失败不影响导出结果
        log.warning("读取 result.json 失败，未记录导出路径：%s", exc)
        return
    data["exports"] = exports
    temporary = result_file.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    os.replace(temporary, result_file)


# ---------------------------------------------------------------------------
# Word
# ---------------------------------------------------------------------------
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
    from docx.shared import Pt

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
    from docx.enum.text import WD_ALIGN_PARAGRAPH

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


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------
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
    from openpyxl.styles import Alignment, Font, PatternFill, Border, Side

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


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------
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
