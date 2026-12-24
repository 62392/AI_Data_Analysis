# -*- coding: utf-8 -*-
"""图表模块：所有分析配图统一在这里生成（matplotlib，无 GUI 依赖）。

约定
----
- 统一使用 Microsoft YaHei，中文标签不会变成方块；
- 每张图都带标题（含样本量/关键统计量），方便直接进报告；
- 只负责"画 + 存"，不参与统计计算，避免图表逻辑影响分析结果。
"""
from __future__ import annotations

import functools
import logging
import threading
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib import ticker as mticker  # noqa: E402
from scipy import stats  # noqa: E402

from config.settings import CHART_DPI, FONT_FAMILY  # noqa: E402
from .common import clean_label  # noqa: E402

log = logging.getLogger(__name__)

plt.rcParams["font.sans-serif"] = [FONT_FAMILY, "SimHei", "Arial Unicode MS"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["figure.facecolor"] = "white"
plt.rcParams["axes.facecolor"] = "white"
plt.rcParams["axes.grid"] = True
plt.rcParams["grid.alpha"] = 0.25
plt.rcParams["grid.linestyle"] = ":"

COLOR_MAIN = "#2f6f9f"
COLOR_ACCENT = "#c0392b"
COLOR_FILL = "#a9c8dd"

# 串行化 matplotlib pyplot 全局状态访问，确保多线程后台出图（Qt / MCP）安全无竞争
_PLOT_LOCK = threading.RLock()


def _save(fig, out_path, *, tight_rect=None) -> str:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if tight_rect is not None:
            fig.tight_layout(rect=tight_rect)
        else:
            fig.tight_layout()
        fig.savefig(out_path, dpi=CHART_DPI, bbox_inches="tight")
    finally:
        plt.close(fig)
    return str(out_path)


def _values_array(values) -> np.ndarray:
    return np.asarray([float(v) for v in values], dtype=float)


def _ci_pct(meta: dict) -> str:
    alpha = float(meta.get("alpha", 0.05))
    return f"{(1.0 - alpha) * 100:g}%"


def _subsample_indices(n: int, max_points: int = 3000) -> np.ndarray:
    """对超大规模散点/连线做等步长抽样，避免 matplotlib 渲染卡顿。"""
    if n <= max_points:
        return np.arange(n)
    return np.linspace(0, n - 1, max_points, dtype=int)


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


def _fmt_p(p) -> str:
    try:
        value = float(p)
    except (TypeError, ValueError):
        return str(p)
    if value < 0.001:
        return "<0.001"
    return f"{value:.4f}"


def correlation_figure(x, y, meta: dict, out_path) -> str:
    """相关性散点图：散点 + 线性拟合 + 相关系数标注。"""
    x = _values_array(x)
    y = _values_array(y)
    fig, ax = plt.subplots(figsize=(7.0, 5.0))

    idx = _subsample_indices(x.size, max_points=5000)
    ax.scatter(x[idx], y[idx], s=34, color=COLOR_MAIN, alpha=0.85, edgecolor="white", linewidth=0.5)

    if x.size >= 2 and np.ptp(x) > 0:
        slope, intercept = np.polyfit(x, y, 1)
        grid = np.linspace(x.min(), x.max(), 100)
        ax.plot(
            grid,
            slope * grid + intercept,
            color=COLOR_ACCENT,
            linewidth=1.6,
            label="线性拟合",
        )
        ax.legend(fontsize=8, loc="best")

    x_name = meta.get("x_name", "X")
    y_name = meta.get("y_name", "Y")
    lines = [f"n = {meta.get('n', x.size)}"]
    if meta.get("pearson_r") is not None:
        lines.append(
            f"Pearson r = {meta['pearson_r']:.4f}（P = {_fmt_p(meta.get('pearson_p'))}）"
        )
    if meta.get("spearman_rho") is not None:
        lines.append(
            f"Spearman ρ = {meta['spearman_rho']:.4f}（P = {_fmt_p(meta.get('spearman_p'))}）"
        )
    ax.text(
        0.03,
        0.97,
        "\n".join(lines),
        transform=ax.transAxes,
        va="top",
        fontsize=9,
        bbox=dict(boxstyle="round,pad=0.4", facecolor="white", edgecolor="#cccccc"),
    )

    ax.set_title(f"相关性分析 · {x_name} vs {y_name}", fontsize=12)
    ax.set_xlabel(x_name)
    ax.set_ylabel(y_name)
    return _save(fig, out_path)


def regression_figures(x, y, fitted, ci_lower, ci_upper, residual, meta: dict, chart_dir) -> list[str]:
    """线性回归：拆分为 3 张独立图表（拟合线+置信带、残差图、残差 Q-Q 图）。"""
    x = _values_array(x)
    y = _values_array(y)
    fitted = _values_array(fitted)
    residual = _values_array(residual)
    ci_lower = _values_array(ci_lower)
    ci_upper = _values_array(ci_upper)
    order = np.argsort(x)
    idx = _subsample_indices(x.size, max_points=5000)

    x_name = meta.get("x_name", "X")
    y_name = meta.get("y_name", "Y")
    n_val = meta.get("n", x.size)
    r2_val = meta.get("r2", 0.0)
    out_dir = Path(chart_dir)
    paths: list[str] = []

    # 1) 散点 + 拟合线 + 置信带
    fig, ax = plt.subplots(figsize=(7.6, 4.8))
    ax.scatter(x[idx], y[idx], s=30, color=COLOR_MAIN, alpha=0.85, edgecolor="white", linewidth=0.5)
    ax.plot(x[order], fitted[order], color=COLOR_ACCENT, linewidth=1.6, label="拟合线")
    ax.fill_between(
        x[order],
        ci_lower[order],
        ci_upper[order],
        color=COLOR_ACCENT,
        alpha=0.15,
        label=f"{_ci_pct(meta)} 置信带",
    )
    ax.set_title(f"线性回归拟合 · {y_name} ~ {x_name}（n={n_val}，R²={r2_val:.4f}）", fontsize=12)
    ax.set_xlabel(x_name)
    ax.set_ylabel(y_name)
    ax.legend(fontsize=8)
    paths.append(_save(fig, out_dir / "regression_fit.png"))

    # 2) 残差 vs 拟合值
    fig, ax = plt.subplots(figsize=(7.2, 4.6))
    ax.scatter(fitted[idx], residual[idx], s=26, color=COLOR_MAIN, alpha=0.85)
    ax.axhline(0, color=COLOR_ACCENT, linestyle="--", linewidth=1.2)
    ax.set_title(f"残差 vs 拟合值 · {y_name} ~ {x_name}", fontsize=12)
    ax.set_xlabel("拟合值")
    ax.set_ylabel("残差")
    paths.append(_save(fig, out_dir / "regression_residual.png"))

    # 3) 残差正态 Q-Q 图
    fig, ax = plt.subplots(figsize=(6.4, 4.8))
    try:
        (osm, osr), (slope, intercept, _r) = stats.probplot(residual, dist="norm")
        q_idx = _subsample_indices(len(osm), max_points=4000)
        ax.scatter(osm[q_idx], osr[q_idx], s=24, color=COLOR_MAIN, zorder=3)
        ax.plot(osm, slope * osm + intercept, color=COLOR_ACCENT, linewidth=1.3)
    except Exception as exc:  # noqa: BLE001
        log.warning("残差 Q-Q 图绘制失败：%s", exc)
        ax.text(0.5, 0.5, "Q-Q 图不可用", ha="center", va="center", transform=ax.transAxes)
    ax.set_title(f"残差正态 Q-Q 图 · {y_name} ~ {x_name}", fontsize=12)
    ax.set_xlabel("理论分位数")
    ax.set_ylabel("残差分位数")
    paths.append(_save(fig, out_dir / "regression_qq.png"))

    return paths


def regression_figure(x, y, fitted, ci_lower, ci_upper, residual, meta: dict, out_path) -> str:
    """兼容旧单图接口：返回回归拟合图路径。"""
    return regression_figures(x, y, fitted, ci_lower, ci_upper, residual, meta, Path(out_path).parent)[0]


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


def capability_figures(values, meta: dict, chart_dir) -> list[str]:
    """过程能力分析：拆分为 2 张独立图表（分布与规格限图、能力指数条形图）。"""
    x = _values_array(values)
    lsl = meta.get("lsl")
    usl = meta.get("usl")
    target = meta.get("target")
    mean = meta.get("mean", float(np.mean(x)))
    sd_within = meta.get("sd_within")
    sd_overall = meta.get("sd_overall")
    column = meta.get("column", "C1")
    out_dir = Path(chart_dir)
    paths: list[str] = []

    # 1) 分布与规格限
    fig, ax = plt.subplots(figsize=(8.2, 4.8))
    ax.hist(x, bins="auto", density=True, color=COLOR_FILL, edgecolor="white", alpha=0.9)
    if sd_overall and sd_overall > 0:
        grid = np.linspace(
            min(x.min(), lsl if lsl is not None else x.min()),
            max(x.max(), usl if usl is not None else x.max()),
            300,
        )
        ax.plot(grid, stats.norm.pdf(grid, mean, sd_overall), color="#e67e22", linewidth=1.5, label="整体分布（Pp/Ppk）")
        if sd_within and sd_within > 0:
            ax.plot(grid, stats.norm.pdf(grid, mean, sd_within), color=COLOR_MAIN, linewidth=1.5, linestyle="--", label="组内分布（Cp/Cpk）")
    if lsl is not None:
        ax.axvline(lsl, color=COLOR_ACCENT, linestyle="--", linewidth=1.5, label=f"LSL = {lsl:g}")
    if usl is not None:
        ax.axvline(usl, color=COLOR_ACCENT, linestyle="--", linewidth=1.5, label=f"USL = {usl:g}")
    if target is not None:
        ax.axvline(target, color="#27ae60", linestyle=":", linewidth=1.5, label=f"目标 = {target:g}")
    ax.axvline(mean, color="#555555", linestyle=":", linewidth=1.1, label=f"均值 = {mean:.6g}")
    ax.set_title(f"过程能力分布与规格限 · {column}（n={x.size}）", fontsize=12)
    ax.set_xlabel(column)
    ax.set_ylabel("密度")
    ax.legend(fontsize=8, loc="best")
    paths.append(_save(fig, out_dir / "capability_distribution.png"))

    # 2) 能力指数条形图
    labels = []
    values_bar = []
    for key, label in (("CP", "Cp"), ("CPK", "Cpk"), ("PP", "Pp"), ("PPK", "Ppk")):
        value = meta.get(key.lower())
        if value is not None:
            labels.append(label)
            values_bar.append(float(value))
    if meta.get("cpm") is not None:
        labels.append("Cpm")
        values_bar.append(float(meta["cpm"]))
    if labels:
        fig, ax = plt.subplots(figsize=(6.8, 4.2))
        colors = [COLOR_MAIN if value >= 1.33 else ("#e67e22" if value >= 1.0 else COLOR_ACCENT) for value in values_bar]
        ax.barh(labels, values_bar, color=colors, height=0.55)
        for position, value in enumerate(values_bar):
            ax.text(value + 0.02, position, f"{value:.3f}", va="center", fontsize=9)
        ax.axvline(1.0, color="#7f8c8d", linestyle=":", linewidth=1.1, label="1.00")
        ax.axvline(1.33, color="#7f8c8d", linestyle="--", linewidth=1.1, label="1.33")
        ax.set_xlim(0, max(max(values_bar) * 1.25, 1.6))
        ax.set_title(f"过程能力指数 · {column}（参考线 1.00 / 1.33）", fontsize=12)
        ax.set_xlabel("指数值")
        ax.grid(axis="y", visible=False)
        paths.append(_save(fig, out_dir / "capability_indices.png"))

    return paths


def capability_figure(values, meta: dict, out_path) -> str:
    """兼容旧单图接口：返回能力分布图路径。"""
    return capability_figures(values, meta, Path(out_path).parent)[0]


def control_chart_figures(data: dict, meta: dict, chart_dir) -> list[str]:
    """控制图：拆分为 2 张独立图表（Xbar / I 图 + R / MR 图）。"""
    points = data.get("points", [])
    center = data.get("center", [None, None])
    limits = data.get("limits", [None, None, None, None])
    chart_type = data.get("chart", "Xbar-R")
    column = meta.get("column", "C1")
    subgroup = data.get("subgroup", 1)
    violations = data.get("violations") or {}
    out_dir = Path(chart_dir)

    series_1 = [row[0] for row in points]
    series_2 = [row[1] if len(row) > 1 else None for row in points]
    index = np.arange(1, len(points) + 1)

    def _draw_single(series, cl, lcl, ucl, title, xlabel, ylabel, rule_map, filename) -> str:
        fig, ax = plt.subplots(figsize=(10.2, 4.4))
        valid = [(i, value) for i, value in zip(index, series) if value is not None]
        xs = [item[0] for item in valid]
        ys = [item[1] for item in valid]
        ax.plot(xs, ys, color=COLOR_MAIN, linewidth=1.1, marker="o" if len(xs) <= 300 else None, markersize=4)
        ax.axhline(cl, color="#27ae60", linewidth=1.2, label=f"CL = {cl:.6g}")
        ax.axhline(ucl, color=COLOR_ACCENT, linestyle="--", linewidth=1.2, label=f"UCL = {ucl:.6g}")
        ax.axhline(lcl, color=COLOR_ACCENT, linestyle="--", linewidth=1.2, label=f"LCL = {lcl:.6g}")

        out_mask = [(x, y) for x, y in zip(xs, ys) if y > ucl or y < lcl]
        if out_mask:
            ax.scatter(
                [item[0] for item in out_mask],
                [item[1] for item in out_mask],
                color=COLOR_ACCENT,
                s=55,
                zorder=4,
                label="超限点（规则1）",
            )

        extra = {}
        for rule, positions in (rule_map or {}).items():
            if rule == 1:
                continue
            for position in positions:
                if 1 <= position <= len(series) and series[position - 1] is not None:
                    extra.setdefault(position, []).append(rule)
        if extra:
            positions = sorted(extra)
            values = [series[position - 1] for position in positions]
            ax.scatter(positions, values, marker="^", s=60, color="#e67e22", zorder=5, label="其他判异点（规则2-8）")

        ax.set_title(title, fontsize=12)
        ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel)
        ax.xaxis.set_major_locator(mticker.MaxNLocator(integer=True))
        ax.legend(fontsize=8, loc="best")
        return _save(fig, out_dir / filename)

    xlabel = "子组序号" if chart_type == "Xbar-R" else "观测序号"
    if chart_type == "Xbar-R":
        top_file, bottom_file = "xbar_chart.png", "r_chart.png"
        top_title = f"Xbar 控制图（子组均值，n={subgroup}）· {column}"
        bottom_title = f"R 控制图（子组极差，n={subgroup}）· {column}"
    else:
        top_file, bottom_file = "i_chart.png", "mr_chart.png"
        top_title = f"I 控制图（单值）· {column}"
        bottom_title = f"MR 控制图（移动极差）· {column}"

    return [
        _draw_single(series_1, center[0], limits[0], limits[1], top_title, xlabel, "数值", violations.get("top") or {}, top_file),
        _draw_single(series_2, center[1], limits[2], limits[3], bottom_title, xlabel, "极差", violations.get("bottom") or {}, bottom_file),
    ]


def control_chart_figure(data: dict, meta: dict, out_path) -> str:
    """兼容旧单图接口：返回主控制图路径。"""
    return control_chart_figures(data, meta, Path(out_path).parent)[0]


def gage_rr_figures(
    measurements_by_operator: dict,
    means_by_part: dict,
    components: dict,
    meta: dict,
    chart_dir,
) -> list[str]:
    """Gage R&R：拆分为 3 张独立图表（方差分量贡献率、按操作员分布、各部件均值）。"""
    out_dir = Path(chart_dir)
    col = meta.get("column", "测量值")
    pct_grr = meta.get("pct_grr", 0)
    ndc = meta.get("ndc", "—")
    paths: list[str] = []

    # 1) 方差分量贡献率
    fig, ax = plt.subplots(figsize=(6.8, 4.5))
    labels = ["重复性", "再现性", "部件间"]
    values = [
        components.get("repeatability", 0.0),
        components.get("reproducibility", 0.0),
        components.get("part_to_part", 0.0),
    ]
    colors = [
        "#27ae60" if label == "部件间" else ("#27ae60" if value < 10 else ("#e67e22" if value <= 30 else "#c0392b"))
        for label, value in zip(labels, values)
    ]
    bars = ax.bar(labels, values, color=colors, width=0.52)
    for bar, value in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, value, f"{value:.2f}%", ha="center", va="bottom", fontsize=9)
    ax.set_title(f"Gage R&R 方差分量贡献率 · {col}（%GRR={pct_grr:.2f}%，NDC={ndc}）", fontsize=11.5)
    ax.set_ylabel("%贡献")
    ax.grid(axis="x", visible=False)
    paths.append(_save(fig, out_dir / "gage_rr_components.png"))

    # 2) 按操作员的测量值分布
    fig, ax = plt.subplots(figsize=(7.0, 4.5))
    operator_labels = list(measurements_by_operator)
    data = [_values_array(measurements_by_operator[label]) for label in operator_labels]
    ax.boxplot(
        data,
        tick_labels=operator_labels,
        widths=0.48,
        patch_artist=True,
        boxprops=dict(facecolor=COLOR_FILL),
        medianprops=dict(color=COLOR_ACCENT, linewidth=1.4),
    )
    rng = np.random.default_rng(5)
    for position, values_array in enumerate(data, start=1):
        jitter = rng.uniform(-0.12, 0.12, size=values_array.size)
        ax.scatter(position + jitter, values_array, s=18, color=COLOR_MAIN, alpha=0.72, zorder=3)
    ax.set_title(f"Gage R&R 按操作员的测量值 · {col}", fontsize=12)
    ax.set_xlabel("操作员")
    ax.set_ylabel("测量值")
    ax.grid(axis="x", visible=False)
    paths.append(_save(fig, out_dir / "gage_rr_by_operator.png"))

    # 3) 各部件均值折线（按操作员）
    fig, ax = plt.subplots(figsize=(8.0, 4.5))
    for operator, means in means_by_part.items():
        xs = sorted(means)
        ax.plot(xs, [means[x] for x in xs], marker="o", markersize=4, linewidth=1.3, label=str(operator))
    ax.set_title(f"Gage R&R 各部件均值（按操作员）· {col}", fontsize=12)
    ax.set_xlabel("部件")
    ax.set_ylabel("平均测量值")
    ax.xaxis.set_major_locator(mticker.MaxNLocator(integer=True))
    ax.legend(fontsize=8, title="操作员")
    paths.append(_save(fig, out_dir / "gage_rr_by_part.png"))

    return paths


def gage_rr_figure(
    measurements_by_operator: dict,
    means_by_part: dict,
    components: dict,
    meta: dict,
    out_path,
) -> str:
    """兼容旧单图接口：返回方差分量贡献率图路径。"""
    return gage_rr_figures(
        measurements_by_operator, means_by_part, components, meta, Path(out_path).parent
    )[0]


def _level_tick(level: float) -> str:
    if level < 0:
        return "低 (-1)"
    if level > 0:
        return "高 (+1)"
    return "中心 (0)"


def doe_pareto_figure(items, threshold: float, meta: dict, out_path) -> str:
    """效应 Pareto 图：按绝对值排序的条形图 + 显著性参考线。

    ``items`` 为 ``[(项, 效应或 |t|), ...]``；超过 ``threshold`` 的项标红。
    """
    points = sorted(items, key=lambda item: item[1])
    labels = [str(label) for label, _ in points]
    values = [float(value) for _, value in points]
    colors = [COLOR_ACCENT if value >= threshold else COLOR_MAIN for value in values]
    height = max(3.2, 0.36 * len(points) + 1.4)
    fig, ax = plt.subplots(figsize=(9, height))
    bars = ax.barh(labels, values, color=colors, height=0.62)
    ax.axvline(
        threshold,
        color=COLOR_ACCENT,
        linestyle="--",
        linewidth=1.4,
        label=meta.get("threshold_label", "显著性界限"),
    )
    for bar, value in zip(bars, values):
        ax.text(
            value,
            bar.get_y() + bar.get_height() / 2,
            f" {value:.3g}",
            va="center",
            fontsize=8,
        )
    ax.set_xlabel(meta.get("x_label", "标准化效应"))
    ax.set_ylabel("模型项")
    ax.set_title(
        f"{meta.get('title', '效应 Pareto 图')} · {meta.get('response_name', '响应')}",
        fontsize=12,
    )
    ax.legend(loc="lower right", fontsize=8)
    ax.grid(axis="y", visible=False)
    return _save(fig, out_path)


def doe_main_effects_figure(levels: dict, meta: dict, out_path) -> str:
    """主效应图：每个因子一格，显示 -1/0/+1 水平上的响应均值。"""
    names = list(levels)
    count = len(names)
    cols = min(3, count)
    rows = (count + cols - 1) // cols
    fig, axes = plt.subplots(
        rows, cols, figsize=(4.2 * cols, 3.1 * rows), squeeze=False
    )
    for ax, name in zip(axes.flat, names):
        points = sorted(levels[name].items())
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        ax.plot(xs, ys, marker="o", markersize=6, color=COLOR_MAIN, linewidth=1.8)
        ax.set_xticks(xs)
        ax.set_xticklabels([_level_tick(level) for level in xs])
        ax.set_title(str(name), fontsize=11)
        ax.set_xlabel("编码水平")
        ax.set_ylabel(meta.get("response_name", "响应"))
        grand_mean = meta.get("grand_mean")
        if grand_mean is not None:
            ax.axhline(grand_mean, color="#888888", linestyle=":", linewidth=1)
    for ax in list(axes.flat)[count:]:
        ax.set_visible(False)
    fig.suptitle(
        f"{meta.get('title', '主效应图')} · {meta.get('response_name', '响应')}",
        fontsize=12,
    )
    return _save(fig, out_path)


def doe_interactions_figure(interactions: dict, meta: dict, out_path) -> str:
    """交互作用图：每个因子对一个子图，两条线分别是另一因子的低/高水平。"""
    names = list(interactions)
    count = len(names)
    cols = min(2, count)
    rows = (count + cols - 1) // cols
    fig, axes = plt.subplots(
        rows, cols, figsize=(5.2 * cols, 3.6 * rows), squeeze=False
    )
    line_colors = [COLOR_MAIN, COLOR_ACCENT]
    for ax, name in zip(axes.flat, names):
        data = interactions[name]
        b_levels = sorted({b for (_, b) in data})
        for color, b_level in zip(line_colors, b_levels):
            points = sorted(
                (a, value) for (a, b), value in data.items() if b == b_level
            )
            if not points:
                continue
            ax.plot(
                [point[0] for point in points],
                [point[1] for point in points],
                marker="o",
                markersize=5,
                linewidth=1.6,
                color=color,
                label=f"另一因子 {_level_tick(b_level)}",
            )
        ax.set_xticks([-1.0, 1.0])
        ax.set_xticklabels(["低 (-1)", "高 (+1)"])
        ax.set_title(str(name), fontsize=11)
        ax.set_xlabel("第一个因子的编码水平")
        ax.set_ylabel(meta.get("response_name", "响应"))
        ax.legend(fontsize=8)
    for ax in list(axes.flat)[count:]:
        ax.set_visible(False)
    fig.suptitle(
        f"{meta.get('title', '交互作用图')} · {meta.get('response_name', '响应')}",
        fontsize=12,
    )
    return _save(fig, out_path)


# ---------------------------------------------------------------------------
# 自由组合探索图表（不与单一统计检验绑死）
# ---------------------------------------------------------------------------
_PALETTE = [
    "#2f6f9f",
    "#c0392b",
    "#27ae60",
    "#e67e22",
    "#8e44ad",
    "#16a085",
    "#d35400",
    "#2c3e50",
]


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


def grouped_scatter_figure(x, y, group, meta: dict, out_path) -> str:
    """支持按分类列着色的散点 + 线性拟合图。"""
    x = _values_array(x)
    y = _values_array(y)
    x_name = meta.get("x_name", "X")
    y_name = meta.get("y_name", "Y")
    group_name = meta.get("group_name")

    fig, ax = plt.subplots(figsize=(7.8, 5.0))
    if group is None:
        idx = _subsample_indices(x.size, max_points=5000)
        ax.scatter(x[idx], y[idx], s=32, color=COLOR_MAIN, alpha=0.82, edgecolor="white", linewidth=0.4)
        if x.size >= 2 and np.ptp(x) > 0:
            slope, intercept = np.polyfit(x, y, 1)
            grid = np.linspace(x.min(), x.max(), 100)
            ax.plot(grid, slope * grid + intercept, color=COLOR_ACCENT, linewidth=1.6, label="线性拟合")
            ax.legend(fontsize=8)
        title = f"散点拟合图 · {x_name} vs {y_name}（n={x.size}）"
    else:
        labels = np.array([str(v) for v in group], dtype=object)
        unique_groups = list(dict.fromkeys(labels))[:8]
        for i, label in enumerate(unique_groups):
            mask = labels == label
            gx, gy = x[mask], y[mask]
            color = _PALETTE[i % len(_PALETTE)]
            idx = _subsample_indices(gx.size, max_points=1500)
            ax.scatter(gx[idx], gy[idx], s=30, color=color, alpha=0.8, label=f"{label} (n={gx.size})")
            if gx.size >= 3 and np.ptp(gx) > 0:
                slope, intercept = np.polyfit(gx, gy, 1)
                grid = np.linspace(gx.min(), gx.max(), 60)
                ax.plot(grid, slope * grid + intercept, color=color, linewidth=1.3, linestyle="--")
        ax.legend(fontsize=8, title=group_name or "分组")
        title = f"分组散点拟合图 · {x_name} vs {y_name}（按 {group_name or '分组'}）"

    ax.set_title(title, fontsize=12)
    ax.set_xlabel(x_name)
    ax.set_ylabel(y_name)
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


def correlation_heatmap_figure(corr_df, meta: dict, out_path) -> str:
    """多数值变量 Pearson 相关性矩阵热力图。"""
    labels = [clean_label(col) for col in corr_df.columns]
    matrix = corr_df.to_numpy(dtype=float)
    size = len(labels)
    fig_w = max(6.2, 0.85 * size + 2.2)
    fig_h = max(5.0, 0.72 * size + 1.8)
    fig, ax = plt.subplots(figsize=(fig_w, fig_h))
    im = ax.imshow(matrix, cmap="RdBu_r", vmin=-1.0, vmax=1.0, aspect="auto")
    ax.set_xticks(np.arange(size))
    ax.set_yticks(np.arange(size))
    ax.set_xticklabels(labels, rotation=30, ha="right", fontsize=9)
    ax.set_yticklabels(labels, fontsize=9)
    for i in range(size):
        for j in range(size):
            val = matrix[i, j]
            if np.isfinite(val):
                txt_color = "white" if abs(val) > 0.55 else "#1E293B"
                ax.text(j, i, f"{val:.2f}", ha="center", va="center", color=txt_color, fontsize=8.5)
    fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04, label="Pearson r")
    ax.set_title(meta.get("title", "数值变量相关性热力图"), fontsize=12)
    ax.grid(False)
    return _save(fig, out_path)


def corr_r_p_bar_figure(items: list[dict], meta: dict, out_path) -> str:
    """各因素与目标变量 Y 的相关系数 r 与 P 值双向分组条形图（适合汇报 PPT）。

    Parameters
    ----------
    items : list[dict]
        每项包含 ``factor`` (str), ``r`` (float), ``p_value`` (float), ``n`` (int)。
        默认按 ``|r|`` 从大到小排列。
    """
    alpha = float(meta.get("alpha", 0.05))
    target_name = clean_label(meta.get("target_name", "Y"))
    valid_items = [
        item for item in items
        if np.isfinite(float(item.get("r", np.nan))) and np.isfinite(float(item.get("p_value", np.nan)))
    ]
    if not valid_items:
        raise ValueError("没有可绘制的相关系数与 P 值数据")

    # 按 |r| 从大到小排序（图上自上而下显示最强 → 最弱）
    sorted_items = sorted(valid_items, key=lambda it: (-abs(float(it["r"])), float(it["p_value"])))
    ordered = list(reversed(sorted_items[:20]))

    labels = [clean_label(it["factor"]) for it in ordered]
    r_vals = np.array([float(it["r"]) for it in ordered], dtype=float)
    p_vals = np.clip(np.array([float(it["p_value"]) for it in ordered], dtype=float), 0.0, 1.0)
    ns = [int(it["n"]) for it in ordered if it.get("n") is not None]
    if ns:
        n_min, n_max = min(ns), max(ns)
        n_tag = f"n={n_min}" if n_min == n_max else f"n={n_min}~{n_max}"
    else:
        n_tag = ""

    y = np.arange(len(ordered), dtype=float)
    bar_h = 0.34
    height = max(4.2, 0.48 * len(ordered) + 1.8)
    fig, ax = plt.subplots(figsize=(9.6, height))

    color_r = "#b81d24"
    color_p = "#f0b400"

    ax.barh(y + bar_h / 2, r_vals, height=bar_h, color=color_r, label="r（相关系数）", zorder=3)
    ax.barh(y - bar_h / 2, p_vals, height=bar_h, color=color_p, label="P 值（0–1，越短越显著）", zorder=3)
    ax.axvline(0.0, color="#475569", linewidth=1.0, zorder=4)

    min_r = float(np.min(r_vals))
    max_pos = float(max(np.max(r_vals), np.max(p_vals), 0.2))
    x_min = min(-0.12, min_r - 0.16)
    x_max = max(1.05, max_pos + 0.16)
    # 适当对齐到 0.2 刻度，视觉更工整
    x_min = float(np.floor(x_min * 5.0) / 5.0)
    x_max = float(np.ceil(x_max * 5.0) / 5.0)
    x_min = max(x_min, -1.2)
    x_max = min(x_max, 1.25)
    pad = (x_max - x_min) * 0.012

    for yi, rv, pv in zip(y, r_vals, p_vals):
        if rv >= 0:
            ax.text(rv + pad, yi + bar_h / 2, f"{rv:.4f}", va="center", ha="left", fontsize=8.3, color="#1e293b")
        else:
            ax.text(rv - pad, yi + bar_h / 2, f"{rv:.4f}", va="center", ha="right", fontsize=8.3, color="#1e293b")
        p_txt = "0.000" if pv < 0.001 else f"{pv:.3f}"
        ax.text(pv + pad, yi - bar_h / 2, p_txt, va="center", ha="left", fontsize=8.0, color="#6b4f00")

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=9.5)
    ax.set_xlim(x_min, x_max)
    ax.xaxis.set_major_locator(mticker.MultipleLocator(0.2))
    ax.set_xlabel("相关系数 r / P 值", fontsize=9.5)
    title_suffix = f"（{n_tag}）" if n_tag else ""
    fig.suptitle(
        f"各因素与 {target_name} 的相关系数及 P 值{title_suffix}",
        fontsize=12.5,
        fontweight="bold",
        y=0.985,
    )
    ax.legend(
        loc="lower center",
        bbox_to_anchor=(0.5, 1.01),
        ncol=2,
        frameon=False,
        fontsize=8.8,
    )
    ax.grid(axis="x", linestyle="-", alpha=0.22, color="#94a3b8", zorder=0)
    ax.grid(axis="y", visible=False)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)

    fig.text(
        0.5,
        0.008,
        f"注：P 值为双侧检验，P < 0.001 显示为 0.000；黄色条越短越显著（P < {alpha:g} 为显著）。",
        ha="center",
        va="bottom",
        fontsize=8.0,
        color="#64748b",
    )
    return _save(fig, out_path, tight_rect=(0.0, 0.035, 1.0, 0.945))


def screening_pareto_figure(ranking: list[dict], meta: dict, out_path) -> str:
    """多因子关键原因筛查排序图（按 -log10(P) 展示显著性强度与显著阈值线）。"""
    alpha = float(meta.get("alpha", 0.05))
    target_name = clean_label(meta.get("target_name", "Y"))
    threshold = float(-np.log10(max(alpha, 1e-12)))

    ordered = list(reversed(ranking[:15]))
    labels = [f"{clean_label(item['factor'])}（{item['method_short']}）" for item in ordered]
    scores = [float(-np.log10(max(float(item["p_value"]), 1e-15))) for item in ordered]
    colors = [COLOR_ACCENT if float(item["p_value"]) <= alpha else COLOR_MAIN for item in ordered]

    height = max(3.6, 0.42 * len(ordered) + 1.5)
    fig, ax = plt.subplots(figsize=(9.6, height))
    y_pos = np.arange(len(ordered), dtype=float)
    bars = ax.barh(y_pos, scores, color=colors, height=0.62)
    ax.axvline(threshold, color=COLOR_ACCENT, linestyle="--", linewidth=1.4, label=f"显著阈值 α={alpha} (-log10 P = {threshold:.2f})")
    for bar, item, score in zip(bars, ordered, scores):
        eff = item.get("effect_text") or ""
        p_txt = _fmt_p(item["p_value"])
        r_val = item.get("r")
        r_part = f"r={float(r_val):+.3f}  " if r_val is not None and np.isfinite(float(r_val)) else ""
        ax.text(
            score + 0.08,
            bar.get_y() + bar.get_height() / 2,
            f"{r_part}P={p_txt}  {eff}".strip(),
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


def sixpack_figure(values, meta: dict, out_path) -> str:
    """仿 Minitab Capability Sixpack 六合一过程能力诊断图。"""
    x = _values_array(values)
    n = int(x.size)
    mean = float(np.mean(x))
    sd_overall = float(np.std(x, ddof=1)) if n >= 2 else 0.0
    mr = np.abs(np.diff(x)) if n >= 2 else np.array([0.0])
    mr_bar = float(np.mean(mr))
    sd_within = mr_bar / 1.128 if mr_bar > 0 else sd_overall

    specs = meta.get("specs") or {}
    lsl = specs.get("lsl")
    usl = specs.get("usl")
    target = specs.get("target")
    column = meta.get("column", "Y")

    fig, axes = plt.subplots(2, 3, figsize=(14.5, 7.6))
    fig.suptitle(f"过程能力六合一诊断图（Capability Sixpack）· {column}（n={n}）", fontsize=13, fontweight="bold")

    # 1. I 图（单值控制图）
    ax = axes[0, 0]
    idx_i = _subsample_indices(n, max_points=2000)
    order = np.arange(1, n + 1)
    ucl_i, lcl_i = mean + 3 * sd_within, mean - 3 * sd_within
    ax.plot(order[idx_i], x[idx_i], color=COLOR_MAIN, linewidth=1.0, marker="o" if idx_i.size <= 150 else None, markersize=3)
    ax.axhline(mean, color="#27ae60", linewidth=1.1)
    ax.axhline(ucl_i, color=COLOR_ACCENT, linestyle="--", linewidth=1.1)
    ax.axhline(lcl_i, color=COLOR_ACCENT, linestyle="--", linewidth=1.1)
    out_i = (x > ucl_i) | (x < lcl_i)
    if np.any(out_i):
        ax.scatter(order[out_i], x[out_i], color=COLOR_ACCENT, s=36, zorder=4)
    ax.set_title(f"单值控制图（CL={mean:.4g}）", fontsize=10)

    # 2. MR 图（移动极差图）
    ax = axes[0, 1]
    mr_order = np.arange(2, n + 1)
    idx_mr = _subsample_indices(mr.size, max_points=2000)
    ucl_mr = 3.267 * mr_bar
    ax.plot(mr_order[idx_mr], mr[idx_mr], color=COLOR_MAIN, linewidth=1.0, marker="o" if idx_mr.size <= 150 else None, markersize=3)
    ax.axhline(mr_bar, color="#27ae60", linewidth=1.1)
    ax.axhline(ucl_mr, color=COLOR_ACCENT, linestyle="--", linewidth=1.1)
    out_mr = mr > ucl_mr
    if np.any(out_mr):
        ax.scatter(mr_order[out_mr], mr[out_mr], color=COLOR_ACCENT, s=36, zorder=4)
    ax.set_title(f"移动极差图（MR均值={mr_bar:.4g}）", fontsize=10)

    # 3. 最近 25 个观测值
    ax = axes[0, 2]
    recent = x[-25:]
    ax.plot(np.arange(1, recent.size + 1), recent, marker="o", markersize=4, color=COLOR_MAIN, linewidth=1.2)
    ax.axhline(mean, color="#27ae60", linestyle=":", linewidth=1.1)
    if lsl is not None:
        ax.axhline(float(lsl), color=COLOR_ACCENT, linestyle="--", linewidth=1.0)
    if usl is not None:
        ax.axhline(float(usl), color=COLOR_ACCENT, linestyle="--", linewidth=1.0)
    ax.set_title(f"最近 {recent.size} 个观测值", fontsize=10)

    # 4. 能力直方图
    ax = axes[1, 0]
    ax.hist(x, bins="auto", density=True, color=COLOR_FILL, edgecolor="white", alpha=0.9)
    if sd_overall > 0:
        lo = min([x.min()] + ([float(lsl)] if lsl is not None else []))
        hi = max([x.max()] + ([float(usl)] if usl is not None else []))
        grid = np.linspace(lo - sd_overall, hi + sd_overall, 200)
        ax.plot(grid, stats.norm.pdf(grid, mean, sd_overall), color="#e67e22", linewidth=1.3, label="整体")
        if sd_within > 0:
            ax.plot(grid, stats.norm.pdf(grid, mean, sd_within), color=COLOR_MAIN, linestyle="--", linewidth=1.3, label="组内")
    if lsl is not None:
        ax.axvline(float(lsl), color=COLOR_ACCENT, linestyle="--", linewidth=1.3, label="规格限")
    if usl is not None:
        ax.axvline(float(usl), color=COLOR_ACCENT, linestyle="--", linewidth=1.3)
    if target is not None:
        ax.axvline(float(target), color="#27ae60", linestyle=":", linewidth=1.3, label="目标")
    ax.set_title("能力分布直方图", fontsize=10)
    ax.legend(fontsize=7.5)

    # 5. 正态 Q-Q 图
    ax = axes[1, 1]
    try:
        (osm, osr), (slope, intercept, _r) = stats.probplot(x, dist="norm")
        q_idx = _subsample_indices(len(osm), max_points=2000)
        ax.scatter(osm[q_idx], osr[q_idx], s=18, color=COLOR_MAIN, alpha=0.8)
        ax.plot(osm, slope * osm + intercept, color=COLOR_ACCENT, linewidth=1.2)
    except Exception:  # noqa: BLE001
        pass
    ax.set_title("正态概率 Q-Q 图", fontsize=10)

    # 6. 能力摘要卡片
    ax = axes[1, 2]
    ax.axis("off")
    cp = cpk = pp = ppk = None
    ppm_est = 0.0
    if lsl is not None and usl is not None and sd_within > 0 and sd_overall > 0:
        cp = (float(usl) - float(lsl)) / (6.0 * sd_within)
        pp = (float(usl) - float(lsl)) / (6.0 * sd_overall)
    if sd_within > 0:
        candidates_w = []
        if usl is not None:
            candidates_w.append((float(usl) - mean) / (3.0 * sd_within))
        if lsl is not None:
            candidates_w.append((mean - float(lsl)) / (3.0 * sd_within))
        if candidates_w:
            cpk = min(candidates_w)
    if sd_overall > 0:
        candidates_o = []
        if usl is not None:
            candidates_o.append((float(usl) - mean) / (3.0 * sd_overall))
            ppm_est += float(stats.norm.sf(float(usl), mean, sd_overall)) * 1e6
        if lsl is not None:
            candidates_o.append((mean - float(lsl)) / (3.0 * sd_overall))
            ppm_est += float(stats.norm.cdf(float(lsl), mean, sd_overall)) * 1e6
        if candidates_o:
            ppk = min(candidates_o)

    def _f(v):
        return "—" if v is None else f"{v:.3f}"

    summary_lines = [
        f"样本量 N = {n}",
        f"均值 = {mean:.5g}",
        f"组内 SD = {sd_within:.5g}  |  整体 SD = {sd_overall:.5g}",
        f"LSL = {lsl if lsl is not None else '—'}   USL = {usl if usl is not None else '—'}",
        "─" * 28,
        f"Cp  = {_f(cp)}      Cpk = {_f(cpk)}",
        f"Pp  = {_f(pp)}      Ppk = {_f(ppk)}",
        f"预期不良率 ≈ {int(round(ppm_est)):,} PPM",
        f"超 3σ 控制限点数：{int(out_i.sum())}（I）/ {int(out_mr.sum())}（MR）",
    ]
    ax.text(
        0.06,
        0.92,
        "\n".join(summary_lines),
        transform=ax.transAxes,
        va="top",
        fontsize=9.5,
        family="Microsoft YaHei",
        bbox=dict(boxstyle="round,pad=0.6", facecolor="#F8FAFC", edgecolor="#CBD5E1"),
    )
    ax.set_title("能力摘要（短期 / 长期）", fontsize=10)
    return _save(fig, out_path)


def multiple_regression_figures(
    y_true,
    y_pred,
    coef_items: list[dict],
    meta: dict,
    chart_dir,
) -> list[str]:
    """多元线性回归诊断双图：实际值 vs 拟合值 + 各因子 t 统计量与共线性 VIF 条形图。"""
    y_arr = _values_array(y_true)
    yhat_arr = _values_array(y_pred)
    n = int(y_arr.size)
    y_name = clean_label(meta.get("y_name", "Y"))
    r2 = float(meta.get("r2", 0.0))
    adj_r2 = float(meta.get("adj_r2", 0.0))
    f_p = float(meta.get("f_p", 1.0))
    alpha = float(meta.get("alpha", 0.05))
    t_crit = float(meta.get("t_crit", 2.0))
    out_dir = Path(chart_dir)
    paths: list[str] = []

    # 1) 实际值 vs 拟合值对比图
    fig, ax = plt.subplots(figsize=(6.8, 5.4))
    idx = _subsample_indices(n, max_points=3000)
    ax.scatter(yhat_arr[idx], y_arr[idx], color=COLOR_MAIN, alpha=0.78, edgecolors="white", s=44, zorder=3)
    lo = float(min(np.min(y_arr), np.min(yhat_arr)))
    hi = float(max(np.max(y_arr), np.max(yhat_arr)))
    margin = (hi - lo) * 0.06 if hi > lo else 1.0
    ax.plot([lo - margin, hi + margin], [lo - margin, hi + margin], color=COLOR_ACCENT, linestyle="--", linewidth=1.4, label="1:1 理想拟合线")
    ax.set_xlim(lo - margin, hi + margin)
    ax.set_ylim(lo - margin, hi + margin)
    ax.set_xlabel(f"模型拟合值  {y_name}")
    ax.set_ylabel(f"实际观测值  {y_name}")
    ax.set_title(
        f"多元回归实际值 vs 拟合值 · {y_name}（n={n}，R²={r2:.3f}，Adj R²={adj_r2:.3f}，P={_fmt_p(f_p)}）",
        fontsize=11,
    )
    ax.legend(fontsize=8.5, loc="upper left")
    paths.append(_save(fig, out_dir / "multireg_actual_vs_pred.png"))

    # 2) 各因子 t 值与 VIF 诊断条形图（按 |t| 降序）
    if coef_items:
        sorted_items = sorted(coef_items, key=lambda it: abs(float(it.get("t", 0.0))), reverse=True)
        ordered = list(reversed(sorted_items[:20]))
        labels = [clean_label(it["name"]) for it in ordered]
        t_vals = np.array([float(it.get("t", 0.0)) for it in ordered], dtype=float)
        colors = [COLOR_ACCENT if float(it.get("p", 1.0)) <= alpha else COLOR_MAIN for it in ordered]

        height = max(3.8, 0.45 * len(ordered) + 1.6)
        fig, ax = plt.subplots(figsize=(9.6, height))
        y_pos = np.arange(len(ordered), dtype=float)
        ax.barh(y_pos, t_vals, color=colors, height=0.58, zorder=3)
        ax.axvline(0.0, color="#475569", linewidth=1.0, zorder=4)
        if np.isfinite(t_crit) and t_crit > 0:
            ax.axvline(t_crit, color=COLOR_ACCENT, linestyle="--", linewidth=1.2, label=f"显著阈值 ±t = ±{t_crit:.2f} (α={alpha:g})")
            ax.axvline(-t_crit, color=COLOR_ACCENT, linestyle="--", linewidth=1.2)

        max_abs_t = float(max(np.max(np.abs(t_vals)), t_crit if np.isfinite(t_crit) else 2.0, 1.5))
        x_lim = max_abs_t * 1.55 + 0.8
        pad = x_lim * 0.018
        for yi, it, tv in zip(y_pos, ordered, t_vals):
            beta_val = float(it.get("beta", 0.0))
            p_txt = _fmt_p(float(it.get("p", 1.0)))
            vif_val = float(it.get("vif", 1.0))
            vif_txt = "≥999" if vif_val >= 999.0 else f"{vif_val:.2f}"
            note = f"Beta={beta_val:+.3f}  P={p_txt}  VIF={vif_txt}"
            if tv >= 0:
                ax.text(tv + pad, yi, note, va="center", ha="left", fontsize=8.0, color="#1e293b")
            else:
                ax.text(tv - pad, yi, note, va="center", ha="right", fontsize=8.0, color="#1e293b")

        ax.set_yticks(y_pos)
        ax.set_yticklabels(labels, fontsize=9.5)
        ax.set_xlim(-x_lim, x_lim)
        ax.set_xlabel("偏回归 t 统计量（正/负代表控制其余变量后的独立作用方向）")
        ax.set_title(f"多元回归因子独立显著性与共线性诊断 · 目标：{y_name}", fontsize=11.5)
        ax.legend(fontsize=8, loc="lower right")
        ax.grid(axis="y", visible=False)
        paths.append(_save(fig, out_dir / "multireg_coef_t.png"))

    return paths


def _wrap_threadsafe(fn):
    @functools.wraps(fn)
    def _locked(*args, **kwargs):
        with _PLOT_LOCK:
            try:
                return fn(*args, **kwargs)
            finally:
                # 兜底关闭异常路径可能残留的当前 figure，防止后台线程内存泄漏
                plt.close("all")

    return _locked


for _name, _obj in list(globals().items()):
    if callable(_obj) and (_name.endswith("_figure") or _name.endswith("_figures")):
        globals()[_name] = _wrap_threadsafe(_obj)
