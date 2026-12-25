# -*- coding: utf-8 -*-
"""报告导出子包：把一次分析 / DOE 设计的结果导出为 Word、Excel、PDF。

设计原则
--------
- 导出是"按需"的：分析主流程仍只写 ``result.json`` + ``report.md``；
- 三种格式共用同一个 ``ReportModel``，保证内容一致；
- 重依赖（python-docx / reportlab / openpyxl）在对应后端内部延迟导入，
  普通分析启动不受影响；
- PDF 优先使用系统微软雅黑，失败时回退 reportlab 内置的 STSong-Light 中文字体。
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Sequence

from ..common import log_progress
from .docx_writer import export_docx
from .model import (
    DEFAULT_FORMATS,
    ReportModel,
    ReportSection,
    _CHART_LABELS,
    _FORMAT_ALIASES,
    _analysis_model,
    _chart_label,
    _display,
    _doe_design_model,
    _record_exports,
    _resolve_run_dir,
    build_report_model,
    normalize_formats,
)
from .pdf_writer import _pdf_fonts, export_pdf
from .xlsx_writer import export_xlsx

log = logging.getLogger(__name__)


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


__all__ = [
    "DEFAULT_FORMATS",
    "ReportModel",
    "ReportSection",
    "build_report_model",
    "export_docx",
    "export_pdf",
    "export_report",
    "export_xlsx",
    "normalize_formats",
]
