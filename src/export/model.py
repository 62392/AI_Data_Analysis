# -*- coding: utf-8 -*-
"""报告导出通用模型与格式规范化。"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..common import format_metric_value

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
