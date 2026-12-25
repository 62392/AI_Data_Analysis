# -*- coding: utf-8 -*-
"""假设检验方法：单/双/配对 t 检验、单因素 ANOVA、Mann-Whitney U、Kruskal-Wallis。"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Mapping

import numpy as np
from scipy import stats as scipy_stats

from .. import charts
from ..common import fmt_num

log = logging.getLogger(__name__)


def _ci_label(alpha: float) -> str:
    """把显著性水平 α 格式化为置信水平百分比文本（如 0.05 -> 95%）。"""
    return f"{(1.0 - float(alpha)) * 100:g}%"


def _t_ci(mean: float, se: float, df: float, alpha: float) -> tuple[float, float]:
    """t 分布双侧置信区间。"""
    t_crit = float(scipy_stats.t.ppf(1.0 - alpha / 2.0, df))
    return mean - t_crit * se, mean + t_crit * se


def run_one_sample_t(bridge, columns: Mapping[str, np.ndarray], ctx: dict) -> dict:
    """单样本 t 检验：样本均值是否等于给定 μ0（``params["popmean"]``）。"""
    name, x = next(iter(columns.items()))
    x = np.asarray(x, dtype=float)
    n = int(x.size)
    if n < 3:
        raise ValueError(f"单样本 t 检验至少需要 3 个有效数值（当前 {n} 个）")

    alpha = float(ctx.get("alpha", 0.05))
    mu0 = float(ctx.get("params", {}).get("popmean", 0.0))
    t_stat, p_value = scipy_stats.ttest_1samp(x, mu0)
    mean = float(x.mean())
    sd = float(x.std(ddof=1))
    se = sd / np.sqrt(n)
    df = n - 1
    ci_low, ci_high = _t_ci(mean, se, df, alpha)
    ci_pct = _ci_label(alpha)

    metrics = {
        "样本量 N": n,
        "样本均值": round(mean, 6),
        "原假设均值 μ0": round(mu0, 6),
        "均值差（样本 - μ0）": round(mean - mu0, 6),
        "标准差": round(sd, 6),
        "t 值": round(float(t_stat), 6),
        "自由度": df,
        "P 值": float(p_value),
        f"{ci_pct} 置信区间": f"[{ci_low:.6g}, {ci_high:.6g}]",
    }

    if float(p_value) <= alpha:
        conclusion = (
            f"P 值 {fmt_num(p_value)} ≤ α={alpha}，拒绝原假设：{name} 的均值显著不等于 "
            f"μ0={fmt_num(mu0)}（样本均值 {fmt_num(mean)}，均值差 {fmt_num(mean - mu0)}）。"
        )
    else:
        conclusion = (
            f"P 值 {fmt_num(p_value)} > α={alpha}，不能拒绝原假设：没有足够证据说明 "
            f"{name} 的均值不同于 μ0={fmt_num(mu0)}（样本均值 {fmt_num(mean)}）。"
        )
    conclusion += f" {ci_pct} 置信区间为 [{ci_low:.6g}, {ci_high:.6g}]。"

    chart_paths = []
    if ctx.get("make_charts", True):
        chart_paths.append(
            charts.one_sample_t_figure(
                x,
                {
                    "name": name,
                    "n": n,
                    "mean": mean,
                    "sd": sd,
                    "mu0": mu0,
                    "t": float(t_stat),
                    "df": df,
                    "p": float(p_value),
                    "alpha": alpha,
                    "ci_low": ci_low,
                    "ci_high": ci_high,
                },
                Path(ctx["chart_dir"]) / "one_sample_t.png",
            )
        )

    return {"metrics": metrics, "conclusion": conclusion, "charts": chart_paths, "raw": ""}


def run_two_sample_t(bridge, columns: Mapping[str, np.ndarray], ctx: dict) -> dict:
    """双样本 t 检验（Welch，不假设方差齐）：两组均值是否不同。"""
    (name_a, a), (name_b, b) = list(columns.items())[:2]
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    n_a, n_b = int(a.size), int(b.size)
    if n_a < 3 or n_b < 3:
        raise ValueError(f"双样本 t 检验每组至少需要 3 个有效数值（当前 {n_a} / {n_b}）")

    alpha = float(ctx.get("alpha", 0.05))
    result = scipy_stats.ttest_ind(a, b, equal_var=False)
    t_stat = float(result.statistic)
    p_value = float(result.pvalue)

    var_a = float(a.var(ddof=1))
    var_b = float(b.var(ddof=1))
    mean_a = float(a.mean())
    mean_b = float(b.mean())
    diff = mean_a - mean_b
    se = float(np.sqrt(var_a / n_a + var_b / n_b))
    df = (var_a / n_a + var_b / n_b) ** 2 / (
        (var_a / n_a) ** 2 / (n_a - 1) + (var_b / n_b) ** 2 / (n_b - 1)
    )
    ci_low, ci_high = _t_ci(diff, se, df, alpha)
    ci_pct = _ci_label(alpha)

    metrics = {
        f"{name_a} 样本量": n_a,
        f"{name_b} 样本量": n_b,
        f"{name_a} 均值": round(mean_a, 6),
        f"{name_b} 均值": round(mean_b, 6),
        "均值差": round(diff, 6),
        "t 值": round(t_stat, 6),
        "自由度（Welch）": round(float(df), 4),
        "P 值": p_value,
        f"{ci_pct} 置信区间（差值）": f"[{ci_low:.6g}, {ci_high:.6g}]",
    }

    if p_value <= alpha:
        direction = "高于" if diff > 0 else "低于"
        conclusion = (
            f"P 值 {fmt_num(p_value)} ≤ α={alpha}，拒绝原假设：两组均值存在显著差异，"
            f"{name_a} 均值 {fmt_num(mean_a)} {direction} {name_b} 均值 {fmt_num(mean_b)}。"
            f"均值差 {ci_pct} 置信区间为 [{ci_low:.6g}, {ci_high:.6g}]。"
        )
    else:
        conclusion = (
            f"P 值 {fmt_num(p_value)} > α={alpha}，不能拒绝原假设："
            f"未发现两组均值显著不同（{name_a}={fmt_num(mean_a)}，"
            f"{name_b}={fmt_num(mean_b)}）。"
        )

    chart_paths = []
    if ctx.get("make_charts", True):
        chart_paths.append(
            charts.two_sample_t_figure(
                a,
                b,
                {
                    "name_a": name_a,
                    "name_b": name_b,
                    "n_a": n_a,
                    "n_b": n_b,
                    "mean_a": mean_a,
                    "mean_b": mean_b,
                    "diff": diff,
                    "t": t_stat,
                    "df": float(df),
                    "p": p_value,
                    "alpha": alpha,
                },
                Path(ctx["chart_dir"]) / "two_sample_t.png",
            )
        )

    return {"metrics": metrics, "conclusion": conclusion, "charts": chart_paths, "raw": ""}


def run_paired_t(bridge, columns: Mapping[str, np.ndarray], ctx: dict) -> dict:
    """配对 t 检验：同一批对象"前 / 后"两列之差是否显著不为 0。"""
    (before_name, before), (after_name, after) = list(columns.items())[:2]
    before = np.asarray(before, dtype=float)
    after = np.asarray(after, dtype=float)
    n = int(min(before.size, after.size))
    if n < 3:
        raise ValueError(f"配对 t 检验至少需要 3 对有效数据（当前 {n} 对）")

    alpha = float(ctx.get("alpha", 0.05))
    diff = after - before
    t_stat, p_value = scipy_stats.ttest_rel(after, before)
    t_stat = float(t_stat)
    p_value = float(p_value)
    mean_diff = float(diff.mean())
    sd_diff = float(diff.std(ddof=1))
    se = sd_diff / np.sqrt(n)
    df = n - 1
    ci_low, ci_high = _t_ci(mean_diff, se, df, alpha)
    ci_pct = _ci_label(alpha)

    metrics = {
        "配对数 N": n,
        "差值均值（后 - 前）": round(mean_diff, 6),
        "差值标准差": round(sd_diff, 6),
        "t 值": round(t_stat, 6),
        "自由度": df,
        "P 值": p_value,
        f"{ci_pct} 置信区间（差值）": f"[{ci_low:.6g}, {ci_high:.6g}]",
    }

    if p_value <= alpha:
        direction = "上升" if mean_diff > 0 else "下降"
        conclusion = (
            f"P 值 {fmt_num(p_value)} ≤ α={alpha}，拒绝原假设："
            f"{after_name} 相对 {before_name} 显著{direction}"
            f"（平均变化 {fmt_num(mean_diff)}，{ci_pct} CI [{ci_low:.6g}, {ci_high:.6g}]）。"
        )
    else:
        conclusion = (
            f"P 值 {fmt_num(p_value)} > α={alpha}，不能拒绝原假设："
            f"未发现 {after_name} 与 {before_name} 之间的显著差异"
            f"（平均变化 {fmt_num(mean_diff)}）。"
        )

    chart_paths = []
    if ctx.get("make_charts", True):
        chart_paths.extend(
            charts.paired_t_figures(
                before,
                after,
                {
                    "before_name": before_name,
                    "after_name": after_name,
                    "n": n,
                    "mean_diff": mean_diff,
                    "sd_diff": sd_diff,
                    "t": t_stat,
                    "df": df,
                    "p": p_value,
                    "ci_low": ci_low,
                    "ci_high": ci_high,
                },
                Path(ctx["chart_dir"]),
            )
        )

    return {"metrics": metrics, "conclusion": conclusion, "charts": chart_paths, "raw": ""}


def run_anova(bridge, columns: Mapping[str, np.ndarray], ctx: dict) -> dict:
    """单因素方差分析：数值响应列 + 分组列（长表格式）。"""
    (response_name, response), (factor_name, factor) = list(columns.items())[:2]
    response = np.asarray(response, dtype=float)
    labels = np.array([str(v) for v in np.asarray(factor, dtype=object)], dtype=object)

    if response.size != labels.size:
        raise ValueError("响应列与分组列长度不一致")

    groups: dict[str, np.ndarray] = {}
    for label in dict.fromkeys(labels):  # 保持出现顺序
        groups[label] = response[labels == label]

    if len(groups) < 2:
        raise ValueError("单因素方差分析至少需要 2 个分组")
    too_small = [name for name, values in groups.items() if values.size < 2]
    if too_small:
        raise ValueError(
            f"分组 {', '.join(too_small)} 的有效数据少于 2 个，无法进行方差分析"
        )

    alpha = float(ctx.get("alpha", 0.05))
    arrays = list(groups.values())
    group_names = list(groups.keys())
    f_stat, p_value = scipy_stats.f_oneway(*arrays)
    f_stat = float(f_stat)
    p_value = float(p_value)

    n_total = int(response.size)
    grand_mean = float(response.mean())
    ss_between = sum(float(a.size) * (float(a.mean()) - grand_mean) ** 2 for a in arrays)
    ss_total = float(((response - grand_mean) ** 2).sum())
    eta2 = ss_between / ss_total if ss_total > 0 else 0.0
    df1 = len(arrays) - 1
    df2 = n_total - len(arrays)

    # Levene 方差齐性检验
    levene_stat, levene_p = scipy_stats.levene(*arrays)
    levene_p_val = float(levene_p) if np.isfinite(levene_p) else None

    # Tukey HSD 事后多重比较
    tables = []
    sig_pairs: list[str] = []
    try:
        tukey = scipy_stats.tukey_hsd(*arrays)
        ci = tukey.confidence_interval(confidence_level=1.0 - alpha)
        ci_pct = _ci_label(alpha)
        tukey_rows = []
        for i in range(len(group_names)):
            for j in range(i + 1, len(group_names)):
                diff_ij = float(tukey.statistic[i, j])
                p_ij = float(tukey.pvalue[i, j])
                low_ij = float(ci.low[i, j])
                high_ij = float(ci.high[i, j])
                is_sig = p_ij <= alpha
                if is_sig:
                    sig_pairs.append(f"{group_names[i]} vs {group_names[j]}")
                tukey_rows.append(
                    [
                        group_names[i],
                        group_names[j],
                        round(diff_ij, 6),
                        f"[{low_ij:.6g}, {high_ij:.6g}]",
                        "<0.001" if p_ij < 0.001 else round(p_ij, 6),
                        "显著" if is_sig else "不显著",
                    ]
                )
        if tukey_rows:
            tables.append(
                {
                    "title": f"Tukey HSD 事后多重比较（α={alpha}）",
                    "columns": [
                        "组 1",
                        "组 2",
                        "均值差（组1 - 组2）",
                        f"{ci_pct} 置信区间",
                        "校正 P 值",
                        "显著性",
                    ],
                    "rows": tukey_rows,
                }
            )
    except Exception as exc:  # noqa: BLE001 - 极端退化数据不影响 ANOVA 主结果
        log.warning("Tukey HSD 计算跳过：%s", exc)

    group_desc = "、".join(f"{name}: n={a.size}, 均值={a.mean():.6g}" for name, a in groups.items())
    metrics = {
        "总样本量 N": n_total,
        "分组数": len(arrays),
        "分组统计": group_desc,
        "F 值": round(f_stat, 6),
        "组间自由度": df1,
        "组内自由度": df2,
        "P 值": p_value,
        "效应量 η²": round(eta2, 6),
    }
    if levene_p_val is not None:
        metrics["Levene 方差齐性 P 值"] = levene_p_val
    if tables:
        metrics["Tukey HSD 显著组对"] = sig_pairs or ["无"]

    if p_value <= alpha:
        pair_note = (
            f" Tukey HSD 事后比较显示显著差异组对：{'、'.join(sig_pairs)}。"
            if sig_pairs
            else ""
        )
        conclusion = (
            f"P 值 {fmt_num(p_value)} ≤ α={alpha}，拒绝原假设：不同分组下 "
            f"{response_name} 的均值存在显著差异（F = {fmt_num(f_stat)}，"
            f"df = {df1}/{df2}，η² = {eta2:.4f}）。{pair_note}"
        )
    else:
        conclusion = (
            f"P 值 {fmt_num(p_value)} > α={alpha}，不能拒绝原假设："
            f"未发现不同分组下 {response_name} 的均值存在显著差异"
            f"（F = {fmt_num(f_stat)}，df = {df1}/{df2}）。"
        )
    if levene_p_val is not None and levene_p_val <= alpha:
        conclusion += (
            f"（提示：Levene 检验 P = {fmt_num(levene_p_val)} ≤ α={alpha}，"
            "各组方差可能不齐，建议结合 Kruskal-Wallis 非参数检验复核。）"
        )

    chart_paths = []
    if ctx.get("make_charts", True):
        chart_paths.append(
            charts.anova_figure(
                groups,
                {
                    "response_name": response_name,
                    "factor_name": factor_name,
                    "n_total": n_total,
                    "f": f_stat,
                    "df1": df1,
                    "df2": df2,
                    "p": p_value,
                    "eta2": eta2,
                },
                Path(ctx["chart_dir"]) / "anova.png",
            )
        )

    return {
        "metrics": metrics,
        "conclusion": conclusion,
        "charts": chart_paths,
        "tables": tables,
        "raw": "",
    }


def run_mann_whitney(bridge, columns: Mapping[str, np.ndarray], ctx: dict) -> dict:
    """Mann-Whitney U 非参数检验：两组独立样本的分布位置是否显著不同。"""
    (name_a, a), (name_b, b) = list(columns.items())[:2]
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    n_a, n_b = int(a.size), int(b.size)
    if n_a < 3 or n_b < 3:
        raise ValueError(f"Mann-Whitney U 检验每组至少需要 3 个有效数值（当前 {n_a} / {n_b}）")

    alpha = float(ctx.get("alpha", 0.05))
    res = scipy_stats.mannwhitneyu(a, b, alternative="two-sided")
    u_stat = float(res.statistic)
    p_value = float(res.pvalue)
    med_a = float(np.median(a))
    med_b = float(np.median(b))
    iqr_a = float(np.percentile(a, 75) - np.percentile(a, 25))
    iqr_b = float(np.percentile(b, 75) - np.percentile(b, 25))
    # 秩双列相关系数 r_rb ∈ [-1, 1]，正值表示 A 组倾向高于 B 组
    effect_r = (2.0 * u_stat) / (n_a * n_b) - 1.0

    metrics = {
        f"{name_a} 样本量": n_a,
        f"{name_b} 样本量": n_b,
        f"{name_a} 中位数": round(med_a, 6),
        f"{name_b} 中位数": round(med_b, 6),
        f"{name_a} 四分位距 IQR": round(iqr_a, 6),
        f"{name_b} 四分位距 IQR": round(iqr_b, 6),
        "中位数差": round(med_a - med_b, 6),
        "U 统计量": round(u_stat, 6),
        "P 值": p_value,
        "效应量（秩双列相关 r）": round(effect_r, 6),
    }

    if p_value <= alpha:
        direction = "高于" if med_a > med_b else ("低于" if med_a < med_b else "不同于")
        conclusion = (
            f"P 值 {fmt_num(p_value)} ≤ α={alpha}，拒绝原假设（Mann-Whitney U 非参数检验）："
            f"{name_a}（中位数 {fmt_num(med_a)}）与 {name_b}（中位数 {fmt_num(med_b)}）"
            f"存在显著分布差异，总体倾向{direction}对照组（U = {fmt_num(u_stat)}，r = {effect_r:.4f}）。"
        )
    else:
        conclusion = (
            f"P 值 {fmt_num(p_value)} > α={alpha}，不能拒绝原假设："
            f"未发现 {name_a}（中位数 {fmt_num(med_a)}）与 {name_b}（中位数 {fmt_num(med_b)}）"
            f"之间存在显著分布差异（U = {fmt_num(u_stat)}）。"
        )

    chart_paths = []
    if ctx.get("make_charts", True):
        chart_paths.append(
            charts.mann_whitney_figure(
                a,
                b,
                {
                    "name_a": name_a,
                    "name_b": name_b,
                    "n_a": n_a,
                    "n_b": n_b,
                    "median_a": med_a,
                    "median_b": med_b,
                    "u": u_stat,
                    "p": p_value,
                    "effect_r": effect_r,
                    "alpha": alpha,
                },
                Path(ctx["chart_dir"]) / "mann_whitney.png",
            )
        )

    return {"metrics": metrics, "conclusion": conclusion, "charts": chart_paths, "raw": ""}


def run_kruskal_wallis(bridge, columns: Mapping[str, np.ndarray], ctx: dict) -> dict:
    """Kruskal-Wallis 非参数多组比较：数值响应列 + 分组列（长表格式）。"""
    (response_name, response), (factor_name, factor) = list(columns.items())[:2]
    response = np.asarray(response, dtype=float)
    labels = np.array([str(v) for v in np.asarray(factor, dtype=object)], dtype=object)

    if response.size != labels.size:
        raise ValueError("响应列与分组列长度不一致")

    groups: dict[str, np.ndarray] = {}
    for label in dict.fromkeys(labels):
        groups[label] = response[labels == label]

    if len(groups) < 2:
        raise ValueError("Kruskal-Wallis 检验至少需要 2 个分组")
    too_small = [name for name, values in groups.items() if values.size < 2]
    if too_small:
        raise ValueError(
            f"分组 {', '.join(too_small)} 的有效数据少于 2 个，无法进行 Kruskal-Wallis 检验"
        )

    alpha = float(ctx.get("alpha", 0.05))
    arrays = list(groups.values())
    h_stat, p_value = scipy_stats.kruskal(*arrays)
    h_stat = float(h_stat)
    p_value = float(p_value)

    n_total = int(response.size)
    k = len(arrays)
    df = k - 1
    epsilon2 = max(0.0, (h_stat - k + 1.0) / (n_total - k)) if n_total > k else 0.0

    group_desc = "、".join(
        f"{name}: n={a.size}, 中位数={float(np.median(a)):.6g}" for name, a in groups.items()
    )
    metrics = {
        "总样本量 N": n_total,
        "分组数": k,
        "分组统计": group_desc,
        "H 统计量": round(h_stat, 6),
        "自由度": df,
        "P 值": p_value,
        "效应量 ε²": round(epsilon2, 6),
    }

    if p_value <= alpha:
        conclusion = (
            f"P 值 {fmt_num(p_value)} ≤ α={alpha}，拒绝原假设（Kruskal-Wallis 非参数检验）："
            f"不同分组下 {response_name} 的分布位置存在显著差异"
            f"（H = {fmt_num(h_stat)}，df = {df}，ε² = {epsilon2:.4f}）。"
        )
    else:
        conclusion = (
            f"P 值 {fmt_num(p_value)} > α={alpha}，不能拒绝原假设："
            f"未发现不同分组下 {response_name} 的分布位置存在显著差异"
            f"（H = {fmt_num(h_stat)}，df = {df}）。"
        )

    chart_paths = []
    if ctx.get("make_charts", True):
        chart_paths.append(
            charts.kruskal_figure(
                groups,
                {
                    "response_name": response_name,
                    "factor_name": factor_name,
                    "n_total": n_total,
                    "h": h_stat,
                    "df": df,
                    "p": p_value,
                    "epsilon2": epsilon2,
                },
                Path(ctx["chart_dir"]) / "kruskal_wallis.png",
            )
        )

    return {"metrics": metrics, "conclusion": conclusion, "charts": chart_paths, "raw": ""}
