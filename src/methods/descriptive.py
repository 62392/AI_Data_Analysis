# -*- coding: utf-8 -*-
"""基础分布方法：描述性统计、正态性检验。"""
from __future__ import annotations

from pathlib import Path
from typing import Mapping

import numpy as np

from .. import charts
from ..common import fmt_num


def _small_sample_note(n: int) -> str:
    if n < 20:
        return "（注意：样本量较小，正态性检验功效有限，结论仅供参考。）"
    return ""


def _normality_conclusion(p: dict, alpha: float, n: int) -> str:
    """把 P 值（可能是 "<0.005" 这种上界）翻译成中文结论。

    关键点：``<0.005`` 时只知道 P 值小于 0.005，不能当成恰好 0.005。
    """
    upper = p["is_upper_bound"]
    p_value = p["p_value"]
    p_text = p["p_text"]

    if upper:
        if p_value <= alpha:
            text = (
                f"P 值 {p_text}，小于显著性水平 α={alpha}，"
                "拒绝正态性假设，数据不符合正态分布。"
            )
        else:
            text = (
                f"P 值 {p_text}，但该上界大于 α={alpha}，"
                "无法精确判定，建议提高方法分辨率或改用其他检验。"
            )
    elif p_value <= alpha:
        text = (
            f"P 值 {p_text} ≤ α={alpha}，"
            "拒绝正态性假设，数据不符合正态分布。"
        )
    else:
        text = (
            f"P 值 {p_text} > α={alpha}，"
            "不能拒绝正态性假设，数据未显示显著偏离正态分布。"
        )
    return text + _small_sample_note(n)


def run_describe(bridge, columns: Mapping[str, np.ndarray], ctx: dict) -> dict:
    """Minitab DESCRIBE：十项描述性统计 + 三张图。"""
    name, values = next(iter(columns.items()))
    n = int(np.size(values))

    bridge.set_column(values, 1)
    metrics, raw = bridge.describe(1)

    chart_paths = []
    if ctx.get("make_charts", True):
        chart_paths.extend(
            charts.describe_figures(
                values,
                {"column": name},
                Path(ctx["chart_dir"]),
            )
        )

    conclusion = (
        f"{name} 共 {n} 个有效数值：均值 {fmt_num(metrics['Mean'])}，"
        f"中位数 {fmt_num(metrics['Median'])}，标准差 {fmt_num(metrics['StDev'])}，"
        f"范围 {fmt_num(metrics['Minimum'])} ~ {fmt_num(metrics['Maximum'])}。"
    )
    return {
        "metrics": metrics,
        "conclusion": conclusion,
        "charts": chart_paths,
        "raw": raw,
    }


def run_normality(bridge, columns: Mapping[str, np.ndarray], ctx: dict) -> dict:
    """Minitab Anderson-Darling 正态性检验 + 三联图。"""
    name, values = next(iter(columns.items()))
    n = int(np.size(values))
    if n < 8:
        raise ValueError(
            f"正态性检验至少需要 8 个有效数值（当前列 {name} 只有 {n} 个）。"
        )

    bridge.set_column(values, 1)
    p_info, raw = bridge.normality(1)
    alpha = float(ctx.get("alpha", 0.05))

    is_fallback = bool(getattr(bridge, "is_python_fallback", False))
    metrics = {
        "样本量 N": n,
        "检验方法": "Anderson-Darling（Python 降级）" if is_fallback else "Anderson-Darling（Minitab）",
        "P 值": p_info["p_text"],
        "显著性水平 α": alpha,
    }

    chart_paths = []
    if ctx.get("make_charts", True):
        chart_paths.extend(
            charts.normality_figures(
                values,
                {"column": name, "p_text": p_info["p_text"]},
                Path(ctx["chart_dir"]),
            )
        )

    return {
        "metrics": metrics,
        "conclusion": _normality_conclusion(p_info, alpha, n),
        "charts": chart_paths,
        "raw": raw,
    }
