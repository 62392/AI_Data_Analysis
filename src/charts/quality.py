# -*- coding: utf-8 -*-
"""质量工程与 DOE 图表：过程能力、Sixpack、控制图、Gage R&R、DOE 效应图。"""
from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import ticker as mticker
from scipy import stats

from .base import (
    COLOR_ACCENT,
    COLOR_FILL,
    COLOR_MAIN,
    _save,
    _subsample_indices,
    _values_array,
    wrap_module_figures,
)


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


wrap_module_figures(globals())
