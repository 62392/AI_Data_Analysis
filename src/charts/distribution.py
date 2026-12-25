# -*- coding: utf-8 -*-
"""分布、运行与多因子探索图表：描述性统计、正态性、直方图、运行图、Q-Q、区间图、Multi-Vari、筛查图。"""
from __future__ import annotations

import logging
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

from ..common import clean_label
from .base import (
    COLOR_ACCENT,
    COLOR_FILL,
    COLOR_MAIN,
    _PALETTE,
    _ci_pct,
    _fmt_p,
    _save,
    _subsample_indices,
    _values_array,
    wrap_module_figures,
)

log = logging.getLogger(__name__)


def describe_figures(values, meta: dict, chart_dir) -> list[str]:
    """描述性统计：拆分为 3 张独立图表（直方图、箱线图、运行图）。"""
    x = _values_array(values)
    n = int(x.size)
    mean = float(np.mean(x))
    sd = float(np.std(x, ddof=1)) if n >= 2 else 0.0
    column = meta.get("column", "C1")
    out_dir = Path(chart_dir)
    paths: list[str] = []

    # 1) 直方图
    fig, ax = plt.subplots(figsize=(7.2, 4.6))
    ax.hist(x, bins="auto", color=COLOR_FILL, edgecolor="white", alpha=0.9)
    ax.axvline(mean, color=COLOR_ACCENT, linestyle="--", linewidth=1.3, label=f"均值 = {mean:.6g}")
    ax.set_title(f"直方图 · {column}（n={n}，均值={mean:.6g}，标准差={sd:.6g}）", fontsize=12)
    ax.set_xlabel(column)
    ax.set_ylabel("频数")
    ax.legend(fontsize=8)
    paths.append(_save(fig, out_dir / "describe_histogram.png"))

    # 2) 箱线图
    fig, ax = plt.subplots(figsize=(5.6, 4.6))
    ax.boxplot(
        x,
        orientation="vertical",
        widths=0.42,
        patch_artist=True,
        boxprops=dict(facecolor=COLOR_FILL),
        medianprops=dict(color=COLOR_ACCENT, linewidth=1.5),
    )
    ax.set_title(f"箱线图 · {column}（n={n}）", fontsize=12)
    ax.set_ylabel(column)
    ax.set_xticks([])
    paths.append(_save(fig, out_dir / "describe_boxplot.png"))

    # 3) 运行图
    fig, ax = plt.subplots(figsize=(8.4, 4.4))
    order = np.arange(1, n + 1)
    idx = _subsample_indices(n, max_points=5000)
    ax.plot(order[idx], x[idx], marker="o" if idx.size <= 300 else None, markersize=4, color=COLOR_MAIN, linewidth=1.2)
    ax.axhline(mean, color=COLOR_ACCENT, linestyle="--", linewidth=1.2, label=f"均值 = {mean:.6g}")
    if n >= 2:
        ax.axhline(mean + 2 * sd, color="#7f8c8d", linestyle=":", linewidth=1.0, label="±2σ")
        ax.axhline(mean - 2 * sd, color="#7f8c8d", linestyle=":", linewidth=1.0)
    ax.set_title(f"运行图（原始顺序）· {column}（n={n}）", fontsize=12)
    ax.set_xlabel("观测序号")
    ax.set_ylabel(column)
    ax.legend(fontsize=8)
    paths.append(_save(fig, out_dir / "describe_run_chart.png"))

    return paths


def normality_figures(values, meta: dict, chart_dir) -> list[str]:
    """正态性检验：拆分为 3 张独立图表（直方图+正态拟合、Q-Q 图、箱线图）。"""
    x = _values_array(values)
    n = int(x.size)
    mean = float(np.mean(x))
    sd = float(np.std(x, ddof=1)) if n >= 2 else 0.0
    column = meta.get("column", "C1")
    p_text = meta.get("p_text", "")
    p_label = f"，AD P {p_text}" if p_text else ""
    out_dir = Path(chart_dir)
    paths: list[str] = []

    # 1) 直方图 + 正态拟合
    fig, ax = plt.subplots(figsize=(7.4, 4.6))
    ax.hist(x, bins="auto", density=True, color=COLOR_FILL, edgecolor="white", alpha=0.9)
    if sd > 0:
        grid = np.linspace(x.min() - 3.5 * sd, x.max() + 3.5 * sd, 200)
        ax.plot(grid, stats.norm.pdf(grid, mean, sd), color=COLOR_ACCENT, linewidth=1.6, label="正态拟合")
        if n >= 3:
            try:
                ax.plot(grid, stats.gaussian_kde(x)(grid), "k--", linewidth=1.2, label="KDE 密度")
            except Exception:  # noqa: BLE001
                pass
    ax.axvline(mean, color="#555555", linestyle=":", linewidth=1.1, label=f"均值 = {mean:.6g}")
    ax.set_title(f"正态性直方图与拟合 · {column}（n={n}{p_label}）", fontsize=12)
    ax.set_xlabel(column)
    ax.set_ylabel("密度")
    ax.legend(fontsize=8)
    paths.append(_save(fig, out_dir / "normality_histogram.png"))

    # 2) 正态 Q-Q 图
    fig, ax = plt.subplots(figsize=(6.4, 4.8))
    try:
        (osm, osr), (slope, intercept, _r) = stats.probplot(x, dist="norm")
        idx = _subsample_indices(len(osm), max_points=4000)
        ax.scatter(osm[idx], osr[idx], s=26, color=COLOR_MAIN, zorder=3)
        ax.plot(osm, slope * osm + intercept, color=COLOR_ACCENT, linewidth=1.3)
    except Exception as exc:  # noqa: BLE001
        log.warning("Q-Q 图绘制失败：%s", exc)
        ax.text(0.5, 0.5, "Q-Q 图不可用", ha="center", va="center", transform=ax.transAxes)
    ax.set_title(f"正态 Q-Q 图 · {column}（n={n}{p_label}）", fontsize=12)
    ax.set_xlabel("理论分位数")
    ax.set_ylabel("样本分位数")
    paths.append(_save(fig, out_dir / "normality_qq.png"))

    # 3) 箱线图
    fig, ax = plt.subplots(figsize=(5.6, 4.6))
    ax.boxplot(
        x,
        orientation="vertical",
        widths=0.42,
        patch_artist=True,
        boxprops=dict(facecolor=COLOR_FILL),
        medianprops=dict(color=COLOR_ACCENT, linewidth=1.5),
    )
    ax.set_title(f"箱线图 · {column}（n={n}）", fontsize=12)
    ax.set_ylabel(column)
    ax.set_xticks([])
    paths.append(_save(fig, out_dir / "normality_boxplot.png"))

    return paths


def describe_figure(values, meta: dict, out_path) -> str:
    """兼容旧单图接口：返回直方图路径。"""
    return describe_figures(values, meta, Path(out_path).parent)[0]


def normality_figure(values, meta: dict, out_path) -> str:
    """兼容旧单图接口：返回正态直方图路径。"""
    return normality_figures(values, meta, Path(out_path).parent)[0]


def histogram_fit_figure(values, meta: dict, out_path) -> str:
    """独立分布直方图 + 正态拟合 + KDE + 可选规格限。"""
    x = _values_array(values)
    n = int(x.size)
    mean = float(np.mean(x))
    sd = float(np.std(x, ddof=1)) if n >= 2 else 0.0
    column = meta.get("column", "Y")
    specs = meta.get("specs") or {}
    lsl, usl, target = specs.get("lsl"), specs.get("usl"), specs.get("target")

    fig, ax = plt.subplots(figsize=(7.6, 4.6))
    ax.hist(x, bins="auto", density=True, color=COLOR_FILL, edgecolor="white", alpha=0.9)
    if sd > 0:
        lo = min([x.min()] + ([float(lsl)] if lsl is not None else []))
        hi = max([x.max()] + ([float(usl)] if usl is not None else []))
        grid = np.linspace(lo - 1.5 * sd, hi + 1.5 * sd, 240)
        ax.plot(grid, stats.norm.pdf(grid, mean, sd), color=COLOR_ACCENT, linewidth=1.6, label="正态拟合")
        if n >= 3:
            try:
                ax.plot(grid, stats.gaussian_kde(x)(grid), "k--", linewidth=1.2, label="KDE 密度")
            except Exception:  # noqa: BLE001
                pass
    ax.axvline(mean, color="#333333", linestyle=":", linewidth=1.2, label=f"均值 = {mean:.6g}")
    if lsl is not None:
        ax.axvline(float(lsl), color=COLOR_ACCENT, linestyle="--", linewidth=1.4, label=f"LSL = {float(lsl):g}")
    if usl is not None:
        ax.axvline(float(usl), color=COLOR_ACCENT, linestyle="--", linewidth=1.4, label=f"USL = {float(usl):g}")
    if target is not None:
        ax.axvline(float(target), color="#27ae60", linestyle="-.", linewidth=1.4, label=f"目标 = {float(target):g}")
    ax.set_title(f"分布直方图与正态拟合 · {column}（n={n}，SD={sd:.5g}）", fontsize=12)
    ax.set_xlabel(column)
    ax.set_ylabel("密度")
    ax.legend(fontsize=8)
    return _save(fig, out_path)


def run_chart_figure(values, meta: dict, out_path) -> str:
    """独立时间/顺序运行图（含均值、±2σ、±3σ 参考线与超界标红）。"""
    x = _values_array(values)
    n = int(x.size)
    mean = float(np.mean(x))
    sd = float(np.std(x, ddof=1)) if n >= 2 else 0.0
    column = meta.get("column", "Y")

    fig, ax = plt.subplots(figsize=(9.2, 4.3))
    order = np.arange(1, n + 1)
    idx = _subsample_indices(n, max_points=5000)
    ax.plot(order[idx], x[idx], color=COLOR_MAIN, linewidth=1.1, marker="o" if idx.size <= 300 else None, markersize=3.8)
    ax.axhline(mean, color="#27ae60", linewidth=1.3, label=f"均值 = {mean:.6g}")
    if sd > 0:
        ax.axhline(mean + 2 * sd, color="#e67e22", linestyle=":", linewidth=1.0, label="±2σ")
        ax.axhline(mean - 2 * sd, color="#e67e22", linestyle=":", linewidth=1.0)
        ax.axhline(mean + 3 * sd, color=COLOR_ACCENT, linestyle="--", linewidth=1.2, label="±3σ")
        ax.axhline(mean - 3 * sd, color=COLOR_ACCENT, linestyle="--", linewidth=1.2)
        out = np.abs(x - mean) > 3 * sd
        if np.any(out):
            ax.scatter(order[out], x[out], color=COLOR_ACCENT, s=46, zorder=4, label=f"超 ±3σ ({int(out.sum())}点)")
    ax.set_title(f"顺序运行图 · {column}（n={n}）", fontsize=12)
    ax.set_xlabel("观测序号")
    ax.set_ylabel(column)
    ax.legend(fontsize=8, loc="best")
    return _save(fig, out_path)


def qq_plot_figure(values, meta: dict, out_path) -> str:
    """独立正态 Q-Q 概率图。"""
    x = _values_array(values)
    column = meta.get("column", "Y")
    fig, ax = plt.subplots(figsize=(6.4, 5.0))
    try:
        (osm, osr), (slope, intercept, r) = stats.probplot(x, dist="norm")
        idx = _subsample_indices(len(osm), max_points=4000)
        ax.scatter(osm[idx], osr[idx], s=24, color=COLOR_MAIN, alpha=0.85, zorder=3)
        ax.plot(osm, slope * osm + intercept, color=COLOR_ACCENT, linewidth=1.4, label=f"正态参考线 (r={r:.4f})")
        ax.legend(fontsize=8)
    except Exception as exc:  # noqa: BLE001
        log.warning("独立 Q-Q 图绘制失败：%s", exc)
        ax.text(0.5, 0.5, "Q-Q 图不可用", ha="center", va="center", transform=ax.transAxes)
    ax.set_title(f"正态 Q-Q 概率图 · {column}（n={x.size}）", fontsize=12)
    ax.set_xlabel("理论分位数")
    ax.set_ylabel("样本分位数")
    return _save(fig, out_path)


def interval_plot_figure(groups: dict, meta: dict, out_path) -> str:
    """Minitab 风格区间图：各组均值与 (1-α) 置信区间误差棒。"""
    names = list(groups.keys())
    arrays = [_values_array(groups[name]) for name in names]
    alpha = float(meta.get("alpha", 0.05))
    ci_pct = _ci_pct(meta)

    means, half_widths = [], []
    for arr in arrays:
        m = float(np.mean(arr))
        means.append(m)
        if arr.size >= 2:
            se = float(np.std(arr, ddof=1)) / np.sqrt(arr.size)
            t_crit = float(stats.t.ppf(1.0 - alpha / 2.0, arr.size - 1))
            half_widths.append(t_crit * se)
        else:
            half_widths.append(0.0)

    positions = np.arange(1, len(names) + 1)
    fig, ax = plt.subplots(figsize=(max(7.0, 1.3 * len(names) + 3.0), 4.6))
    ax.errorbar(
        positions,
        means,
        yerr=half_widths,
        fmt="o-",
        color=COLOR_MAIN,
        ecolor=COLOR_ACCENT,
        elinewidth=1.8,
        capsize=6,
        markersize=7,
        linewidth=1.2,
        label=f"均值 ± {ci_pct} CI",
    )
    all_vals = np.concatenate(arrays) if arrays else np.array([0.0])
    grand_mean = float(np.mean(all_vals))
    ax.axhline(grand_mean, color="#7f8c8d", linestyle="--", linewidth=1.1, label=f"总均值 = {grand_mean:.6g}")
    ax.set_xticks(positions)
    ax.set_xticklabels(names, rotation=20 if len(names) > 6 else 0)
    ax.set_title(
        f"区间图（{ci_pct} 置信区间）· {meta.get('response_name', 'Y')} ~ {meta.get('factor_name', '分组')}",
        fontsize=12,
    )
    ax.set_ylabel(meta.get("response_name", "数值"))
    ax.legend(fontsize=8)
    return _save(fig, out_path)


def grouped_histogram_figure(groups: dict, meta: dict, out_path) -> str:
    """分组直方图与 KDE 密度叠加对比。"""
    names = list(groups.keys())[:8]
    arrays = [_values_array(groups[name]) for name in names]
    all_vals = np.concatenate(arrays)
    lo, hi = float(np.min(all_vals)), float(np.max(all_vals))
    pad = (hi - lo) * 0.1 if hi > lo else 1.0
    grid = np.linspace(lo - pad, hi + pad, 240)

    fig, ax = plt.subplots(figsize=(8.0, 4.8))
    for i, (name, arr) in enumerate(zip(names, arrays)):
        color = _PALETTE[i % len(_PALETTE)]
        ax.hist(arr, bins="auto", density=True, alpha=0.25, color=color, edgecolor="white")
        if arr.size >= 3 and np.ptp(arr) > 0:
            try:
                ax.plot(grid, stats.gaussian_kde(arr)(grid), color=color, linewidth=1.8, label=f"{name} (n={arr.size})")
            except Exception:  # noqa: BLE001
                ax.axvline(float(np.mean(arr)), color=color, linewidth=1.6, label=f"{name} (n={arr.size})")
        else:
            ax.axvline(float(np.mean(arr)), color=color, linewidth=1.6, label=f"{name} (n={arr.size})")
    ax.set_title(
        f"分组分布对比 · {meta.get('response_name', 'Y')}（按 {meta.get('factor_name', '分组')}）",
        fontsize=12,
    )
    ax.set_xlabel(meta.get("response_name", "数值"))
    ax.set_ylabel("密度")
    ax.legend(fontsize=8)
    return _save(fig, out_path)


def multi_vari_figure(frame, target_name: str, factor_names: list[str], meta: dict, out_path) -> str:
    """六西格玛多变量图（Multi-Vari）：展示 1~2 个分类层级下的组内极差与均值连线。"""
    y_vals = pd.to_numeric(frame[target_name], errors="coerce")
    clean = frame.loc[y_vals.notna()].copy()
    clean["_y"] = y_vals.loc[y_vals.notna()].astype(float)
    f1 = factor_names[0]
    f2 = factor_names[1] if len(factor_names) >= 2 else None

    fig, ax = plt.subplots(figsize=(9.5, 4.8))
    if f2 is None:
        levels = list(dict.fromkeys(clean[f1].astype(str)))[:16]
        xs = np.arange(len(levels))
        means = []
        for pos, lvl in enumerate(levels):
            vals = clean.loc[clean[f1].astype(str) == lvl, "_y"].to_numpy(dtype=float)
            if vals.size == 0:
                means.append(np.nan)
                continue
            ax.plot([pos, pos], [vals.min(), vals.max()], color=COLOR_FILL, linewidth=4.0, zorder=2)
            ax.scatter(np.full(min(vals.size, 100), pos), vals[:100], s=18, color=COLOR_MAIN, alpha=0.65, zorder=3)
            means.append(float(np.mean(vals)))
        ax.plot(xs, means, marker="D", markersize=6, color=COLOR_ACCENT, linewidth=1.6, zorder=4, label="组均值")
        ax.set_xticks(xs)
        ax.set_xticklabels(levels, rotation=20 if len(levels) > 6 else 0)
        ax.set_xlabel(f1)
        ax.set_title(f"多变量图（Multi-Vari）· {target_name}（按 {f1}）", fontsize=12)
    else:
        l1 = list(dict.fromkeys(clean[f1].astype(str)))[:10]
        l2 = list(dict.fromkeys(clean[f2].astype(str)))[:6]
        x_positions = np.arange(len(l1))
        offsets = np.linspace(-0.28, 0.28, len(l2)) if len(l2) > 1 else np.array([0.0])
        for j, lvl2 in enumerate(l2):
            color = _PALETTE[j % len(_PALETTE)]
            sub_means, sub_xs = [], []
            for i, lvl1 in enumerate(l1):
                vals = clean.loc[
                    (clean[f1].astype(str) == lvl1) & (clean[f2].astype(str) == lvl2), "_y"
                ].to_numpy(dtype=float)
                if vals.size == 0:
                    continue
                pos = x_positions[i] + offsets[j]
                ax.plot([pos, pos], [vals.min(), vals.max()], color=color, linewidth=2.5, alpha=0.45)
                sub_xs.append(pos)
                sub_means.append(float(np.mean(vals)))
            if sub_xs:
                ax.plot(sub_xs, sub_means, marker="o", markersize=5.5, color=color, linewidth=1.6, label=f"{f2}={lvl2}")
        ax.set_xticks(x_positions)
        ax.set_xticklabels(l1, rotation=20 if len(l1) > 6 else 0)
        ax.set_xlabel(f1)
        ax.set_title(f"多变量图（Multi-Vari）· {target_name}（{f1} × {f2}）", fontsize=12)

    grand = float(clean["_y"].mean())
    ax.axhline(grand, color="#7f8c8d", linestyle=":", linewidth=1.1, label=f"总均值 = {grand:.5g}")
    ax.set_ylabel(target_name)
    ax.legend(fontsize=8, loc="best")
    return _save(fig, out_path)


def screening_pareto_figure(ranking: list[dict], meta: dict, out_path) -> str:
    """多因子关键原因筛查排序图（按 -log10(P) 展示显著性强度与显著阈值线）。"""
    alpha = float(meta.get("alpha", 0.05))
    target_name = clean_label(meta.get("target_name", "Y"))
    threshold = float(-np.log10(max(alpha, 1e-12)))

    ordered = list(reversed(ranking[:15]))
    labels = [f"{clean_label(item['factor'])}（{item['method_short']}）" for item in ordered]
    scores = [float(-np.log10(max(float(item["p_value"]), 1e-15))) for item in ordered]
    has_fdr = len(ranking) >= 2 and all("p_fdr" in item for item in ordered)
    colors = []
    for item in ordered:
        p_raw = float(item["p_value"])
        p_q = float(item.get("p_fdr", p_raw))
        if p_q <= alpha:
            colors.append(COLOR_ACCENT)
        elif p_raw <= alpha:
            colors.append("#e67e22")
        else:
            colors.append(COLOR_MAIN)

    height = max(3.6, 0.42 * len(ordered) + 1.5)
    fig, ax = plt.subplots(figsize=(9.6, height))
    y_pos = np.arange(len(ordered), dtype=float)
    bars = ax.barh(y_pos, scores, color=colors, height=0.62)
    ax.axvline(threshold, color=COLOR_ACCENT, linestyle="--", linewidth=1.4, label=f"显著阈值 α={alpha} (-log10 P = {threshold:.2f})")
    for bar, item, score in zip(bars, ordered, scores):
        eff = item.get("effect_text") or ""
        p_txt = _fmt_p(item["p_value"])
        q_part = f" (q={_fmt_p(item['p_fdr'])})" if has_fdr else ""
        r_val = item.get("r")
        r_part = f"r={float(r_val):+.3f}  " if r_val is not None and np.isfinite(float(r_val)) else ""
        ax.text(
            score + 0.08,
            bar.get_y() + bar.get_height() / 2,
            f"{r_part}P={p_txt}{q_part}  {eff}".strip(),
            va="center",
            fontsize=8.2,
        )
    ax.set_yticks(y_pos)
    ax.set_yticklabels(labels)
    ax.set_xlim(0, max(max(scores, default=1.0), threshold) * 1.46 + 0.6)
    ax.set_xlabel("显著性强度  -log10(P)")
    ax.set_title(f"多因子关键原因筛查排序 · 目标：{target_name}", fontsize=12)
    ax.legend(fontsize=8, loc="lower right")
    ax.grid(axis="y", visible=False)
    return _save(fig, out_path)


wrap_module_figures(globals())
