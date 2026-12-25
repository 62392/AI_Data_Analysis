# -*- coding: utf-8 -*-
"""相关性与回归图表：散点拟合、一元回归诊断、多元回归诊断、相关性热力图、r & P 对照图。"""
from __future__ import annotations

import logging
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import ticker as mticker
from scipy import stats

from ..common import clean_label
from .base import (
    COLOR_ACCENT,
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
        baselines = meta.get("baselines") or []
        if baselines:
            fig.text(
                0.5,
                0.008,
                f"注：分类因子虚拟变量基准水平：{'、'.join(str(b) for b in baselines)}（条形表示相对基准水平的偏回归 t 统计量）。",
                ha="center",
                va="bottom",
                fontsize=8.0,
                color="#64748b",
            )
            paths.append(_save(fig, out_dir / "multireg_coef_t.png", tight_rect=(0.0, 0.035, 1.0, 1.0)))
        else:
            paths.append(_save(fig, out_dir / "multireg_coef_t.png"))

    return paths


wrap_module_figures(globals())
