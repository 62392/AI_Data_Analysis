# -*- coding: utf-8 -*-
"""分析结果与 DOE 设计的 HTML 视图渲染器（与主窗口控制器状态解耦）。"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Callable

from ..common import clean_label, format_metric_value
from ..export import _chart_label
from ..interpret import format_interpretation_text


def render_analysis_html(
    result: dict,
    *,
    viewport_width: int = 760,
    is_fullscreen: bool = False,
    image_size_lookup: Callable[[Path], tuple[int, int] | None] | None = None,
) -> str:
    """把统计结果、明细表、结论、AI 解读与图表渲染为 QTextBrowser HTML。"""
    body_pt = "10.5pt" if is_fullscreen else "9.8pt"
    style = (
        "<style>"
        f"body {{ font-family: 'Microsoft YaHei UI'; font-size: {body_pt}; color: #1E293B; line-height: 1.6; margin: 4px 6px; }}"
        "h2 { color: #0F2537; font-size: 14pt; margin: 2px 0 8px 0; }"
        "h3 { color: #154360; font-size: 11pt; margin: 14px 0 6px 0; border-left: 3px solid #0F766E; padding-left: 8px; }"
        ".meta-bar { color: #475569; margin: 0 0 10px 0; }"
        ".badge { background: #E9F5F3; color: #0F625C; padding: 2px 8px; border-radius: 4px; font-weight: 600; }"
        "table { border-collapse: collapse; width: 100%; margin: 6px 0 12px 0; }"
        "th, td { border: 1px solid #D8E1EC; padding: 6px 9px; text-align: left; }"
        "th { background: #EEF4F9; color: #19344F; font-weight: 700; }"
        "tr:nth-child(even) td { background: #F8FAFC; }"
        ".callout { background: #F4F9F8; border: 1px solid #CFE8E3; border-radius: 6px; padding: 9px 12px; margin: 6px 0 10px 0; }"
        ".chart-wrap { margin: 10px 0 16px 0; text-align: center; }"
        ".chart-caption { color: #334155; font-weight: 700; margin: 0 0 6px 0; text-align: left; }"
        "</style>"
    )
    metrics_rows = "".join(
        f"<tr><th width='28%'>{html.escape(str(name))}</th>"
        f"<td>{html.escape(format_metric_value(value))}</td></tr>"
        for name, value in (result.get("metrics") or {}).items()
    )
    filters = result.get("input", {}).get("row_filters") or []
    filter_line = ""
    if filters:
        rendered_filters = []
        for rule in filters:
            column = clean_label(rule.get("column_name")) or f"第{int(rule.get('column', 0)) + 1}列"
            value = rule.get("value", "")
            rendered_filters.append(f"{column} {rule.get('operator', '')} {value}".strip())
        filter_line = "<p><b>筛选范围：</b>" + html.escape("；".join(rendered_filters)) + "</p>"

    tables_html = []
    for table in result.get("tables") or []:
        columns = table.get("columns") or []
        rows = table.get("rows") or []
        if not columns:
            continue
        title = html.escape(str(table.get("title") or "详细结果"))
        header = "".join(f"<th>{html.escape(str(col))}</th>" for col in columns)
        body_rows = []
        for row in rows:
            cells = "".join(
                "<td>"
                + html.escape("—" if val is None or val == "" else format_metric_value(val))
                + "</td>"
                for val in row
            )
            body_rows.append(f"<tr>{cells}</tr>")
        tables_html.append(f"<h3>{title}</h3><table><tr>{header}</tr>{''.join(body_rows)}</table>")

    interpretation = format_interpretation_text(result.get("interpretation") or {})
    max_img_width = max(440, int(viewport_width) - (64 if is_fullscreen else 44))
    if not is_fullscreen:
        max_img_width = min(max_img_width, 960)
    charts_html = []
    for chart_path in result.get("charts") or []:
        path = Path(chart_path)
        if not path.is_file():
            continue
        dims = image_size_lookup(path) if image_size_lookup is not None else None
        width = min(dims[0], max_img_width) if dims else max_img_width
        url = html.escape(path.resolve().as_uri())
        caption = html.escape(_chart_label(path))
        charts_html.append(
            f'<div class="chart-wrap"><p class="chart-caption">{caption}</p>'
            f'<img src="{url}" width="{width}" alt="{caption}"></div>'
        )

    engine = result.get("engine") or "Python"
    n_val = result.get("input", {}).get("n", "—")
    dur = result.get("duration_sec", "—")
    return (
        style
        + "<h2>"
        + html.escape(result.get("method", "分析结果"))
        + "</h2>"
        + f'<p class="meta-bar"><span class="badge">{html.escape(str(engine))}</span>　'
        + f"<b>样本量：</b>{n_val}　<b>耗时：</b>{dur} 秒　"
        + f"<b>图表：</b>{len(charts_html)} 张</p>"
        + filter_line
        + (f"<table>{metrics_rows}</table>" if metrics_rows else "")
        + "".join(tables_html)
        + '<h3>结论</h3><div class="callout">'
        + html.escape(result.get("conclusion", "")).replace("\n", "<br>")
        + "</div>"
        + (
            '<h3>AI 解读与建议</h3><div class="callout">'
            + html.escape(interpretation).replace("\n", "<br>")
            + "</div>"
            if interpretation
            else ""
        )
        + (f"<h3>图表</h3>{''.join(charts_html)}" if charts_html else "")
    )


def render_doe_html(result: dict) -> str:
    """把 DOE 设计结果渲染为 QTextBrowser HTML。"""
    style = (
        "<style>"
        "body { font-family: 'Microsoft YaHei UI'; color: #1E293B; line-height: 1.5; }"
        "h2 { color: #14263D; margin-bottom: 6px; }"
        "table { border-collapse: collapse; width: 100%; margin: 6px 0 12px 0; }"
        "th, td { border: 1px solid #D8E1EC; padding: 5px 8px; text-align: left; }"
        "th { background: #F1F5F9; color: #19344F; font-weight: 700; }"
        "</style>"
    )
    return (
        style
        + "<h2>DOE 设计已生成</h2>"
        + "<table>"
        + "".join(
            f"<tr><th>{html.escape(str(key))}</th><td>{html.escape(str(value))}</td></tr>"
            for key, value in (result.get("summary") or {}).items()
        )
        + "</table><p><b>因子：</b>"
        + html.escape("、".join(result.get("factor_names") or []))
        + "</p><p><b>运行表：</b>"
        + html.escape(str(result.get("xlsx_path", "")))
        + "</p><p><b>设计说明：</b>"
        + html.escape(str(result.get("report_md", "")))
        + "</p>"
    )
