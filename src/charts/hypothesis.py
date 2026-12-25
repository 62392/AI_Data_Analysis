# -*- coding: utf-8 -*-
"""假设检验图表：单/双/配对 t 检验、ANOVA、Mann-Whitney U、Kruskal-Wallis。"""
from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from scipy import stats

from .base import (
    COLOR_ACCENT,
    COLOR_FILL,
    COLOR_MAIN,
    _ci_pct,
    _fmt_p,
    _save,
    _subsample_indices,
    _values_array,
    wrap_module_figures,
)


def one_sample_t_figure(values, meta: dict, out_path) -> str:
    """单样本 t 检验：直方图 + 正态拟合 + 原假设均值 / 样本均值参考线。"""
    x = _values_array(values)
    mean = meta.get("mean", float(np.mean(x)))
    sd = meta.get("sd", float(np.std(x, ddof=1)) if x.size > 1 else 0.0)
    mu0 = meta.get("mu0", 0.0)
    name = meta.get("name", "数据")

    fig, ax = plt.subplots(figsize=(7.4, 4.8))
    ax.hist(x, bins="auto", density=True, color=COLOR_FILL, edgecolor="white", alpha=0.9)
    if sd > 0:
        grid = np.linspace(x.min() - 3.5 * sd, x.max() + 3.5 * sd, 200)
        ax.plot(grid, stats.norm.pdf(grid, mean, sd), color=COLOR_MAIN, linewidth=1.4,
                label="正态拟合")
    ax.axvline(mu0, color="#333333", linestyle="--", linewidth=1.4, label=f"μ0 = {mu0:g}")
    ax.axvline(mean, color=COLOR_ACCENT, linewidth=1.6, label=f"样本均值 = {mean:.6g}")

    lines = [f"n = {meta.get('n', x.size)}", f"t = {meta.get('t', 0):.4f}（df={meta.get('df', 0)}）"]
    lines.append(f"P = {_fmt_p(meta.get('p'))}")
    if meta.get("ci_low") is not None:
        lines.append(f"{_ci_pct(meta)} CI = [{meta['ci_low']:.4g}, {meta['ci_high']:.4g}]")
    ax.text(
        0.03, 0.97, "\n".join(lines), transform=ax.transAxes, va="top", fontsize=9,
        bbox=dict(boxstyle="round,pad=0.4", facecolor="white", edgecolor="#cccccc"),
    )
    ax.set_title(f"单样本 t 检验 · {name}", fontsize=12)
    ax.set_xlabel(name)
    ax.set_ylabel("密度")
    ax.legend(fontsize=8)
    return _save(fig, out_path)


def two_sample_t_figure(a, b, meta: dict, out_path) -> str:
    """双样本 t 检验：两组箱线图 + 散点 + 均值标记。"""
    a = _values_array(a)
    b = _values_array(b)
    name_a = meta.get("name_a", "组 A")
    name_b = meta.get("name_b", "组 B")

    fig, ax = plt.subplots(figsize=(7.4, 4.8))
    ax.boxplot(
        [a, b],
        tick_labels=[name_a, name_b],
        widths=0.45,
        patch_artist=True,
        boxprops=dict(facecolor=COLOR_FILL),
        medianprops=dict(color=COLOR_ACCENT, linewidth=1.4),
    )
    rng = np.random.default_rng(7)
    for position, data in ((1, a), (2, b)):
        idx = _subsample_indices(data.size, max_points=2000)
        sample = data[idx]
        jitter = rng.uniform(-0.12, 0.12, size=sample.size)
        ax.scatter(position + jitter, sample, s=20, color=COLOR_MAIN, alpha=0.75, zorder=3)
        ax.scatter(position, data.mean(), marker="D", s=46, color=COLOR_ACCENT,
                   zorder=4, label="均值" if position == 1 else None)

    lines = [
        f"n = {meta.get('n_a', a.size)} / {meta.get('n_b', b.size)}",
        f"均值 = {meta.get('mean_a', a.mean()):.6g} / {meta.get('mean_b', b.mean()):.6g}",
        f"差值 = {meta.get('diff', 0):.6g}",
        f"t = {meta.get('t', 0):.4f}（df={meta.get('df', 0):.2f}），P = {_fmt_p(meta.get('p'))}",
    ]
    ax.text(
        0.02, 0.97, "\n".join(lines), transform=ax.transAxes, va="top", fontsize=9,
        bbox=dict(boxstyle="round,pad=0.4", facecolor="white", edgecolor="#cccccc"),
    )
    ax.set_title(
        f"双样本 t 检验 · {name_a} vs {name_b}（α={meta.get('alpha', 0.05)}）",
        fontsize=12,
    )
    ax.set_ylabel("数值")
    ax.legend(fontsize=8)
    return _save(fig, out_path)


def paired_t_figures(before, after, meta: dict, chart_dir) -> list[str]:
    """配对 t 检验：拆分为 2 张独立图表（差值分布直方图、配对前后变化连线图）。"""
    before = _values_array(before)
    after = _values_array(after)
    diff = after - before
    name_before = meta.get("before_name", "前")
    name_after = meta.get("after_name", "后")
    n_val = meta.get("n", diff.size)
    p_str = _fmt_p(meta.get("p"))
    out_dir = Path(chart_dir)
    paths: list[str] = []

    # 1) 差值分布
    fig, ax = plt.subplots(figsize=(7.2, 4.6))
    ax.hist(diff, bins="auto", color=COLOR_FILL, edgecolor="white", alpha=0.9)
    ax.axvline(0, color="#333333", linestyle="--", linewidth=1.2, label="无变化 (0)")
    ax.axvline(diff.mean(), color=COLOR_ACCENT, linewidth=1.5, label=f"差值均值 = {diff.mean():.6g}")
    ax.set_title(f"配对差值分布（{name_after} - {name_before}，n={n_val}，P={p_str}）", fontsize=12)
    ax.set_xlabel("差值")
    ax.set_ylabel("频数")
    ax.legend(fontsize=8)
    paths.append(_save(fig, out_dir / "paired_t_diff_hist.png"))

    # 2) 配对前后变化
    fig, ax = plt.subplots(figsize=(6.8, 4.6))
    idx = _subsample_indices(before.size, max_points=1500)
    b_sub = before[idx]
    a_sub = after[idx]
    ax.plot(
        np.vstack([np.zeros(b_sub.size), np.ones(b_sub.size)]),
        np.vstack([b_sub, a_sub]),
        color="#9aa7b0",
        linewidth=0.9,
        alpha=0.7,
    )
    ax.scatter(np.zeros(b_sub.size), b_sub, s=20, color=COLOR_MAIN, zorder=3)
    ax.scatter(np.ones(a_sub.size), a_sub, s=20, color=COLOR_ACCENT, zorder=3)
    ax.set_xticks([0, 1])
    ax.set_xticklabels([name_before, name_after])
    ax.set_title(f"配对前后变化 · {name_before} → {name_after}（n={n_val}）", fontsize=12)
    ax.set_ylabel("数值")
    paths.append(_save(fig, out_dir / "paired_t_change.png"))

    return paths


def paired_t_figure(before, after, meta: dict, out_path) -> str:
    """兼容旧单图接口：返回差值分布图路径。"""
    return paired_t_figures(before, after, meta, Path(out_path).parent)[0]


def anova_figure(groups: dict, meta: dict, out_path) -> str:
    """单因素方差分析：各组箱线图 + 散点 + 均值标记。"""
    names = list(groups.keys())
    arrays = [_values_array(groups[name]) for name in names]

    fig, ax = plt.subplots(figsize=(max(7.0, 1.4 * len(names) + 3.0), 4.8))
    ax.boxplot(
        arrays,
        tick_labels=names,
        widths=0.5,
        patch_artist=True,
        boxprops=dict(facecolor=COLOR_FILL),
        medianprops=dict(color=COLOR_ACCENT, linewidth=1.4),
    )
    rng = np.random.default_rng(11)
    for position, data in enumerate(arrays, start=1):
        idx = _subsample_indices(data.size, max_points=2000)
        sample = data[idx]
        jitter = rng.uniform(-0.13, 0.13, size=sample.size)
        ax.scatter(position + jitter, sample, s=20, color=COLOR_MAIN, alpha=0.75, zorder=3)
        ax.scatter(position, data.mean(), marker="D", s=46, color=COLOR_ACCENT, zorder=4)

    lines = [
        f"组数 = {len(names)}，总 n = {meta.get('n_total', sum(a.size for a in arrays))}",
        f"F = {meta.get('f', 0):.4f}（df={meta.get('df1', 0)}/{meta.get('df2', 0)}），"
        f"P = {_fmt_p(meta.get('p'))}",
        f"η² = {meta.get('eta2', 0):.4f}",
    ]
    ax.text(
        0.02, 0.97, "\n".join(lines), transform=ax.transAxes, va="top", fontsize=9,
        bbox=dict(boxstyle="round,pad=0.4", facecolor="white", edgecolor="#cccccc"),
    )
    ax.set_title(
        f"单因素方差分析 · {meta.get('response_name', 'Y')} ~ {meta.get('factor_name', '分组')}",
        fontsize=12,
    )
    ax.set_ylabel(meta.get("response_name", "数值"))
    return _save(fig, out_path)


def mann_whitney_figure(a, b, meta: dict, out_path) -> str:
    """Mann-Whitney U 检验：两组箱线图 + 散点 + 中位数标记。"""
    a = _values_array(a)
    b = _values_array(b)
    name_a = meta.get("name_a", "组 A")
    name_b = meta.get("name_b", "组 B")

    fig, ax = plt.subplots(figsize=(7.4, 4.8))
    ax.boxplot(
        [a, b],
        tick_labels=[name_a, name_b],
        widths=0.45,
        patch_artist=True,
        boxprops=dict(facecolor=COLOR_FILL),
        medianprops=dict(color=COLOR_ACCENT, linewidth=1.6),
    )
    rng = np.random.default_rng(17)
    for position, data in ((1, a), (2, b)):
        idx = _subsample_indices(data.size, max_points=2000)
        sample = data[idx]
        jitter = rng.uniform(-0.12, 0.12, size=sample.size)
        ax.scatter(position + jitter, sample, s=20, color=COLOR_MAIN, alpha=0.75, zorder=3)

    lines = [
        f"n = {meta.get('n_a', a.size)} / {meta.get('n_b', b.size)}",
        f"中位数 = {meta.get('median_a', float(np.median(a))):.6g} / {meta.get('median_b', float(np.median(b))):.6g}",
        f"U = {meta.get('u', 0):.4g}，P = {_fmt_p(meta.get('p'))}",
        f"秩双列相关 r = {meta.get('effect_r', 0):.4f}",
    ]
    ax.text(
        0.02, 0.97, "\n".join(lines), transform=ax.transAxes, va="top", fontsize=9,
        bbox=dict(boxstyle="round,pad=0.4", facecolor="white", edgecolor="#cccccc"),
    )
    ax.set_title(
        f"Mann-Whitney U 检验 · {name_a} vs {name_b}（α={meta.get('alpha', 0.05)}）",
        fontsize=12,
    )
    ax.set_ylabel("数值")
    return _save(fig, out_path)


def kruskal_figure(groups: dict, meta: dict, out_path) -> str:
    """Kruskal-Wallis 检验：各组箱线图 + 散点（突出中位数与分布差异）。"""
    names = list(groups.keys())
    arrays = [_values_array(groups[name]) for name in names]

    fig, ax = plt.subplots(figsize=(max(7.0, 1.4 * len(names) + 3.0), 4.8))
    ax.boxplot(
        arrays,
        tick_labels=names,
        widths=0.5,
        patch_artist=True,
        boxprops=dict(facecolor=COLOR_FILL),
        medianprops=dict(color=COLOR_ACCENT, linewidth=1.6),
    )
    rng = np.random.default_rng(19)
    for position, data in enumerate(arrays, start=1):
        idx = _subsample_indices(data.size, max_points=2000)
        sample = data[idx]
        jitter = rng.uniform(-0.13, 0.13, size=sample.size)
        ax.scatter(position + jitter, sample, s=20, color=COLOR_MAIN, alpha=0.75, zorder=3)

    lines = [
        f"组数 = {len(names)}，总 n = {meta.get('n_total', sum(a.size for a in arrays))}",
        f"H = {meta.get('h', 0):.4f}（df={meta.get('df', len(names) - 1)}），P = {_fmt_p(meta.get('p'))}",
        f"效应量 ε² = {meta.get('epsilon2', 0):.4f}",
    ]
    ax.text(
        0.02, 0.97, "\n".join(lines), transform=ax.transAxes, va="top", fontsize=9,
        bbox=dict(boxstyle="round,pad=0.4", facecolor="white", edgecolor="#cccccc"),
    )
    ax.set_title(
        f"Kruskal-Wallis 检验 · {meta.get('response_name', 'Y')} ~ {meta.get('factor_name', '分组')}",
        fontsize=12,
    )
    ax.set_ylabel(meta.get("response_name", "数值"))
    return _save(fig, out_path)


wrap_module_figures(globals())
