# -*- coding: utf-8 -*-
"""智能探索执行器：多因子关键原因筛查、自由组合图表生成与多步方案编排。

设计特点
--------
1. ``screen_factors``：给定 1 个数值目标 Y 与任意多个混合（数值/分类）候选因子 X，
   数秒内自动完成全部检验、按显著性与效应量排序，定位关键驱动因子；
2. ``render_standalone_chart``：图表与统计检验彻底解耦，用户勾哪张出哪张；
3. ``execute_plan``：在一个统一报告目录中依次执行用户勾选的多个分析与多张图表，
   多个 Minitab 方法共享同一个 COM 会话（大幅缩短耗时），单步报错不中断其余步骤，
   产出完全兼容 ``result.json`` / ``report.md`` / Word / Excel / PDF / 历史回看。
"""
from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats

from config.settings import DEFAULT_ALPHA, DEFAULT_VISIBLE, REPORTS_DIR
from . import analysis_core as core
from . import charts as charts_module
from . import interpret as interpret_module
from . import planner
from . import report
from .common import clean_label, fmt_num, log_progress, now_iso
from .methods import get_method
from .mtb_bridge import MinitabBridge
from .progress import ProgressCallback, TaskCancelled, TaskProgress

log = logging.getLogger(__name__)


def _p_str(p: float) -> str:
    if not np.isfinite(p):
        return "—"
    if p < 0.001:
        return "<0.001"
    return f"{p:.4g}"


def _benjamini_hochberg(p_values: list[float]) -> list[float]:
    """Benjamini-Hochberg (1995) step-up FDR 校正，返回与输入等长的 q 值列表（[0, 1]）。"""
    m = len(p_values)
    if m == 0:
        return []
    raw = np.array(
        [float(np.clip(p, 0.0, 1.0)) if np.isfinite(float(p)) else 1.0 for p in p_values],
        dtype=float,
    )
    order = np.argsort(raw, kind="mergesort")
    ranked = raw[order]
    ranks = np.arange(1, m + 1, dtype=float)
    adjusted = ranked * (float(m) / ranks)
    adjusted = np.minimum.accumulate(adjusted[::-1])[::-1]
    adjusted = np.clip(adjusted, 0.0, 1.0)
    out = np.empty(m, dtype=float)
    out[order] = adjusted
    return [float(v) for v in out]


def _finite_numeric_series(series: pd.Series) -> pd.Series:
    num = pd.to_numeric(series, errors="coerce")
    if num.empty:
        return num
    arr = num.to_numpy(dtype=float, copy=False)
    if np.isinf(arr).any():
        return num.mask(~np.isfinite(arr), np.nan)
    return num


def _finite_numeric_array(series: pd.Series) -> np.ndarray:
    arr = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
    return arr[np.isfinite(arr)]


def _extract_groups(
    df: pd.DataFrame, target_idx: int, group_idx: int
) -> tuple[str, str, dict[str, np.ndarray]]:
    y_name = str(df.columns[target_idx])
    g_name = str(df.columns[group_idx])
    y_num = _finite_numeric_series(df.iloc[:, target_idx])
    g_raw = df.iloc[:, group_idx].astype("string")
    valid = y_num.notna() & g_raw.notna()
    y_vals = y_num[valid].to_numpy(dtype=float)
    g_vals = g_raw[valid].astype(str).to_numpy(dtype=object)
    groups: dict[str, np.ndarray] = {}
    for label in dict.fromkeys(g_vals):
        arr = y_vals[g_vals == label]
        if arr.size >= 1:
            groups[label] = arr
    return y_name, g_name, groups


def screen_factors(
    df: pd.DataFrame,
    target_col: int | str,
    factor_cols: list[int | str],
    *,
    alpha: float = DEFAULT_ALPHA,
    chart_dir: Path | None = None,
    make_charts: bool = True,
) -> dict:
    """多因子关键原因筛查（Y vs 多个数值/分类 X）。"""
    target_idx = core._resolve_column(df, target_col)
    target_name = clean_label(df.columns[target_idx]) or str(df.columns[target_idx])
    y_series = _finite_numeric_series(df.iloc[:, target_idx])
    if int(y_series.notna().sum()) < 4:
        raise core.AnalysisError(f"目标列「{target_name}」有效数值少于 4 个，无法进行因子筛查")

    resolved_factors: list[int] = []
    for col in factor_cols:
        idx = core._resolve_column(df, col)
        if idx != target_idx and idx not in resolved_factors:
            resolved_factors.append(idx)
    if not resolved_factors:
        raise core.AnalysisError("至少需要选择 1 个与目标列不同的候选因子列")

    ranking: list[dict[str, Any]] = []
    skipped: list[str] = []

    for idx in resolved_factors:
        fname = clean_label(df.columns[idx]) or str(df.columns[idx])
        series = df.iloc[:, idx]
        non_null = int(series.notna().sum())
        num_x = pd.to_numeric(series, errors="coerce")
        valid_num_count = int(num_x.notna().sum())
        is_numeric = valid_num_count > 0 and (non_null == 0 or valid_num_count >= non_null * 0.5)

        if is_numeric:
            mask = y_series.notna() & num_x.notna()
            x_arr = num_x[mask].to_numpy(dtype=float)
            y_arr = y_series[mask].to_numpy(dtype=float)
            finite = np.isfinite(x_arr) & np.isfinite(y_arr)
            x_arr, y_arr = x_arr[finite], y_arr[finite]
            if x_arr.size < 3 or np.ptp(x_arr) == 0 or np.ptp(y_arr) == 0:
                skipped.append(f"{fname}（有效配对不足或为常数）")
                continue
            pr = scipy_stats.pearsonr(x_arr, y_arr)
            sr = scipy_stats.spearmanr(x_arr, y_arr)
            r = float(pr.statistic)
            p_val = float(pr.pvalue)
            rho = float(sr.statistic)
            r2 = r * r
            ranking.append(
                {
                    "index": idx,
                    "factor": fname,
                    "kind": "数值",
                    "method_short": "相关/回归",
                    "n": int(x_arr.size),
                    "r": r,
                    "rho": rho,
                    "stat_text": f"r={r:.3f}, ρ={rho:.3f}",
                    "p_value": p_val,
                    "effect_val": r2,
                    "effect_text": f"R²={r2:.3f}",
                    "significant": bool(p_val <= alpha),
                }
            )
        else:
            _, _, groups = _extract_groups(df, target_idx, idx)
            valid_groups = {k: v for k, v in groups.items() if v.size >= 2}
            if len(valid_groups) < 2:
                skipped.append(f"{fname}（有效分组少于 2 组）")
                continue
            arrays = list(valid_groups.values())
            n_total = sum(a.size for a in arrays)
            assump = planner._assess_group_assumptions(df, target_idx, idx, alpha=alpha)
            use_nonparam = (not assump["all_normal"]) or (not assump["equal_var"])

            if use_nonparam:
                h_stat, p_val = scipy_stats.kruskal(*arrays)
                h_stat, p_val = float(h_stat), float(p_val)
                k = len(arrays)
                eff = max(0.0, (h_stat - k + 1.0) / (n_total - k)) if n_total > k else 0.0
                ranking.append(
                    {
                        "index": idx,
                        "factor": fname,
                        "kind": f"分类({k}组)",
                        "method_short": "Kruskal",
                        "n": int(n_total),
                        "stat_text": f"H={h_stat:.3f}",
                        "p_value": p_val,
                        "effect_val": eff,
                        "effect_text": f"ε²={eff:.3f}",
                        "significant": bool(p_val <= alpha),
                    }
                )
            else:
                f_stat, p_val = scipy_stats.f_oneway(*arrays)
                f_stat, p_val = float(f_stat), float(p_val)
                all_y = np.concatenate(arrays)
                grand = float(all_y.mean())
                ss_b = sum(float(a.size) * (float(a.mean()) - grand) ** 2 for a in arrays)
                ss_t = float(((all_y - grand) ** 2).sum())
                eta2 = ss_b / ss_t if ss_t > 0 else 0.0
                ranking.append(
                    {
                        "index": idx,
                        "factor": fname,
                        "kind": f"分类({len(arrays)}组)",
                        "method_short": "ANOVA",
                        "n": int(n_total),
                        "stat_text": f"F={f_stat:.3f}",
                        "p_value": p_val,
                        "effect_val": eta2,
                        "effect_text": f"η²={eta2:.3f}",
                        "significant": bool(p_val <= alpha),
                    }
                )

    if not ranking:
        raise core.AnalysisError(
            "没有可完成筛查的候选因子：" + ("；".join(skipped) if skipped else "数据不足")
        )

    ranking.sort(key=lambda item: (float(item["p_value"]), -float(item["effect_val"])))
    fdr_values = _benjamini_hochberg([float(item["p_value"]) for item in ranking])
    for item, q_val in zip(ranking, fdr_values):
        item["p_fdr"] = q_val
        item["fdr_significant"] = bool(q_val <= alpha)

    sig_items = [item for item in ranking if item["significant"]]
    fdr_sig_items = [item for item in ranking if item["fdr_significant"]]
    marginal_items = [item for item in ranking if item["significant"] and not item["fdr_significant"]]

    table_rows = []
    for rank, item in enumerate(ranking, start=1):
        if item["fdr_significant"]:
            sig_label = "显著（FDR 通过）" if len(ranking) >= 2 else "显著"
        elif item["significant"]:
            sig_label = "边缘显著（仅原始 P≤α）"
        else:
            sig_label = "不显著"
        table_rows.append(
            [
                rank,
                item["factor"],
                item["kind"],
                item["method_short"],
                item["n"],
                item["stat_text"],
                _p_str(item["p_value"]),
                _p_str(item["p_fdr"]),
                item["effect_text"],
                sig_label,
            ]
        )

    tables = [
        {
            "title": f"多因子关键原因筛查表（目标：{target_name}，α={alpha}）",
            "columns": ["排名", "候选因子", "类型", "自动选用方法", "样本量", "统计量", "P 值", "FDR 校正 P", "效应量", "显著性"],
            "rows": table_rows,
        }
    ]

    top = ranking[0]
    metrics: dict[str, Any] = {
        "目标变量": target_name,
        "评估因子数": len(ranking),
        "显著因子数": len(sig_items),
        "FDR 显著因子数": len(fdr_sig_items),
        "最关键因子": f"{top['factor']}（P={_p_str(top['p_value'])}，{top['effect_text']}）",
        "显著因子排序": [
            f"{item['factor']}（P={_p_str(item['p_value'])}，{item['effect_text']}）"
            for item in sig_items
        ]
        or ["无"],
    }
    if marginal_items:
        metrics["多重检验提示"] = (
            f"共检验 {len(ranking)} 个因子：原始 P≤{alpha:g} 有 {len(sig_items)} 个，"
            f"经 BH-FDR 校正后保留 {len(fdr_sig_items)} 个稳健显著因子"
            f"（边缘显著需防假阳性：{'、'.join(it['factor'] for it in marginal_items)}）"
        )
    if skipped:
        metrics["跳过因子"] = skipped

    summary_alert = core.detect_summary_rows(df)
    if summary_alert is not None:
        metrics["数据质量预警"] = summary_alert["reason"]

    if sig_items:
        top_names = "、".join(item["factor"] for item in sig_items[:5])
        conclusion = (
            f"在 α={alpha} 下，对 {len(ranking)} 个候选因子筛查共发现 {len(sig_items)} 个显著影响"
            f"「{target_name}」的因子：{top_names}。"
            f"其中影响力最强的是「{top['factor']}」（{top['method_short']}，P={_p_str(top['p_value'])}，{top['effect_text']}）。"
        )
        if len(ranking) >= 2:
            if not marginal_items:
                conclusion += f" 经 Benjamini-Hochberg（FDR）多重检验校正后，上述 {len(fdr_sig_items)} 个因子全部保持显著（q ≤ {alpha:g}）。"
            elif fdr_sig_items:
                conclusion += (
                    f" 经 Benjamini-Hochberg（FDR）多重检验校正后，稳健显著因子为 {len(fdr_sig_items)} 个"
                    f"（{'、'.join(it['factor'] for it in fdr_sig_items[:5])}）；"
                    f"{'、'.join(it['factor'] for it in marginal_items)} 仅原始 P≤{alpha:g}（FDR q>{alpha:g}），需警惕多重比较假阳性。"
                )
            else:
                conclusion += (
                    f" 注意：经 Benjamini-Hochberg（FDR）多重检验校正后，尚无因子满足 q ≤ {alpha:g}，"
                    "提示单因子边缘显著可能源于多重比较随机波动，建议补充样本复核。"
                )
    else:
        conclusion = (
            f"在 α={alpha} 下，{len(ranking)} 个候选因子均未表现出对「{target_name}」的统计显著影响"
            f"（最小 P={_p_str(top['p_value'])}，因子「{top['factor']}」），建议检查测量误差、扩大因子变化范围或排查未记录变量。"
        )
    if summary_alert is not None:
        conclusion = f"【数据预警】{summary_alert['reason']} " + conclusion

    chart_paths: list[str] = []
    if make_charts and chart_dir is not None:
        chart_dir = Path(chart_dir)
        chart_paths.append(
            charts_module.screening_pareto_figure(
                ranking,
                {"target_name": target_name, "alpha": alpha},
                chart_dir / "screening_pareto.png",
            )
        )

    return {
        "ranking": ranking,
        "metrics": metrics,
        "tables": tables,
        "conclusion": conclusion,
        "charts": chart_paths,
        "raw": "",
    }


def render_standalone_chart(
    df: pd.DataFrame,
    chart_spec: dict,
    chart_dir: Path,
    *,
    alpha: float = DEFAULT_ALPHA,
    screening_ranking: list[dict] | None = None,
) -> str | None:
    """根据用户勾选的独立图表项生成对应 PNG（与统计方法完全解耦）。"""
    chart_id = chart_spec.get("id", "")
    cfg = chart_spec.get("config") or {}
    chart_dir = Path(chart_dir)
    chart_dir.mkdir(parents=True, exist_ok=True)

    if chart_id == "histogram_fit":
        idx = cfg["target"]
        vals = _finite_numeric_array(df.iloc[:, idx])
        if vals.size < 2:
            return None
        return charts_module.histogram_fit_figure(
            vals,
            {"column": str(df.columns[idx]), "specs": cfg.get("specs") or {}},
            chart_dir / "histogram_fit.png",
        )

    if chart_id == "run_chart":
        idx = cfg["target"]
        vals = _finite_numeric_array(df.iloc[:, idx])
        if vals.size < 2:
            return None
        return charts_module.run_chart_figure(
            vals,
            {"column": str(df.columns[idx])},
            chart_dir / "run_chart.png",
        )

    if chart_id == "qq_plot":
        idx = cfg["target"]
        vals = _finite_numeric_array(df.iloc[:, idx])
        if vals.size < 3:
            return None
        return charts_module.qq_plot_figure(
            vals,
            {"column": str(df.columns[idx])},
            chart_dir / "qq_plot.png",
        )

    if chart_id == "sixpack":
        idx = cfg["target"]
        vals = _finite_numeric_array(df.iloc[:, idx])
        if vals.size < 4:
            return None
        return charts_module.sixpack_figure(
            vals,
            {"column": str(df.columns[idx]), "specs": cfg.get("specs") or {}},
            chart_dir / "sixpack.png",
        )

    if chart_id == "grouped_boxplot":
        y_name, g_name, groups = _extract_groups(df, cfg["target"], cfg["group"])
        valid_groups = {k: v for k, v in groups.items() if v.size >= 1}
        if len(valid_groups) < 2:
            return None
        arrays = [v for v in valid_groups.values() if v.size >= 2]
        f_val, p_val, eta2, df1, df2 = 0.0, 1.0, 0.0, max(1, len(valid_groups) - 1), 1
        if len(arrays) >= 2:
            f_stat, p_stat = scipy_stats.f_oneway(*arrays)
            f_val = float(f_stat) if np.isfinite(f_stat) else 0.0
            p_val = float(p_stat) if np.isfinite(p_stat) else 1.0
            all_y = np.concatenate(arrays)
            grand = float(all_y.mean())
            ss_b = sum(float(a.size) * (float(a.mean()) - grand) ** 2 for a in arrays)
            ss_t = float(((all_y - grand) ** 2).sum())
            eta2 = ss_b / ss_t if ss_t > 0 else 0.0
            df1 = len(arrays) - 1
            df2 = int(all_y.size) - len(arrays)
        return charts_module.anova_figure(
            valid_groups,
            {
                "response_name": y_name,
                "factor_name": g_name,
                "n_total": sum(v.size for v in valid_groups.values()),
                "f": f_val,
                "df1": df1,
                "df2": df2,
                "p": p_val,
                "eta2": eta2,
            },
            chart_dir / "grouped_boxplot.png",
        )

    if chart_id == "two_group_boxplot":
        x_idx, y_idx = cfg["x"], cfg["y"]
        a = _finite_numeric_array(df.iloc[:, x_idx])
        b = _finite_numeric_array(df.iloc[:, y_idx])
        if a.size < 2 or b.size < 2:
            return None
        res = scipy_stats.ttest_ind(a, b, equal_var=False)
        return charts_module.two_sample_t_figure(
            a,
            b,
            {
                "name_a": str(df.columns[x_idx]),
                "name_b": str(df.columns[y_idx]),
                "n_a": int(a.size),
                "n_b": int(b.size),
                "mean_a": float(a.mean()),
                "mean_b": float(b.mean()),
                "diff": float(a.mean() - b.mean()),
                "t": float(res.statistic) if np.isfinite(res.statistic) else 0.0,
                "df": float(getattr(res, "df", a.size + b.size - 2)),
                "p": float(res.pvalue) if np.isfinite(res.pvalue) else 1.0,
                "alpha": alpha,
            },
            chart_dir / "two_group_boxplot.png",
        )

    if chart_id == "interval_plot":
        y_name, g_name, groups = _extract_groups(df, cfg["target"], cfg["group"])
        if len(groups) < 2:
            return None
        return charts_module.interval_plot_figure(
            groups,
            {"response_name": y_name, "factor_name": g_name, "alpha": alpha},
            chart_dir / "interval_plot.png",
        )

    if chart_id == "grouped_histogram":
        y_name, g_name, groups = _extract_groups(df, cfg["target"], cfg["group"])
        if len(groups) < 2:
            return None
        return charts_module.grouped_histogram_figure(
            groups,
            {"response_name": y_name, "factor_name": g_name},
            chart_dir / "grouped_histogram.png",
        )

    if chart_id == "grouped_scatter":
        x_idx, y_idx = cfg["x"], cfg["y"]
        g_idx = cfg.get("group")
        sx = _finite_numeric_series(df.iloc[:, x_idx])
        sy = _finite_numeric_series(df.iloc[:, y_idx])
        mask = sx.notna() & sy.notna()
        group_vals = None
        group_name = None
        if g_idx is not None:
            sg = df.iloc[:, g_idx].astype("string")
            mask &= sg.notna()
            group_vals = sg[mask].astype(str).to_numpy(dtype=object)
            group_name = str(df.columns[g_idx])
        xv = sx[mask].to_numpy(dtype=float)
        yv = sy[mask].to_numpy(dtype=float)
        if xv.size < 2:
            return None
        return charts_module.grouped_scatter_figure(
            xv,
            yv,
            group_vals,
            {
                "x_name": str(df.columns[x_idx]),
                "y_name": str(df.columns[y_idx]),
                "group_name": group_name,
            },
            chart_dir / "grouped_scatter.png",
        )

    if chart_id == "multi_vari":
        t_idx = cfg["target"]
        f_indices = cfg.get("factors") or []
        if not f_indices:
            return None
        target_name = str(df.columns[t_idx])
        factor_names = [str(df.columns[i]) for i in f_indices[:2]]
        sub = df.iloc[:, [t_idx] + list(f_indices[:2])].copy()
        sub.columns = [target_name] + factor_names
        sub = sub.dropna()
        if sub.empty:
            return None
        return charts_module.multi_vari_figure(
            sub, target_name, factor_names, {}, chart_dir / "multi_vari.png"
        )

    if chart_id == "corr_heatmap":
        col_indices = cfg.get("columns") or []
        if len(col_indices) < 2:
            return None
        num_data = {}
        for i in col_indices:
            base = clean_label(df.columns[i]) or str(df.columns[i])
            key = base
            suffix = 2
            while key in num_data:
                key = f"{base} #{suffix}"
                suffix += 1
            num_data[key] = _finite_numeric_series(df.iloc[:, i])
        corr_df = pd.DataFrame(num_data).corr(method="pearson")
        if corr_df.shape[0] < 2:
            return None
        return charts_module.correlation_heatmap_figure(
            corr_df, {"title": "数值变量 Pearson 相关性热力图"}, chart_dir / "corr_heatmap.png"
        )

    if chart_id == "corr_r_p_bar":
        t_idx = cfg["target"]
        factors = cfg.get("factors") or []
        y_series = pd.to_numeric(df.iloc[:, t_idx], errors="coerce")
        items: list[dict[str, Any]] = []
        for idx in factors:
            if idx == t_idx:
                continue
            num_x = pd.to_numeric(df.iloc[:, idx], errors="coerce")
            mask = y_series.notna() & num_x.notna()
            x_arr = num_x[mask].to_numpy(dtype=float)
            y_arr = y_series[mask].to_numpy(dtype=float)
            finite = np.isfinite(x_arr) & np.isfinite(y_arr)
            x_arr, y_arr = x_arr[finite], y_arr[finite]
            if x_arr.size < 3 or np.ptp(x_arr) == 0 or np.ptp(y_arr) == 0:
                continue
            pr = scipy_stats.pearsonr(x_arr, y_arr)
            if not (np.isfinite(pr.statistic) and np.isfinite(pr.pvalue)):
                continue
            items.append(
                {
                    "factor": clean_label(df.columns[idx]) or str(df.columns[idx]),
                    "r": float(pr.statistic),
                    "p_value": float(pr.pvalue),
                    "n": int(x_arr.size),
                }
            )
        if not items:
            return None
        return charts_module.corr_r_p_bar_figure(
            items,
            {"target_name": clean_label(df.columns[t_idx]) or str(df.columns[t_idx]), "alpha": alpha},
            chart_dir / "corr_r_p_bar.png",
        )

    if chart_id == "screening_pareto":
        t_idx = cfg["target"]
        factors = cfg.get("factors") or []
        if not screening_ranking:
            screened = screen_factors(df, t_idx, factors, alpha=alpha, make_charts=False)
            screening_ranking = screened["ranking"]
        return charts_module.screening_pareto_figure(
            screening_ranking,
            {"target_name": clean_label(df.columns[t_idx]) or str(df.columns[t_idx]), "alpha": alpha},
            chart_dir / "screening_pareto.png",
        )

    log.warning("未知的独立图表类型：%s", chart_id)
    return None


def _align_columns_from_df(
    df: pd.DataFrame,
    columns: list[int],
    kinds: tuple[str, ...] = (),
    *,
    align_rows: bool = True,
) -> dict[str, np.ndarray]:
    """提取给方法 runner 的 {列名: np.ndarray}，按方法契约决定按行成对或逐列独立剔除缺失值。"""
    resolved = core._extract_columns(
        file="",
        sheet="",
        columns=columns,
        kinds=kinds or None,
        filters=None,
        dataframe=df,
        align_rows=align_rows,
    )
    named: dict[str, np.ndarray] = {}
    for name, values in resolved:
        key = name
        suffix = 2
        while key in named:
            key = f"{name} #{suffix}"
            suffix += 1
        named[key] = values
    return named


def execute_plan(
    df: pd.DataFrame,
    *,
    selected_analyses: list[dict],
    selected_charts: list[dict],
    target_col: int | None = None,
    file: str | Path = "",
    sheet: str = "",
    alpha: float = DEFAULT_ALPHA,
    row_filters: list[dict] | None = None,
    out_root=None,
    visible: bool = DEFAULT_VISIBLE,
    interpret: bool = True,
    bridge: MinitabBridge | None = None,
    intent_text: str = "",
    header_row: int = 1,
    engine_mode: str | None = None,
    progress_callback: ProgressCallback | None = None,
    cancel_event=None,
) -> dict:
    """统一执行用户勾选的多项分析与自由图表，合并输出一套完整报告。

    ``progress_callback(percent, message)`` 按步骤上报 0–100 进度；``cancel_event`` 被置位后，
    在下一个步骤边界停止执行、清理报告目录并抛出 ``TaskCancelled``。
    """
    progress = TaskProgress(progress_callback, cancel_event)
    if not selected_analyses and not selected_charts:
        raise core.AnalysisError("请至少勾选一项分析方法或一张图表再执行")
    if not 0.0 < float(alpha) < 1.0:
        raise core.AnalysisError(f"显著性水平 α 必须在 (0, 1) 之间，当前为 {alpha}")

    scoped_df = core.apply_row_filters(df, row_filters)
    if scoped_df.empty:
        raise core.AnalysisError("筛选条件没有匹配的数据行")
    progress.update(3, "数据范围已就绪，正在准备统计引擎…")

    run_dir = report.new_run_dir(out_root or REPORTS_DIR)
    chart_dir = run_dir / "charts"
    started_at = now_iso()
    start_time = time.perf_counter()

    need_minitab = any(
        item.get("kind") == "method" and item.get("engine") == "minitab"
        for item in selected_analyses
    )

    step_summaries: list[list[Any]] = []
    combined_metrics: dict[str, Any] = {}
    combined_tables: list[dict] = []
    combined_charts: list[str] = []
    seen_charts: set[str] = set()
    conclusions: list[str] = []
    raw_chunks: list[str] = []
    step_highlights: list[str] = []
    step_advice: list[str] = []
    screening_ranking: list[dict] | None = None
    used_column_names: list[str] = []
    minitab_engine_label = "Python"

    def add_chart_path(path_str: str | None) -> None:
        if not path_str:
            return
        resolved = str(Path(path_str).resolve())
        if resolved not in seen_charts:
            seen_charts.add(resolved)
            combined_charts.append(str(path_str))

    total_analyses = len(selected_analyses)
    total_charts = len(selected_charts)
    total_units = total_analyses + total_charts
    selected_chart_ids = {c.get("id") for c in selected_charts}
    # 当调用方显式勾选独立图表清单时，遵循用户对 screening_pareto 的勾选状态；
    # 当 selected_charts 为空（如 MCP screen_factors 单独调用）时默认产出筛查图。
    want_screening_chart = (not selected_charts) or ("screening_pareto" in selected_chart_ids)
    log_progress(
        log,
        "方案",
        f"开始执行智能综合方案：{total_analyses} 项统计分析 · {total_charts} 张探索图表（有效样本 {len(scoped_df):,} 行，α={float(alpha):g}）",
    )

    try:
        with core.stats_bridge_session(
            need_minitab=need_minitab,
            visible=visible,
            bridge=bridge,
            keep_bridge=(bridge is not None),
            engine_mode=engine_mode,
        ) as (shared_bridge, minitab_engine_label):
            single_analysis = len(selected_analyses) == 1
            progress.update(8, f"统计引擎已就绪（{minitab_engine_label}）")

            for step_idx, item in enumerate(selected_analyses, start=1):
                item_id = item["id"]
                label = item.get("label") or item_id
                kind = item.get("kind", "method")
                cols = list(item.get("columns") or [])
                for c_idx in cols:
                    if isinstance(c_idx, int) and 0 <= c_idx < scoped_df.shape[1]:
                        cname = clean_label(scoped_df.columns[c_idx]) or str(scoped_df.columns[c_idx])
                        if cname not in used_column_names:
                            used_column_names.append(cname)

                step_t0 = time.perf_counter()
                step_engine = minitab_engine_label if item.get("engine") == "minitab" else "Python"
                progress.update(
                    progress.span(10, 90, step_idx - 1, total_units),
                    f"[分析 {step_idx}/{total_analyses}] 正在执行：{label}…",
                )
                log_progress(log, "分析", f"[{step_idx}/{total_analyses}] 正在执行：{label} [{step_engine}]…")
                try:
                    if kind == "screening":
                        t_col = cols[0]
                        f_cols = cols[1:]
                        payload = screen_factors(
                            scoped_df,
                            t_col,
                            f_cols,
                            alpha=float(alpha),
                            chart_dir=chart_dir,
                            make_charts=want_screening_chart,
                        )
                        screening_ranking = payload["ranking"]
                        engine_label = "Python"
                    else:
                        spec = get_method(item_id)
                        named_columns = _align_columns_from_df(
                            scoped_df,
                            cols,
                            spec.column_kinds,
                            align_rows=spec.align_rows,
                        )
                        ctx = {
                            "alpha": float(alpha),
                            "chart_dir": chart_dir,
                            "make_charts": True,
                            "params": dict(item.get("params") or {}),
                        }
                        payload = spec.runner(shared_bridge, named_columns, ctx)
                        engine_label = minitab_engine_label if spec.engine == "minitab" else "Python"

                    step_metrics = payload.get("metrics") or {}
                    step_conclusion = str(payload.get("conclusion") or "")
                    step_summaries.append([label, engine_label, "完成", step_conclusion])
                    step_elapsed = time.perf_counter() - step_t0
                    log_progress(
                        log,
                        "分析",
                        f"[{step_idx}/{total_analyses}] 完成：{label}（耗时 {step_elapsed:.2f}s）",
                    )

                    if single_analysis:
                        combined_metrics.update(step_metrics)
                    else:
                        # 多步方案下：每个分析步骤生成一个独立指标明细表，主指标汇总关键结论
                        metric_rows = [[str(k), v] for k, v in step_metrics.items()]
                        if metric_rows:
                            combined_tables.append(
                                {
                                    "title": f"{label} · 统计指标",
                                    "columns": ["指标", "数值"],
                                    "rows": metric_rows,
                                }
                            )

                    for table in payload.get("tables") or []:
                        combined_tables.append(table)
                    for chart in payload.get("charts") or []:
                        add_chart_path(chart)
                    if step_conclusion:
                        conclusions.append(f"【{label}】{step_conclusion}")
                    if payload.get("raw"):
                        raw_chunks.append(f"===== {label} =====\n{payload['raw']}")

                    if interpret and kind == "method":
                        sub_res = {
                            "method": item_id,
                            "metrics": step_metrics,
                            "conclusion": step_conclusion,
                            "alpha": float(alpha),
                            "input": {
                                "columns": [str(scoped_df.columns[c]) for c in cols if isinstance(c, int)],
                                "n": len(scoped_df),
                            },
                        }
                        sub_interp = interpret_module.build_interpretation(sub_res, use_llm=False)
                        for h in (sub_interp.get("highlights") or [])[:2]:
                            step_highlights.append(f"[{item_id}] {h}")
                        for a in (sub_interp.get("advice") or [])[:2]:
                            if a not in step_advice:
                                step_advice.append(a)
                    elif interpret and kind == "screening":
                        step_highlights.append(f"[因子筛查] {step_metrics.get('最关键因子', '—')}")
                        step_advice.append("优先聚焦显著排序靠前的关键因子做深入回归、分组对比或 DOE 验证。")

                except TaskCancelled:
                    raise
                except Exception as exc:  # noqa: BLE001 - 单步失败不影响其余分析与图表
                    log.warning("组合方案步骤「%s」失败：%s", label, exc)
                    step_summaries.append([label, item.get("engine", "—"), "跳过/失败", str(exc)])
                    conclusions.append(f"【{label}】未完成：{exc}")

            # 执行用户勾选的独立自由图表
            for chart_idx, chart_spec in enumerate(selected_charts, start=1):
                chart_id = chart_spec.get("id", "")
                chart_label = chart_spec.get("label") or chart_id
                progress.update(
                    progress.span(10, 90, total_analyses + chart_idx - 1, total_units),
                    f"[图表 {chart_idx}/{total_charts}] 正在生成：{chart_label}…",
                )
                # 若因子筛查已生成 screening_pareto.png，避免重复绘制
                if chart_id == "screening_pareto" and any(
                    Path(p).stem == "screening_pareto" for p in combined_charts
                ):
                    log_progress(log, "图表", f"[{chart_idx}/{total_charts}] 复用已生成图表：{chart_label}")
                    continue
                try:
                    log_progress(log, "图表", f"[{chart_idx}/{total_charts}] 正在生成：{chart_label}…")
                    out_path = render_standalone_chart(
                        scoped_df,
                        chart_spec,
                        chart_dir,
                        alpha=float(alpha),
                        screening_ranking=screening_ranking,
                    )
                    if out_path:
                        add_chart_path(out_path)
                        log_progress(log, "图表", f"[{chart_idx}/{total_charts}] 已保存：{Path(out_path).name}")
                except TaskCancelled:
                    raise
                except Exception as exc:  # noqa: BLE001
                    log.warning("独立图表「%s」生成失败：%s", chart_label, exc)

            progress.update(90, "全部步骤完成，正在汇总结果…")

    except TaskCancelled:
        shutil.rmtree(run_dir, ignore_errors=True)
        log_progress(log, "取消", "综合方案已被用户取消，已清理未完成的报告目录", level=logging.WARNING)
        raise
    except Exception:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise

    duration = time.perf_counter() - start_time

    target_label = (
        clean_label(scoped_df.columns[target_col]) or str(scoped_df.columns[target_col])
        if target_col is not None and 0 <= target_col < scoped_df.shape[1]
        else "数据探索"
    )
    if len(selected_analyses) == 1 and not selected_charts:
        method_title = selected_analyses[0].get("label") or selected_analyses[0]["id"]
    elif not selected_analyses:
        method_title = f"自由探索出图 · {target_label}"
    else:
        method_title = f"智能综合分析 · {target_label}"

    if len(selected_analyses) != 1:
        combined_metrics = {
            "目标变量": target_label,
            "执行分析数": len(selected_analyses),
            "生成图表数": len(combined_charts),
            "样本行数": int(len(scoped_df)),
        }
        if intent_text:
            combined_metrics["分析意图"] = intent_text

    if step_summaries:
        combined_tables.insert(
            0,
            {
                "title": "分析方案执行总览",
                "columns": ["分析项目", "引擎", "状态", "核心结论"],
                "rows": step_summaries,
            },
        )

    has_non_minitab = any(a.get("engine") != "minitab" for a in selected_analyses)
    if need_minitab:
        engine_desc = (
            f"{minitab_engine_label} + Python"
            if (has_non_minitab and minitab_engine_label != "Python")
            else minitab_engine_label
        )
    else:
        engine_desc = "Python"

    result: dict[str, Any] = {
        "method": method_title,
        "method_description": "变量驱动 / 意图驱动的多步骤智能综合分析与自由图表组合",
        "engine": engine_desc,
        "input": {
            "file": str(file),
            "sheet": str(sheet),
            "header_row": int(header_row),
            "columns": used_column_names or ([target_label] if target_col is not None else []),
            "n": int(len(scoped_df)),
            "row_filters": list(row_filters or []),
        },
        "alpha": float(alpha),
        "params": {},
        "metrics": combined_metrics,
        "conclusion": "\n".join(conclusions) if conclusions else f"已完成 {len(combined_charts)} 张探索图表绘制。",
        "charts": combined_charts,
        "tables": combined_tables,
        "raw_log": None,
        "started_at": started_at,
        "finished_at": now_iso(),
        "duration_sec": round(duration, 2),
    }

    custom_interp = None
    if interpret:
        summary_text = (
            f"本次智能综合分析围绕「{target_label}」执行了 {len(selected_analyses)} 项统计检验、"
            f"生成 {len(combined_charts)} 张图表。"
        )
        custom_interp = {
            "provider": "rules",
            "summary": summary_text,
            "highlights": step_highlights[:8],
            "advice": step_advice[:6] or ["结合上方图表与汇总表复核关键趋势、离群点与组间差异。"],
            "llm_text": None,
        }

    progress.update(93, "正在生成综合解读与报告文件…", check=False)
    core.finalize_run_result(
        result,
        run_dir,
        raw_text="\n\n".join(raw_chunks) if raw_chunks else None,
        interpret=interpret,
        custom_interpretation=custom_interp,
    )
    progress.update(100, "综合方案完成", check=False)
    log_progress(
        log,
        "完成",
        f"综合方案完成（{len(selected_analyses)} 项分析 · {len(combined_charts)} 张图表，总耗时 {duration:.2f}s）→ {run_dir}",
    )
    return result
