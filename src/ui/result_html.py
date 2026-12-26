# -*- coding: utf-8 -*-
"""分析结果与 DOE 设计的 HTML 视图渲染器 — 量化线场（Quantized Line Field）纸面 / 暗夜双主题与三档字体层级。"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Callable

from ..common import clean_label, format_metric_value
from ..export import _chart_label
from ..interpret import format_interpretation_text
from .theme import FONT_MONO, FONT_SANS, FONT_SERIF, is_dark_theme


def _html_palette(dark: bool) -> dict[str, str]:
    if dark:
        return {
            "text": "#d2d4ce",
            "title": "#fafaf8",
            "muted": "#92968e",
            "link": "#6ea0ff",
            "card_bg": "#191b19",
            "surface_bg": "#1f211f",
            "border": "#2d302c",
            "border_soft": "#252824",
            "th_bg": "#1f211f",
            "th_fg": "#fafaf8",
            "zebra": "#151715",
            "row_even": "#191b19",
            "badge_bg": "#2152e7",
            "badge_fg": "#fafaf8",
            "mint_bg": "#1c1e1c",
            "mint_border": "#3a3e38",
            "mint_accent": "#fafaf8",
            "indigo_bg": "#151c33",
            "indigo_border": "#2a418f",
            "indigo_accent": "#2152e7",
            "amber_bg": "#2b1618",
            "amber_border": "#7a2328",
            "amber_accent": "#ec353e",
            "chart_mat": "#fafaf8",
        }
    return {
        "text": "#202220",
        "title": "#202220",
        "muted": "#686b64",
        "link": "#2152e7",
        "card_bg": "#fafaf8",
        "surface_bg": "#eeeeeb",
        "border": "#d9dbd5",
        "border_soft": "#e4e5e0",
        "th_bg": "#eeeeeb",
        "th_fg": "#202220",
        "zebra": "#F4F4F0",
        "row_even": "#fafaf8",
        "badge_bg": "#2152e7",
        "badge_fg": "#fafaf8",
        "mint_bg": "#eeeeeb",
        "mint_border": "#d9dbd5",
        "mint_accent": "#202220",
        "indigo_bg": "#f3f6ff",
        "indigo_border": "#cdd9fb",
        "indigo_accent": "#2152e7",
        "amber_bg": "#fdebec",
        "amber_border": "#f4b8bc",
        "amber_accent": "#ec353e",
        "chart_mat": "#fafaf8",
    }


def _section_heading(title: str, anchor: str, badge: str = "", *, accent: str = "#2152e7", pal: dict[str, str]) -> str:
    """使用 QTextDocument 稳定支持的表格结构渲染带左侧 3px 刻度条与编辑部衬线标题的章节头。"""
    badge_html = (
        f'&nbsp;&nbsp;<span style="background-color:{pal["badge_bg"]}; color:{pal["badge_fg"]}; '
        f'font-family:{FONT_MONO}; font-size:7.9pt; font-weight:600;">&nbsp;{html.escape(badge)}&nbsp;</span>'
        if badge
        else ""
    )
    return (
        '<table width="100%" cellspacing="0" cellpadding="0" '
        'style="border:0; margin-top:12px; margin-bottom:6px;">'
        "<tr>"
        f'<td width="3" bgcolor="{accent}" style="border:0; padding:0;"><a name="{html.escape(anchor)}">&nbsp;</a></td>'
        f'<td style="border:0; padding:2px 0 2px 10px; color:{pal["title"]}; '
        f'font-family:{FONT_SERIF}; font-size:10.8pt; font-weight:400;">{html.escape(title)}{badge_html}</td>'
        "</tr></table>"
    )


def _callout_box(
    body_html: str,
    *,
    accent: str,
    bg: str,
    border: str,
    text_color: str,
    kicker: str = "",
) -> str:
    """使用 QTextDocument 稳定支持的柔色卡片渲染结论与 AI 解读块。"""
    kicker_html = (
        f'<div style="color:{accent}; font-size:8.2pt; font-weight:700; margin-bottom:4px;">'
        f"{html.escape(kicker)}</div>"
        if kicker
        else ""
    )
    return (
        f'<table width="100%" cellspacing="0" cellpadding="0" '
        f'style="border:1px solid {border}; background-color:{bg}; margin-top:4px; margin-bottom:11px;">'
        "<tr>"
        f'<td width="4" bgcolor="{accent}" style="border:0; padding:0;"></td>'
        f'<td style="border:0; padding:10px 13px; background-color:{bg}; color:{text_color};">'
        f"{kicker_html}{body_html}</td>"
        "</tr></table>"
    )


def _format_kpi_value(name: str, value: object) -> str | None:
    """判断指标是否适合放入紧凑 KPI 卡片，并输出不折行、不撑爆宽度的紧凑展示文本。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        if value != value:  # NaN
            return None
        name_l = str(name).lower()
        if ("p 值" in name_l or "p值" in name_l or "p-value" in name_l or name_l == "p") and 0 <= value < 0.001:
            return "<0.001"
        av = abs(value)
        if av == 0:
            return "0"
        if av >= 1e6 or av < 1e-3:
            return f"{value:.2e}"
        return f"{value:.4g}"
    text = format_metric_value(value).strip()
    if not text or len(text) > 16:
        return None
    if any(ch in text for ch in ("\n", "=", "+", "~", ";", "；")):
        return None
    return text


def _kpi_strip(metrics_items: list[tuple[str, object]], *, viewport_width: int = 760, pal: dict[str, str]) -> str:
    """将适合摘要展示的核心短指标渲染为响应式 KPI 卡片网格（窄窗 2 列、宽窗 4 列）。"""
    picks: list[tuple[str, str]] = []
    for name, value in metrics_items:
        compact = _format_kpi_value(str(name), value)
        if compact is not None:
            picks.append((str(name), compact))
        if len(picks) >= 4:
            break
    if len(picks) < 2:
        return ""

    cols = 2 if (viewport_width < 560 and len(picks) > 2) else len(picks)
    col_pct = int(100 // cols)
    rows_html: list[str] = []
    for start in range(0, len(picks), cols):
        chunk = picks[start : start + cols]
        cells: list[str] = []
        for name, val_str in chunk:
            label_disp = name if len(name) <= 14 else name[:13] + "…"
            cells.append(
                f'<td width="{col_pct}%" bgcolor="{pal["surface_bg"]}" '
                f'style="background-color:{pal["surface_bg"]}; border:1px solid {pal["border"]}; padding:8px 11px; vertical-align:top;">'
                f'<div style="color:{pal["muted"]}; font-size:7.8pt; font-weight:500; margin-bottom:3px;">{html.escape(label_disp)}</div>'
                f'<div style="color:{pal["title"]}; font-family:{FONT_MONO}; font-size:10.8pt; font-weight:600;">{html.escape(val_str)}</div>'
                "</td>"
            )
        while len(cells) < cols:
            cells.append(f'<td width="{col_pct}%" style="border:0;"></td>')
        rows_html.append(f"<tr>{''.join(cells)}</tr>")

    return (
        '<table width="100%" cellspacing="5" cellpadding="0" style="border:0; margin:2px 0 6px 0;">'
        f"{''.join(rows_html)}</table>"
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
    dark_mode: bool | None = None,
    image_size_lookup: Callable[[Path], tuple[int, int] | None] | None = None,
) -> str:
    """把统计结果、明细表、结论、AI 解读与图表渲染为浅色/深色 Soft UI 风格 QTextBrowser HTML。"""
    dark = is_dark_theme() if dark_mode is None else bool(dark_mode)
    pal = _html_palette(dark)
    body_pt = "10.2pt" if is_fullscreen else "9.3pt"
    style = (
        "<style>"
        f"body {{ font-family: {FONT_SANS}; font-size: {body_pt}; color: {pal['text']}; line-height: 1.62; margin: 4px 6px; }}"
        f"h2 {{ font-family: {FONT_SERIF}; color: {pal['title']}; font-size: 13.6pt; font-weight: 400; margin: 0 0 5px 0; }}"
        f"a {{ color: {pal['link']}; text-decoration: none; font-weight: 600; }}"
        f".meta-pill {{ color: {pal['muted']}; font-family: {FONT_MONO}; font-size: 8.1pt; font-weight: 400; }}"
        f".engine-pill {{ background-color: {pal['badge_bg']}; color: {pal['badge_fg']}; font-family: {FONT_MONO}; font-size: 8.0pt; font-weight: 600; }}"
        f".toc-bar {{ background-color: {pal['surface_bg']}; border: 1px solid {pal['border']}; padding: 5px 10px; margin: 6px 0 8px 0; font-size: 8.4pt; color: {pal['muted']}; }}"
        "table.data { border-collapse: collapse; width: 100%; margin: 5px 0 12px 0; }"
        f"table.data th, table.data td {{ border: 1px solid {pal['border']}; padding: 6px 9px; text-align: left; color: {pal['text']}; }}"
        f"table.data th {{ background-color: {pal['th_bg']}; color: {pal['th_fg']}; font-weight: 600; font-size: 8.6pt; }}"
        f".chart-caption {{ font-family: {FONT_SERIF}; color: {pal['title']}; font-weight: 400; margin: 0 0 5px 0; text-align: left; }}"
        f".chart-hint {{ font-family: {FONT_MONO}; color: {pal['muted']}; font-size: 7.9pt; font-weight: 400; }}"
        "</style>"
    )

    metrics_items = list((result.get("metrics") or {}).items())
    metrics_rows = []
    for idx, (name, value) in enumerate(metrics_items):
        bg = pal["zebra"] if idx % 2 == 1 else pal["row_even"]
        metrics_rows.append(
            f"<tr><th width='32%'>{html.escape(str(name))}</th>"
            f"<td bgcolor='{bg}' style='background-color:{bg}; font-family:{FONT_MONO}; font-weight:600; color:{pal['title']};'>"
            f"{html.escape(format_metric_value(value))}</td></tr>"
        )
    kpi_html = _kpi_strip(metrics_items, viewport_width=viewport_width, pal=pal)
    metrics_html = (
        _section_heading("核心统计指标", "sec-metrics", badge=f"{len(metrics_items)} 项", accent=pal["indigo_accent"], pal=pal)
        + kpi_html
        + f'<table class="data" width="100%">{"".join(metrics_rows)}</table>'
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
        filter_line = _callout_box(
            "<b>筛选范围：</b>" + html.escape("；".join(rendered_filters)),
            accent=pal["amber_accent"],
            bg=pal["amber_bg"],
            border=pal["amber_border"],
            text_color=pal["text"],
        )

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
            bg = pal["zebra"] if r_idx % 2 == 1 else pal["row_even"]
            cells = "".join(
                f'<td bgcolor="{bg}" style="background-color:{bg};">'
                + html.escape("—" if val is None or val == "" else format_metric_value(val))
                + "</td>"
                for val in row
            )
            body_rows.append(f"<tr>{cells}</tr>")
        anchor = "sec-tables" if t_idx == 0 else f"sec-table-{t_idx}"
        tables_html.append(
            _section_heading(title, anchor, badge=f"{len(rows)} 行", accent=pal["indigo_accent"], pal=pal)
            + f'<table class="data" width="100%"><tr>{header}</tr>{"".join(body_rows)}</table>'
        )

    interp_obj = result.get("interpretation") or {}
    interpretation = format_interpretation_text(interp_obj)
    interp_badge = _interpretation_provider_label(interp_obj)

    max_img_width = max(240, int(viewport_width) - (72 if is_fullscreen else 56))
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
            f'<table width="100%" cellspacing="0" cellpadding="0" '
            f'style="border:1px solid {pal["border"]}; background-color:{pal["card_bg"]}; margin:10px 0 14px 0;">'
            f"<tr><td style='padding:9px 12px 6px 12px; border-bottom:1px solid {pal['border_soft']};'>"
            f'<span class="chart-caption">{caption}</span>'
            '　<span class="chart-hint">点击放大查看 / 左右翻页 / 复制</span>'
            "</td></tr>"
            f"<tr><td align='center' bgcolor='{pal['chart_mat']}' style='background-color:{pal['chart_mat']}; padding:10px;'>"
            f'<a href="chart://view/{idx}"><img src="{url}" width="{width}" alt="{caption}"></a>'
            "</td></tr></table>"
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
    hero_html = (
        f'<table width="100%" cellspacing="0" cellpadding="0" '
        f'style="border:1px solid {pal["border"]}; background-color:{pal["card_bg"]}; margin-bottom:6px;">'
        "<tr><td style='padding:9px 12px;'>"
        f"<h2>{html.escape(result.get('method', '分析结果'))}</h2>"
        f'<div style="color:{pal["muted"]}; font-size:8.5pt;">'
        f'<span class="engine-pill">&nbsp;{html.escape(str(engine))}&nbsp;</span>&nbsp;&nbsp;'
        f'<span class="meta-pill">样本量 <b style="color:{pal["title"]};">{n_val}</b></span>&nbsp;&nbsp;·&nbsp;&nbsp;'
        f'<span class="meta-pill">耗时 <b style="color:{pal["title"]};">{dur}s</b></span>&nbsp;&nbsp;·&nbsp;&nbsp;'
        f'<span class="meta-pill">图表 <b style="color:{pal["title"]};">{len(charts_html)}</b> 张</span>'
        "</div></td></tr></table>"
    )

    conclusion_html = _section_heading("结论", "sec-conclusion", accent=pal["mint_accent"], pal=pal) + _callout_box(
        html.escape(result.get("conclusion", "")).replace("\n", "<br>"),
        accent=pal["mint_accent"],
        bg=pal["mint_bg"],
        border=pal["mint_border"],
        text_color=pal["text"],
        kicker="核心判定",
    )
    ai_html = (
        _section_heading("AI 解读与建议", "sec-ai", badge=interp_badge, accent=pal["indigo_accent"], pal=pal)
        + _callout_box(
            html.escape(interpretation).replace("\n", "<br>"),
            accent=pal["indigo_accent"],
            bg=pal["indigo_bg"],
            border=pal["indigo_border"],
            text_color=pal["text"],
            kicker="洞察与行动建议",
        )
        if interpretation
        else ""
    )
    charts_section = (
        _section_heading(f"图表（共 {len(charts_html)} 张）", "sec-charts", accent=pal["indigo_accent"], pal=pal)
        + "".join(charts_html)
        if charts_html
        else ""
    )

    return (
        style
        + hero_html
        + toc_html
        + filter_line
        + metrics_html
        + "".join(tables_html)
        + conclusion_html
        + ai_html
        + charts_section
    )


def render_doe_html(result: dict, *, dark_mode: bool | None = None) -> str:
    """把 DOE 设计结果渲染为浅色/深色 Soft UI 风格 QTextBrowser HTML。"""
    dark = is_dark_theme() if dark_mode is None else bool(dark_mode)
    pal = _html_palette(dark)
    style = (
        "<style>"
        f"body {{ font-family: {FONT_SANS}; color: {pal['text']}; line-height: 1.65; margin: 4px 6px; }}"
        f"h2 {{ font-family: {FONT_SERIF}; color: {pal['title']}; font-size: 13.6pt; font-weight: 400; margin: 0 0 8px 0; }}"
        "table.data { border-collapse: collapse; width: 100%; margin: 6px 0 14px 0; }"
        f"table.data th, table.data td {{ border: 1px solid {pal['border']}; padding: 7px 10px; text-align: left; color: {pal['text']}; }}"
        f"table.data th {{ background-color: {pal['th_bg']}; color: {pal['th_fg']}; font-weight: 600; }}"
        "</style>"
    )
    rows_html = []
    for idx, (key, value) in enumerate((result.get("summary") or {}).items()):
        bg = pal["zebra"] if idx % 2 == 1 else pal["row_even"]
        rows_html.append(
            f"<tr><th width='32%'>{html.escape(str(key))}</th>"
            f"<td bgcolor='{bg}' style='background-color:{bg};'>{html.escape(str(value))}</td></tr>"
        )
    return (
        style
        + "<h2>DOE 试验设计已生成</h2>"
        + f'<table class="data" width="100%">{"".join(rows_html)}</table>'
        + _callout_box(
            "<p style='margin:0 0 4px 0;'><b>因子：</b>"
            + html.escape("、".join(result.get("factor_names") or []))
            + "</p><p style='margin:0 0 4px 0;'><b>运行表：</b>"
            + html.escape(str(result.get("xlsx_path", "")))
            + "</p><p style='margin:0;'><b>设计说明：</b>"
            + html.escape(str(result.get("report_md", "")))
            + "</p>",
            accent=pal["mint_accent"],
            bg=pal["mint_bg"],
            border=pal["mint_border"],
            text_color=pal["text"],
            kicker="输出文件",
        )
    )
