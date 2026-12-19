# -*- coding: utf-8 -*-
"""图表模块：所有分析配图统一在这里生成（matplotlib，无 GUI 依赖）。

约定
----
- 统一使用 Microsoft YaHei，中文标签不会变成方块；
- 每张图都带标题（含样本量/关键统计量），方便直接进报告；
- 只负责"画 + 存"，不参与统计计算，避免图表逻辑影响分析结果。
"""
from __future__ import annotations

import logging
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import ticker as mticker  # noqa: E402
from scipy import stats  # noqa: E402

from config.settings import CHART_DPI, FONT_FAMILY  # noqa: E402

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


def _save(fig, out_path) -> str:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out_path, dpi=CHART_DPI, bbox_inches="tight")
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


def describe_figure(values, meta: dict, out_path) -> str:
    """描述性统计三联图：直方图 + 箱线图 + 运行图（个体值时间序）。"""
    x = _values_array(values)
    n = int(x.size)
    mean = float(np.mean(x))
    sd = float(np.std(x, ddof=1)) if n >= 2 else 0.0
    column = meta.get("column", "C1")
    subtitle = meta.get("subtitle", "")

    fig, axes = plt.subplots(1, 3, figsize=(13, 4.0))
    title = f"描述性统计 · {column}（n={n}，均值={mean:.6g}，标准差={sd:.6g}）"
    if subtitle:
        title += f"\n{subtitle}"
    fig.suptitle(title, fontsize=12)

    ax = axes[0]
    ax.hist(x, bins="auto", color=COLOR_FILL, edgecolor="white", alpha=0.9)
    ax.axvline(mean, color=COLOR_ACCENT, linestyle="--", linewidth=1.2, label="均值")
    ax.set_title("直方图", fontsize=11)
    ax.set_xlabel("数值")
    ax.set_ylabel("频数")
    ax.legend(fontsize=8)

    ax = axes[1]
    ax.boxplot(
        x,
        orientation="vertical",
        widths=0.45,
        patch_artist=True,
        boxprops=dict(facecolor=COLOR_FILL),
        medianprops=dict(color=COLOR_ACCENT, linewidth=1.4),
    )
    ax.set_title("箱线图", fontsize=11)
    ax.set_ylabel("数值")
    ax.set_xticks([])

    ax = axes[2]
    order = np.arange(1, n + 1)
    idx = _subsample_indices(n, max_points=5000)
    ax.plot(order[idx], x[idx], marker="o" if idx.size <= 300 else None, markersize=4, color=COLOR_MAIN, linewidth=1.2)
    ax.axhline(mean, color=COLOR_ACCENT, linestyle="--", linewidth=1.1, label="均值")
    if n >= 2:
        ax.axhline(mean + 2 * sd, color="#7f8c8d", linestyle=":", linewidth=1)
        ax.axhline(mean - 2 * sd, color="#7f8c8d", linestyle=":", linewidth=1)
    ax.set_title("运行图（原始顺序）", fontsize=11)
    ax.set_xlabel("观测序号")
    ax.set_ylabel("数值")
    ax.legend(fontsize=8)

    return _save(fig, out_path)


def normality_figure(values, meta: dict, out_path) -> str:
    """正态性三联图：直方图+正态拟合、Q-Q 图、箱线图。

    ``meta["p_text"]`` 用于标题展示（如 ``0.968`` 或 ``<0.005``）。
    """
    x = _values_array(values)
    n = int(x.size)
    mean = float(np.mean(x))
    sd = float(np.std(x, ddof=1)) if n >= 2 else 0.0
    column = meta.get("column", "C1")
    p_text = meta.get("p_text", "")
    p_label = f"，AD P {p_text}" if p_text else ""

    fig, axes = plt.subplots(1, 3, figsize=(13, 4.0))
    fig.suptitle(f"正态性检验 · {column}（n={n}{p_label}）", fontsize=12)

    ax = axes[0]
    ax.hist(x, bins="auto", density=True, color=COLOR_FILL, edgecolor="white", alpha=0.9)
    if sd > 0:
        grid = np.linspace(x.min() - 3.5 * sd, x.max() + 3.5 * sd, 200)
        ax.plot(grid, stats.norm.pdf(grid, mean, sd), color=COLOR_ACCENT, linewidth=1.5,
                label="正态拟合")
        if n >= 3:
            try:
                ax.plot(grid, stats.gaussian_kde(x)(grid), "k--", linewidth=1.2, label="KDE")
            except Exception:  # noqa: BLE001 - 常数数据等
                pass
    ax.axvline(mean, color="#555555", linestyle=":", linewidth=1)
    ax.set_title("直方图 + 正态拟合", fontsize=11)
    ax.set_xlabel("数值")
    ax.set_ylabel("密度")
    ax.legend(fontsize=8)

    ax = axes[1]
    try:
        (osm, osr), (slope, intercept, _r) = stats.probplot(x, dist="norm")
        ax.scatter(osm, osr, s=26, color=COLOR_MAIN, zorder=3)
        ax.plot(osm, slope * osm + intercept, color=COLOR_ACCENT, linewidth=1.2)
    except Exception as exc:  # noqa: BLE001
        log.warning("Q-Q 图绘制失败：%s", exc)
        ax.text(0.5, 0.5, "Q-Q 图不可用", ha="center", va="center", transform=ax.transAxes)
    ax.set_title("正态 Q-Q 图", fontsize=11)
    ax.set_xlabel("理论分位数")
    ax.set_ylabel("样本分位数")

    ax = axes[2]
    ax.boxplot(
        x,
        orientation="vertical",
        widths=0.45,
        patch_artist=True,
        boxprops=dict(facecolor=COLOR_FILL),
        medianprops=dict(color=COLOR_ACCENT, linewidth=1.4),
    )
    ax.set_title("箱线图", fontsize=11)
    ax.set_ylabel("数值")
    ax.set_xticks([])

    return _save(fig, out_path)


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


def regression_figure(x, y, fitted, ci_lower, ci_upper, residual, meta: dict, out_path) -> str:
    """线性回归三联图：拟合线+95%置信带、残差 vs 拟合值、残差 Q-Q 图。"""
    x = _values_array(x)
    y = _values_array(y)
    fitted = _values_array(fitted)
    residual = _values_array(residual)
    ci_lower = _values_array(ci_lower)
    ci_upper = _values_array(ci_upper)
    order = np.argsort(x)

    x_name = meta.get("x_name", "X")
    y_name = meta.get("y_name", "Y")

    fig, axes = plt.subplots(1, 3, figsize=(13, 4.0))
    fig.suptitle(
        f"线性回归 · {y_name} ~ {x_name}（n={meta.get('n', x.size)}，R²={meta.get('r2', 0):.4f}）",
        fontsize=12,
    )

    ax = axes[0]
    idx = _subsample_indices(x.size, max_points=5000)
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
    ax.set_title("散点 + 拟合线", fontsize=11)
    ax.set_xlabel(x_name)
    ax.set_ylabel(y_name)
    ax.legend(fontsize=8)

    ax = axes[1]
    ax.scatter(fitted[idx], residual[idx], s=26, color=COLOR_MAIN, alpha=0.85)
    ax.axhline(0, color=COLOR_ACCENT, linestyle="--", linewidth=1.1)
    ax.set_title("残差 vs 拟合值", fontsize=11)
    ax.set_xlabel("拟合值")
    ax.set_ylabel("残差")

    ax = axes[2]
    try:
        (osm, osr), (slope, intercept, _r) = stats.probplot(residual, dist="norm")
        ax.scatter(osm, osr, s=24, color=COLOR_MAIN, zorder=3)
        ax.plot(osm, slope * osm + intercept, color=COLOR_ACCENT, linewidth=1.2)
    except Exception as exc:  # noqa: BLE001
        log.warning("残差 Q-Q 图绘制失败：%s", exc)
        ax.text(0.5, 0.5, "Q-Q 图不可用", ha="center", va="center", transform=ax.transAxes)
    ax.set_title("残差正态 Q-Q 图", fontsize=11)
    ax.set_xlabel("理论分位数")
    ax.set_ylabel("残差分位数")

    return _save(fig, out_path)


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


def paired_t_figure(before, after, meta: dict, out_path) -> str:
    """配对 t 检验：差值分布 + 配对连线图。"""
    before = _values_array(before)
    after = _values_array(after)
    diff = after - before
    name_before = meta.get("before_name", "前")
    name_after = meta.get("after_name", "后")

    fig, axes = plt.subplots(1, 2, figsize=(12, 4.3))
    fig.suptitle(
        f"配对 t 检验 · {name_before} → {name_after}（n={meta.get('n', diff.size)}，"
        f"P={_fmt_p(meta.get('p'))}）",
        fontsize=12,
    )

    ax = axes[0]
    ax.hist(diff, bins="auto", color=COLOR_FILL, edgecolor="white", alpha=0.9)
    ax.axvline(0, color="#333333", linestyle="--", linewidth=1.2)
    ax.axvline(diff.mean(), color=COLOR_ACCENT, linewidth=1.5,
               label=f"差值均值 = {diff.mean():.6g}")
    ax.set_title("差值分布（后 - 前）", fontsize=11)
    ax.set_xlabel("差值")
    ax.set_ylabel("频数")
    ax.legend(fontsize=8)

    ax = axes[1]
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
    ax.scatter(np.zeros(b_sub.size), b_sub, s=18, color=COLOR_MAIN, zorder=3)
    ax.scatter(np.ones(a_sub.size), a_sub, s=18, color=COLOR_ACCENT, zorder=3)
    ax.set_xticks([0, 1])
    ax.set_xticklabels([name_before, name_after])
    ax.set_title("配对前后变化", fontsize=11)
    ax.set_ylabel("数值")
    return _save(fig, out_path)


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


def capability_figure(values, meta: dict, out_path) -> str:
    """过程能力图：直方图 + 规格限 + 组内/整体正态曲线 + 能力指数条形图。"""
    x = _values_array(values)
    lsl = meta.get("lsl")
    usl = meta.get("usl")
    target = meta.get("target")
    mean = meta.get("mean", float(np.mean(x)))
    sd_within = meta.get("sd_within")
    sd_overall = meta.get("sd_overall")
    column = meta.get("column", "C1")

    fig, axes = plt.subplots(1, 2, figsize=(13, 4.4), gridspec_kw={"width_ratios": [2, 1]})
    fig.suptitle(f"过程能力分析 · {column}", fontsize=12)

    ax = axes[0]
    ax.hist(x, bins="auto", density=True, color=COLOR_FILL, edgecolor="white", alpha=0.9)
    if sd_overall and sd_overall > 0:
        grid = np.linspace(min(x.min(), lsl if lsl is not None else x.min()),
                           max(x.max(), usl if usl is not None else x.max()), 300)
        ax.plot(grid, stats.norm.pdf(grid, mean, sd_overall), color="#e67e22", linewidth=1.4,
                label="整体分布（Pp/Ppk）")
        if sd_within and sd_within > 0:
            ax.plot(grid, stats.norm.pdf(grid, mean, sd_within), color=COLOR_MAIN,
                    linewidth=1.4, linestyle="--", label="组内分布（Cp/Cpk）")
    if lsl is not None:
        ax.axvline(lsl, color=COLOR_ACCENT, linestyle="--", linewidth=1.5, label=f"LSL = {lsl:g}")
    if usl is not None:
        ax.axvline(usl, color=COLOR_ACCENT, linestyle="--", linewidth=1.5, label=f"USL = {usl:g}")
    if target is not None:
        ax.axvline(target, color="#27ae60", linestyle=":", linewidth=1.5, label=f"目标 = {target:g}")
    ax.axvline(mean, color="#555555", linestyle=":", linewidth=1.0, label=f"均值 = {mean:.6g}")
    ax.set_title("分布与规格限", fontsize=11)
    ax.set_xlabel(column)
    ax.set_ylabel("密度")
    ax.legend(fontsize=8, loc="best")

    ax = axes[1]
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
        colors = [COLOR_MAIN if value >= 1.33 else ("#e67e22" if value >= 1.0 else COLOR_ACCENT)
                  for value in values_bar]
        ax.barh(labels, values_bar, color=colors, height=0.55)
        for position, value in enumerate(values_bar):
            ax.text(value + 0.02, position, f"{value:.3f}", va="center", fontsize=9)
        ax.axvline(1.0, color="#7f8c8d", linestyle=":", linewidth=1)
        ax.axvline(1.33, color="#7f8c8d", linestyle="--", linewidth=1)
        ax.set_xlim(0, max(max(values_bar) * 1.25, 1.6))
    ax.set_title("能力指数（虚线 1.00 / 1.33）", fontsize=10)
    ax.set_xlabel("指数值")
    ax.grid(axis="y", visible=False)

    return _save(fig, out_path)


def control_chart_figure(data: dict, meta: dict, out_path) -> str:
    """控制图：上图（Xbar / 单值），下图（R / MR）。

    红色圆点 = 超出 3σ 控制限（规则 1）；橙色三角 = 其他判异规则命中的点。
    """
    points = data.get("points", [])
    center = data.get("center", [None, None])
    limits = data.get("limits", [None, None, None, None])
    chart_type = data.get("chart", "Xbar-R")
    column = meta.get("column", "C1")
    subgroup = data.get("subgroup", 1)
    violations = data.get("violations") or {}

    series_1 = [row[0] for row in points]
    series_2 = [row[1] if len(row) > 1 else None for row in points]
    index = np.arange(1, len(points) + 1)

    fig, axes = plt.subplots(
        2, 1, figsize=(12, 6.4), sharex=True,
        gridspec_kw={"height_ratios": [2, 1]},
    )
    fig.suptitle(
        f"{chart_type} 控制图 · {column}"
        + (f"（子组大小 {subgroup}）" if chart_type == "Xbar-R" else ""),
        fontsize=12,
    )

    def draw(ax, series, cl, lcl, ucl, title, ylabel, rule_map):
        valid = [(i, value) for i, value in zip(index, series) if value is not None]
        xs = [item[0] for item in valid]
        ys = [item[1] for item in valid]
        ax.plot(xs, ys, color=COLOR_MAIN, linewidth=1.1, marker="o", markersize=4)
        ax.axhline(cl, color="#27ae60", linewidth=1.2, label=f"CL = {cl:.6g}")
        ax.axhline(ucl, color=COLOR_ACCENT, linestyle="--", linewidth=1.2,
                   label=f"UCL = {ucl:.6g}")
        ax.axhline(lcl, color=COLOR_ACCENT, linestyle="--", linewidth=1.2,
                   label=f"LCL = {lcl:.6g}")

        out_mask = [(x, y) for x, y in zip(xs, ys) if y > ucl or y < lcl]
        if out_mask:
            ax.scatter([item[0] for item in out_mask], [item[1] for item in out_mask],
                       color=COLOR_ACCENT, s=55, zorder=4, label="超限点（规则1）")

        # 规则 2-8 命中的点（规则 1 已在上面标红）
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
            ax.scatter(positions, values, marker="^", s=60, color="#e67e22",
                       zorder=5, label="其他判异点（规则2-8）")

        ax.set_title(title, fontsize=11)
        ax.set_ylabel(ylabel)
        ax.legend(fontsize=8, loc="best")

    draw(axes[0], series_1, center[0], limits[0], limits[1],
         "子组均值" if chart_type == "Xbar-R" else "单值", "数值",
         violations.get("top") or {})
    draw(axes[1], series_2, center[1], limits[2], limits[3],
         "子组极差" if chart_type == "Xbar-R" else "移动极差", "数值",
         violations.get("bottom") or {})
    axes[1].set_xlabel("子组序号" if chart_type == "Xbar-R" else "观测序号")
    axes[1].xaxis.set_major_locator(mticker.MaxNLocator(integer=True))
    return _save(fig, out_path)


def gage_rr_figure(
    measurements_by_operator: dict,
    means_by_part: dict,
    components: dict,
    meta: dict,
    out_path,
) -> str:
    """Gage R&R 三联图：方差分量贡献率、按操作员测量值、各部件均值折线。"""
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.5))
    fig.suptitle(
        f"测量系统分析（Gage R&R）· {meta.get('column', '测量值')}"
        f"（%GRR = {meta.get('pct_grr', 0):.2f}%，NDC = {meta.get('ndc', '—')}）",
        fontsize=12,
    )

    # 1) 方差分量贡献率
    ax = axes[0]
    labels = ["重复性", "再现性", "部件间"]
    values = [
        components.get("repeatability", 0.0),
        components.get("reproducibility", 0.0),
        components.get("part_to_part", 0.0),
    ]
    colors = []
    for label, value in zip(labels, values):
        if label == "部件间":
            colors.append("#27ae60")  # 部件间占比高说明测量系统能区分部件
        else:
            colors.append(
                "#27ae60" if value < 10 else ("#e67e22" if value <= 30 else "#c0392b")
            )
    bars = ax.bar(labels, values, color=colors, width=0.55)
    for bar, value in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, value, f"{value:.2f}%",
                ha="center", va="bottom", fontsize=8)
    ax.set_title("方差分量贡献率", fontsize=11)
    ax.set_ylabel("%贡献")
    ax.grid(axis="x", visible=False)

    # 2) 按操作员的测量值分布
    ax = axes[1]
    operator_labels = list(measurements_by_operator)
    data = [_values_array(measurements_by_operator[label]) for label in operator_labels]
    ax.boxplot(
        data,
        tick_labels=operator_labels,
        widths=0.5,
        patch_artist=True,
        boxprops=dict(facecolor=COLOR_FILL),
        medianprops=dict(color=COLOR_ACCENT, linewidth=1.4),
    )
    rng = np.random.default_rng(5)
    for position, values_array in enumerate(data, start=1):
        jitter = rng.uniform(-0.12, 0.12, size=values_array.size)
        ax.scatter(position + jitter, values_array, s=16, color=COLOR_MAIN, alpha=0.7, zorder=3)
    ax.set_title("按操作员的测量值", fontsize=11)
    ax.set_xlabel("操作员")
    ax.set_ylabel("测量值")
    ax.grid(axis="x", visible=False)

    # 3) 各部件均值折线（每个操作员一条线）
    ax = axes[2]
    part_positions = sorted({position for means in means_by_part.values() for position in means})
    for operator, means in means_by_part.items():
        xs = sorted(means)
        ax.plot(xs, [means[x] for x in xs], marker="o", markersize=3.5,
                linewidth=1.2, label=str(operator))
    ax.set_title("各部件均值（按操作员）", fontsize=11)
    ax.set_xlabel("部件")
    ax.set_ylabel("平均测量值")
    ax.xaxis.set_major_locator(mticker.MaxNLocator(integer=True))
    ax.legend(fontsize=8, title="操作员")

    return _save(fig, out_path)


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
