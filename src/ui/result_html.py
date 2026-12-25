# -*- coding: utf-8 -*-
"""分析结果与 DOE 设计的 HTML 视图渲染器（适配 QTextDocument CSS 子集，与控制器解耦）。"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Callable

from ..common import clean_label, format_metric_value
from ..export import _chart_label
from ..interpret import format_interpretation_text


def _section_heading(title: str, anchor: str, badge: str = "") -> str:
    """使用 QTextDocument 稳定支持的表格结构渲染带左侧色条的章节标题与锚点。"""
    badge_html = (
        f'&nbsp;&nbsp;<span style="background-color:#E9F5F3; color:#0F625C; '
        f'font-size:8.5pt; font-weight:600;">&nbsp;{html.escape(badge)}&nbsp;</span>'
        if badge
        else ""
    )
    return (
        '<table width="100%" cellspacing="0" cellpadding="0" '
        'style="border:0; margin-top:14px; margin-bottom:6px;">'
        "<tr>"
        f'<td width="4" bgcolor="#0F766E" style="border:0; padding:0;"><a name="{html.escape(anchor)}">&nbsp;</a></td>'
        '<td style="border:0; padding:2px 0 2px 9px; color:#154360; '
        f'font-size:11pt; font-weight:700;">{html.escape(title)}{badge_html}</td>'
        "</tr></table>"
    )


def _callout_box(body_html: str, *, accent: str = "#0F766E", bg: str = "#F4F9F8", border: str = "#CFE8E3") -> str:
    """使用 QTextDocument 稳定支持的嵌套表格渲染强调提示块。"""
    return (
        f'<table width="100%" cellspacing="0" cellpadding="0" '
        f'style="border:1px solid {border}; background-color:{bg}; margin-top:4px; margin-bottom:10px;">'
        "<tr>"
        f'<td width="4" bgcolor="{accent}" style="border:0; padding:0;"></td>'
        f'<td style="border:0; padding:9px 12px; background-color:{bg};">{body_html}</td>'
        "</tr></table>"
    )


def _interpretation_provider_label(interp: dict) -> str:
    if not interp:
        return ""
    if interp.get("llm_text"):
        model = str(interp.get("model") or "").strip()
        return f"LLM 增强解读（{model}）" if model else "LLM 增强解读"
    provider = str(interp.get("provider") or "rules").strip().lower()
    if provider == "rules":
        return "本地规则引擎（离线）"
    return provider


def render_analysis_html(
    result: dict,
    *,
    viewport_width: int = 760,
    is_fullscreen: bool = False,
    image_size_lookup: Callable[[Path], tuple[int, int] | None] | None = None,
) -> str:
    """把统计结果、明细表、结论、AI 解读与图表渲染为 QTextBrowser 兼容 HTML。"""
    body_pt = "10.5pt" if is_fullscreen else "9.8pt"
    style = (
        "<style>"
        f"body {{ font-family: 'Microsoft YaHei UI'; font-size: {body_pt}; color: #1E293B; line-height: 1.6; margin: 4px 6px; }}"
        "h2 { color: #0F2537; font-size: 14pt; margin: 2px 0 8px 0; }"
        "a { color: #0F766E; text-decoration: none; }"
        ".meta-bar { color: #475569; margin: 0 0 8px 0; }"
        ".toc-bar { background-color: #F6F9FC; border: 1px solid #E2E8F0; padding: 5px 9px; margin: 4px 0 10px 0; font-size: 9pt; color: #475569; }"
        "table.data { border-collapse: collapse; width: 100%; margin: 6px 0 12px 0; }"
        "table.data th, table.data td { border: 1px solid #D8E1EC; padding: 6px 9px; text-align: left; }"
        "table.data th { background-color: #EEF4F9; color: #19344F; font-weight: 700; }"
        ".chart-wrap { margin: 10px 0 16px 0; text-align: center; }"
        ".chart-caption { color: #334155; font-weight: 700; margin: 0 0 5px 0; text-align: left; }"
        ".chart-hint { color: #64748B; font-size: 8.5pt; font-weight: 400; }"
        "</style>"
    )

    metrics_items = list((result.get("metrics") or {}).items())
    metrics_rows = []
    for idx, (name, value) in enumerate(metrics_items):
        bg = "#F8FAFC" if idx % 2 == 1 else "#FFFFFF"
        metrics_rows.append(
            f"<tr><th width='30%'>{html.escape(str(name))}</th>"
            f"<td bgcolor='{bg}' style='background-color:{bg};'>{html.escape(format_metric_value(value))}</td></tr>"
        )
    metrics_html = (
        _section_heading("核心统计指标", "sec-metrics")
        + f'<table class="data">{"".join(metrics_rows)}</table>'
        if metrics_rows
        else ""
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
    for t_idx, table in enumerate(result.get("tables") or []):
        columns = table.get("columns") or []
        rows = table.get("rows") or []
        if not columns:
            continue
        title = str(table.get("title") or "详细结果")
        header = "".join(f"<th>{html.escape(str(col))}</th>" for col in columns)
        body_rows = []
        for r_idx, row in enumerate(rows):
            bg = "#F8FAFC" if r_idx % 2 == 1 else "#FFFFFF"
            cells = "".join(
                f'<td bgcolor="{bg}" style="background-color:{bg};">'
                + html.escape("—" if val is None or val == "" else format_metric_value(val))
                + "</td>"
                for val in row
            )
            body_rows.append(f"<tr>{cells}</tr>")
        anchor = "sec-tables" if t_idx == 0 else f"sec-table-{t_idx}"
        tables_html.append(
            _section_heading(title, anchor)
            + f'<table class="data"><tr>{header}</tr>{"".join(body_rows)}</table>'
        )

    interp_obj = result.get("interpretation") or {}
    interpretation = format_interpretation_text(interp_obj)
    interp_badge = _interpretation_provider_label(interp_obj)

    max_img_width = max(440, int(viewport_width) - (64 if is_fullscreen else 44))
    if not is_fullscreen:
        max_img_width = min(max_img_width, 960)
    charts_html = []
    for idx, chart_path in enumerate(result.get("charts") or []):
        path = Path(chart_path)
        if not path.is_file():
            continue
        dims = image_size_lookup(path) if image_size_lookup is not None else None
        width = min(dims[0], max_img_width) if dims else max_img_width
        url = html.escape(path.resolve().as_uri())
        caption = html.escape(_chart_label(path))
        charts_html.append(
            '<div class="chart-wrap">'
            f'<p class="chart-caption">{caption}'
            '　<span class="chart-hint">（点击图表可放大查看或复制）</span></p>'
            f'<a href="chart://view/{idx}"><img src="{url}" width="{width}" alt="{caption}"></a>'
            "</div>"
        )

    toc_links: list[str] = []
    if metrics_rows:
        toc_links.append('<a href="#sec-metrics">核心指标</a>')
    if tables_html:
        toc_links.append(f'<a href="#sec-tables">明细表 ({len(tables_html)})</a>')
    toc_links.append('<a href="#sec-conclusion">结论</a>')
    if interpretation:
        toc_links.append('<a href="#sec-ai">AI 解读</a>')
    if charts_html:
        toc_links.append(f'<a href="#sec-charts">图表 ({len(charts_html)})</a>')
    toc_html = (
        '<div class="toc-bar"><b>快速跳转：</b> ' + "　·　".join(toc_links) + "</div>"
        if len(toc_links) >= 2
        else ""
    )

    engine = result.get("engine") or "Python"
    n_val = result.get("input", {}).get("n", "—")
    dur = result.get("duration_sec", "—")
    conclusion_html = _section_heading("结论", "sec-conclusion") + _callout_box(
        html.escape(result.get("conclusion", "")).replace("\n", "<br>")
    )
    ai_html = (
        _section_heading("AI 解读与建议", "sec-ai", badge=interp_badge)
        + _callout_box(
            html.escape(interpretation).replace("\n", "<br>"),
            accent="#154360",
            bg="#F6F9FC",
            border="#D8E1EC",
        )
        if interpretation
        else ""
    )
    charts_section = (
        _section_heading(f"图表（共 {len(charts_html)} 张）", "sec-charts")
        + "".join(charts_html)
        if charts_html
        else ""
    )

    return (
        style
        + "<h2>"
        + html.escape(result.get("method", "分析结果"))
        + "</h2>"
        + '<p class="meta-bar">'
        + f'<span style="background-color:#E9F5F3; color:#0F625C; font-weight:600;">&nbsp;{html.escape(str(engine))}&nbsp;</span>　'
        + f"<b>样本量：</b>{n_val}　<b>耗时：</b>{dur} 秒　"
        + f"<b>图表：</b>{len(charts_html)} 张</p>"
        + toc_html
        + filter_line
        + metrics_html
        + "".join(tables_html)
        + conclusion_html
        + ai_html
        + charts_section
    )


def render_doe_html(result: dict) -> str:
    """把 DOE 设计结果渲染为 QTextBrowser 兼容 HTML。"""
    style = (
        "<style>"
        "body { font-family: 'Microsoft YaHei UI'; color: #1E293B; line-height: 1.55; margin: 4px 6px; }"
        "h2 { color: #14263D; margin-bottom: 6px; }"
        "table.data { border-collapse: collapse; width: 100%; margin: 6px 0 12px 0; }"
        "table.data th, table.data td { border: 1px solid #D8E1EC; padding: 6px 9px; text-align: left; }"
        "table.data th { background-color: #EEF4F9; color: #19344F; font-weight: 700; }"
        "</style>"
    )
    rows_html = []
    for idx, (key, value) in enumerate((result.get("summary") or {}).items()):
        bg = "#F8FAFC" if idx % 2 == 1 else "#FFFFFF"
        rows_html.append(
            f"<tr><th width='30%'>{html.escape(str(key))}</th>"
            f"<td bgcolor='{bg}' style='background-color:{bg};'>{html.escape(str(value))}</td></tr>"
        )
    return (
        style
        + "<h2>DOE 设计已生成</h2>"
        + f'<table class="data">{"".join(rows_html)}</table>'
        + "<p><b>因子：</b>"
        + html.escape("、".join(result.get("factor_names") or []))
        + "</p><p><b>运行表：</b>"
        + html.escape(str(result.get("xlsx_path", "")))
        + "</p><p><b>设计说明：</b>"
        + html.escape(str(result.get("report_md", "")))
        + "</p>"
    )
