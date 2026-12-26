# -*- coding: utf-8 -*-
"""相关性与回归分析方法：Pearson/Spearman 相关、一元线性回归、多元线性回归。"""
from __future__ import annotations

from pathlib import Path
from typing import Mapping
import warnings

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats

from .. import charts
from ..common import clean_label, fmt_num


def _correlation_strength(r: float) -> str:
    abs_r = abs(r)
    level = "弱" if abs_r < 0.3 else ("中等" if abs_r < 0.6 else "强")
    direction = "正" if r > 0 else ("负" if r < 0 else "")
    return f"{level}{direction}相关"


def run_correlation(bridge, columns: Mapping[str, np.ndarray], ctx: dict) -> dict:
    """Python 相关性分析：Pearson + Spearman。

    纯 Python 实现，不启动 Minitab（``engine="python"``）。
    """
    names = list(columns.keys())
    if len(names) < 2:
        raise ValueError("相关性分析需要两列数据")
    x_name, y_name = names[0], names[1]
    x = np.asarray(columns[x_name], dtype=float)
    y = np.asarray(columns[y_name], dtype=float)

    n = int(min(x.size, y.size))
    if n < 3:
        raise ValueError(f"相关性分析至少需要 3 组有效配对数据（当前 {n} 组）")
    if np.ptp(x) == 0 or np.ptp(y) == 0:
        raise ValueError("所选列中存在常数列，无法计算相关系数")

    alpha = float(ctx.get("alpha", 0.05))
    pearson = scipy_stats.pearsonr(x, y)
    spearman = scipy_stats.spearmanr(x, y)
    r = float(pearson.statistic)
    r_p = float(pearson.pvalue)
    rho = float(spearman.statistic)
    rho_p = float(spearman.pvalue)

    metrics = {
        "样本量 N": n,
        "Pearson 相关系数 r": round(r, 6),
        "Pearson P 值": float(r_p),
        "Spearman 相关系数 ρ": round(rho, 6),
        "Spearman P 值": float(rho_p),
    }

    significance = "达到显著水平" if r_p <= alpha else "未达到显著水平"
    conclusion = (
        f"{x_name} 与 {y_name} 的 Pearson 相关系数 r = {fmt_num(r)}"
        f"（P = {fmt_num(r_p)}，α={alpha}，{significance}），"
        f"Spearman ρ = {fmt_num(rho)}（P = {fmt_num(rho_p)}）。"
        f"总体表现为{_correlation_strength(r)}。"
    )

    chart_paths = []
    if ctx.get("make_charts", True):
        chart_paths.append(
            charts.correlation_figure(
                x,
                y,
                {
                    "x_name": x_name,
                    "y_name": y_name,
                    "n": n,
                    "pearson_r": r,
                    "pearson_p": r_p,
                    "spearman_rho": rho,
                    "spearman_p": rho_p,
                },
                Path(ctx["chart_dir"]) / "correlation.png",
            )
        )

    return {
        "metrics": metrics,
        "conclusion": conclusion,
        "charts": chart_paths,
        "raw": "",
    }


def run_linear_regression(bridge, columns: Mapping[str, np.ndarray], ctx: dict) -> dict:
    """Python 一元线性回归（statsmodels OLS）。

    纯 Python 实现，不启动 Minitab（``engine="python"``）。
    """
    import statsmodels.api as sm  # 延迟导入，避免拖慢工作台启动

    names = list(columns.keys())
    if len(names) < 2:
        raise ValueError("回归分析需要两列数据（第二列作为因变量 Y）")
    x_name, y_name = names[0], names[1]
    x = np.asarray(columns[x_name], dtype=float)
    y = np.asarray(columns[y_name], dtype=float)

    n = int(min(x.size, y.size))
    if n < 3:
        raise ValueError(f"回归分析至少需要 3 组有效配对数据（当前 {n} 组）")
    if np.ptp(x) == 0:
        raise ValueError("自变量为常数列，无法拟合回归")

    alpha = float(ctx.get("alpha", 0.05))
    exog = sm.add_constant(x)
    model = sm.OLS(y, exog).fit()

    intercept = float(model.params[0])
    slope = float(model.params[1])
    intercept_p = float(model.pvalues[0])
    slope_p = float(model.pvalues[1])
    r2 = float(model.rsquared)
    adj_r2 = float(model.rsquared_adj)
    f_value = float(model.fvalue)
    f_p = float(model.f_pvalue)
    residual_se = float(np.sqrt(model.mse_resid))

    equation = f"{y_name} = {fmt_num(intercept)} + {fmt_num(slope)} × {x_name}"
    metrics = {
        "样本量 N": n,
        "回归方程": equation,
        "R²": round(r2, 6),
        "调整 R²": round(adj_r2, 6),
        "F 值": round(f_value, 6),
        "模型 P 值": float(f_p),
        "截距": round(intercept, 6),
        "截距 P 值": float(intercept_p),
        "斜率": round(slope, 6),
        "斜率 P 值": float(slope_p),
        "残差标准误": round(residual_se, 6),
    }

    if slope_p <= alpha:
        slope_text = (
            f"斜率 {fmt_num(slope)} 在 α={alpha} 下显著（P = {fmt_num(slope_p)}），"
            f"{x_name} 对 {y_name} 有显著线性影响。"
        )
    else:
        slope_text = (
            f"斜率 {fmt_num(slope)} 在 α={alpha} 下不显著（P = {fmt_num(slope_p)}），"
            f"未发现 {x_name} 与 {y_name} 的显著线性关系。"
        )
    conclusion = (
        f"回归方程：{equation}。R² = {fmt_num(r2)}，"
        f"即 {y_name} 约有 {r2 * 100:.1f}% 的变异可由 {x_name} 解释；"
        f"模型整体 P = {fmt_num(f_p)}。{slope_text}"
    )

    chart_paths = []
    if ctx.get("make_charts", True):
        prediction = model.get_prediction(exog)
        ci = np.asarray(prediction.conf_int(alpha=alpha))
        chart_paths.extend(
            charts.regression_figures(
                x,
                y,
                np.asarray(model.fittedvalues, dtype=float),
                ci[:, 0],
                ci[:, 1],
                np.asarray(model.resid, dtype=float),
                {"x_name": x_name, "y_name": y_name, "n": n, "r2": r2, "alpha": alpha},
                Path(ctx["chart_dir"]),
            )
        )

    return {
        "metrics": metrics,
        "conclusion": conclusion,
        "charts": chart_paths,
        "raw": "",
    }


def _compute_vif_values(x_mat: np.ndarray) -> list[float]:
    """计算多元回归各预测变量的方差膨胀因子 VIF = 1 / (1 - R_j^2)。"""
    n, p = x_mat.shape
    if p <= 1:
        return [1.0] * p
    vifs: list[float] = []
    ones = np.ones((n, 1), dtype=float)
    for j in range(p):
        xj = x_mat[:, j]
        others = np.delete(x_mat, j, axis=1)
        design = np.hstack([ones, others])
        coef, *_ = np.linalg.lstsq(design, xj, rcond=None)
        fitted = design @ coef
        ss_res = float(np.sum((xj - fitted) ** 2))
        ss_tot = float(np.sum((xj - float(np.mean(xj))) ** 2))
        if ss_tot <= 1e-15:
            vifs.append(1.0)
            continue
        r2_j = max(0.0, min(1.0, 1.0 - ss_res / ss_tot))
        if 1.0 - r2_j <= 1e-12:
            vifs.append(999.9)
        else:
            vifs.append(min(999.9, 1.0 / (1.0 - r2_j)))
    return vifs


def run_multiple_regression(bridge, columns: Mapping[str, np.ndarray], ctx: dict) -> dict:
    """多元线性回归（statsmodels OLS / GLM + 自动 Dummy 编码 + 标准化系数 Beta + Type II 偏 F + VIF）。

    列约定：前 k 列为自变量 X1..Xk（支持数值列与分类列混合），最后 1 列为数值因变量 Y。
    """
    import statsmodels.api as sm  # 延迟导入

    items = list(columns.items())
    if len(items) < 3:
        raise ValueError("多元线性回归至少需要 2 个自变量列和 1 个因变量列（共 ≥ 3 列）")

    x_raw_items = items[:-1]
    y_raw_name, y_arr = items[-1]
    y = np.asarray(y_arr, dtype=float)
    y_disp = clean_label(y_raw_name) or str(y_raw_name)
    n = int(y.size)
    if np.ptp(y) == 0:
        raise ValueError(f"因变量「{y_disp}」为常数列，无法拟合多元回归")

    term_names: list[str] = []
    term_arrays: list[np.ndarray] = []
    factor_specs: list[dict] = []
    categorical_baselines: dict[str, str] = {}
    dropped_const: list[str] = []

    for raw_name, arr in x_raw_items:
        disp = clean_label(raw_name) or str(raw_name)
        arr_np = np.asarray(arr)
        if arr_np.size != n:
            raise ValueError("多元线性回归要求所有自变量与因变量按行对齐后长度一致")

        is_num = False
        vec: np.ndarray | None = None
        if arr_np.dtype.kind in ("i", "u", "f"):
            is_num = True
            vec = np.asarray(arr_np, dtype=float)
        elif arr_np.dtype.kind != "b":
            num_try = pd.to_numeric(pd.Series(arr_np), errors="coerce")
            if int(num_try.notna().sum()) == n:
                is_num = True
                vec = num_try.to_numpy(dtype=float)

        if is_num and vec is not None:
            if np.ptp(vec) == 0:
                dropped_const.append(disp)
                continue
            factor_specs.append(
                {
                    "name": disp,
                    "kind": "numeric",
                    "baseline": None,
                    "n_levels": None,
                    "col_indices": [len(term_names)],
                }
            )
            term_names.append(disp)
            term_arrays.append(vec)
        else:
            labels = [clean_label(v) or str(v).strip() for v in arr_np]
            levels = sorted(set(labels))
            if len(levels) < 2:
                dropped_const.append(disp)
                continue
            if len(levels) > 12:
                raise ValueError(
                    f"分类自变量「{disp}」包含 {len(levels)} 个类别（超过上限 12 类），疑似批次/编号列，请先筛选或归并类别后再回归"
                )
            ref = levels[0]
            categorical_baselines[disp] = ref
            col_indices: list[int] = []
            for lvl in levels[1:]:
                dummy = np.array([1.0 if v == lvl else 0.0 for v in labels], dtype=float)
                col_indices.append(len(term_names))
                term_names.append(f"{disp}[{lvl}]")
                term_arrays.append(dummy)
            factor_specs.append(
                {
                    "name": disp,
                    "kind": "category",
                    "baseline": ref,
                    "n_levels": len(levels),
                    "col_indices": col_indices,
                }
            )

    n_factors = len(factor_specs)
    if n_factors < 2:
        raise ValueError(
            "剔除常数列后有效自变量少于 2 列，无法执行多元线性回归（请改用一元「回归分析」或增加自变量）"
        )
    p_terms = len(term_names)
    if n <= p_terms + 1:
        raise ValueError(
            f"样本量 N={n} 不足，多元线性回归需要 N > 回归项数 + 1（当前共 {p_terms} 个回归项，至少需 {p_terms + 2} 行）"
        )

    alpha = float(ctx.get("alpha", 0.05))
    x_mat = np.column_stack(term_arrays)
    exog = sm.add_constant(x_mat, has_constant="add")
    design_rank = int(np.linalg.matrix_rank(exog))
    is_rank_deficient = design_rank < exog.shape[1]
    with warnings.catch_warnings():
        if is_rank_deficient:
            warnings.simplefilter("ignore")
        model = sm.OLS(y, exog).fit()

    params = np.asarray(model.params, dtype=float)
    bse = np.asarray(model.bse, dtype=float)
    tvalues = np.asarray(model.tvalues, dtype=float)
    pvalues = np.asarray(model.pvalues, dtype=float)

    r2 = float(model.rsquared) if np.isfinite(model.rsquared) else 0.0
    adj_r2 = float(model.rsquared_adj) if np.isfinite(model.rsquared_adj) else 0.0
    f_val = float(model.fvalue) if (model.fvalue is not None and np.isfinite(model.fvalue)) else 0.0
    f_p = float(model.f_pvalue) if (model.f_pvalue is not None and np.isfinite(model.f_pvalue)) else 1.0
    resid_se = float(np.sqrt(max(0.0, float(model.mse_resid)))) if np.isfinite(model.mse_resid) else 0.0

    sd_y = float(np.std(y, ddof=1))
    sd_x = np.std(x_mat, axis=0, ddof=1)
    vifs = _compute_vif_values(x_mat)
    max_vif = float(max(vifs)) if vifs else 1.0

    intercept = float(params[0])
    eq_terms = [f"{fmt_num(intercept, 5)}"]
    for name, coef in zip(term_names, params[1:]):
        sign = "+" if coef >= 0 else "-"
        eq_terms.append(f"{sign} {fmt_num(abs(float(coef)), 5)}×{name}")
    equation = f"{y_disp} = " + " ".join(eq_terms)

    def _p_cell(pv: float) -> str:
        if not np.isfinite(pv):
            return "—"
        return "<0.001" if pv < 0.001 else f"{pv:.4f}"

    table_rows: list[list] = [
        [
            "截距 (Intercept)",
            round(intercept, 6),
            round(float(bse[0]), 6) if np.isfinite(bse[0]) else "—",
            "—",
            round(float(tvalues[0]), 4) if np.isfinite(tvalues[0]) else "—",
            _p_cell(float(pvalues[0])),
            "—",
            "显著" if (np.isfinite(pvalues[0]) and float(pvalues[0]) <= alpha) else "不显著",
        ]
    ]

    coef_items: list[dict] = []
    for idx, name in enumerate(term_names):
        coef = float(params[idx + 1])
        se = float(bse[idx + 1]) if np.isfinite(bse[idx + 1]) else float("nan")
        t_stat = float(tvalues[idx + 1]) if np.isfinite(tvalues[idx + 1]) else 0.0
        p_val = float(pvalues[idx + 1]) if np.isfinite(pvalues[idx + 1]) else 1.0
        beta_std = coef * float(sd_x[idx]) / sd_y if sd_y > 0 else 0.0
        vif_val = float(vifs[idx])
        is_sig = bool(p_val <= alpha)
        coef_items.append(
            {
                "name": name,
                "coef": coef,
                "se": se,
                "beta": beta_std,
                "t": t_stat,
                "p": p_val,
                "vif": vif_val,
                "significant": is_sig,
            }
        )
        table_rows.append(
            [
                name,
                round(coef, 6),
                round(se, 6) if np.isfinite(se) else "—",
                round(beta_std, 4),
                round(t_stat, 4),
                _p_cell(p_val),
                "≥999" if vif_val >= 999.0 else round(vif_val, 3),
                "显著" if is_sig else "不显著",
            ]
        )

    # Type II 偏 F 检验：对每个原始因子（含多水平分类因子的整体效应）计算控制其余变量后的联合显著性
    ss_full = float(np.sum(np.asarray(model.resid, dtype=float) ** 2))
    df_resid = max(1, int(round(float(model.df_resid))))
    mse_resid = ss_full / df_resid

    for f_spec in factor_specs:
        c_idxs = f_spec["col_indices"]
        df1 = len(c_idxs)
        if df1 == 1:
            idx0 = c_idxs[0]
            t0 = float(tvalues[idx0 + 1]) if np.isfinite(tvalues[idx0 + 1]) else 0.0
            f_part = t0 * t0
            p_part = float(pvalues[idx0 + 1]) if np.isfinite(pvalues[idx0 + 1]) else 1.0
            ss_part = f_part * mse_resid
        else:
            drop_exog_cols = [c + 1 for c in c_idxs]
            exog_red = np.delete(exog, drop_exog_cols, axis=1)
            coef_red, *_ = np.linalg.lstsq(exog_red, y, rcond=None)
            ss_red = float(np.sum((y - exog_red @ coef_red) ** 2))
            ss_part = max(0.0, ss_red - ss_full)
            f_part = (ss_part / df1) / mse_resid if mse_resid > 1e-30 else 0.0
            p_part = float(scipy_stats.f.sf(f_part, df1, df_resid)) if np.isfinite(f_part) else 1.0
        eta_p2 = ss_part / (ss_part + ss_full) if (ss_part + ss_full) > 1e-30 else 0.0
        f_spec.update(
            {
                "df": df1,
                "ss": ss_part,
                "eta_p2": eta_p2,
                "f": f_part,
                "p": p_part,
                "significant": bool(p_part <= alpha),
            }
        )

    sig_factors = sorted(
        [fs for fs in factor_specs if fs["significant"]],
        key=lambda fs: (-fs["f"], fs["p"]),
    )
    sig_names = [fs["name"] for fs in sig_factors]

    baselines_list = [f"{k}={v}" for k, v in categorical_baselines.items()]
    metrics: dict = {
        "样本量 N": n,
        "自变量数": n_factors,
        "回归方程": equation,
        "R²": round(r2, 6),
        "调整 R²": round(adj_r2, 6),
        "F 值": round(f_val, 4),
        "模型 P 值": f_p,
        "残差标准误": round(resid_se, 6),
        "最大 VIF": round(max_vif, 3),
        "显著因子": sig_names or ["无"],
    }
    if baselines_list:
        metrics["回归项数（含虚拟变量）"] = p_terms
        metrics["分类基准水平"] = baselines_list
    if dropped_const:
        metrics["剔除常数列"] = dropped_const
    if is_rank_deficient:
        metrics["共线性诊断"] = f"设计矩阵秩亏（秩 {design_rank}/{exog.shape[1]}），存在完全共线性"

    tables = [
        {
            "title": f"多元线性回归系数与共线性诊断表（因变量：{y_disp}，α={alpha}）",
            "columns": ["项", "系数 Coef", "标准误 SE", "标准化系数 Beta", "t 值", "P 值", "VIF", "显著性"],
            "rows": table_rows,
        }
    ]
    if baselines_list:
        tables.append(
            {
                "title": f"因子整体效应检验表（Type II ANCOVA，因变量：{y_disp}，α={alpha}）",
                "columns": ["因子", "类型 / 基准水平", "自由度 df", "偏平方和 Type II SS", "偏效应量 ηp²", "F 值", "P 值", "显著性"],
                "rows": [
                    [
                        fs["name"],
                        "数值连续"
                        if fs["kind"] == "numeric"
                        else f"分类（{fs['n_levels']}水平，基准={fs['baseline']}）",
                        fs["df"],
                        round(fs["ss"], 6),
                        round(fs["eta_p2"], 4),
                        round(fs["f"], 4),
                        _p_cell(fs["p"]),
                        "显著" if fs["significant"] else "不显著",
                    ]
                    for fs in factor_specs
                ],
            }
        )

    if f_p <= alpha:
        sig_desc = (
            f"控制其余变量后，独立显著因子为：{'、'.join(sig_names)}。"
            if sig_names
            else "尽管模型整体显著，但单个因子偏回归系数均未达显著（典型多重共线性特征）。"
        )
        conclusion = (
            f"多元回归模型整体显著（F={f_val:.3f}，P={_p_cell(f_p)}），"
            f"R²={r2:.3f}（调整 R²={adj_r2:.3f}），可联合解释「{y_disp}」约 {r2 * 100:.1f}% 的变异。"
            f"{sig_desc}"
        )
    else:
        conclusion = (
            f"多元回归模型整体未达统计显著（F={f_val:.3f}，P={_p_cell(f_p)} > α={alpha}，R²={r2:.3f}），"
            f"所选 {n_factors} 个自变量对「{y_disp}」缺乏显著联合线性解释力。"
        )
    if baselines_list:
        conclusion += f" 分类因子以 {'、'.join(baselines_list)} 为基准水平进行虚拟变量编码。"
    if is_rank_deficient:
        conclusion += (
            f" 警告：自变量矩阵存在完全线性相关（秩 {design_rank}/{exog.shape[1]}），"
            "部分回归系数估计不唯一，建议移除完全共线的冗余变量后重新拟合。"
        )
    elif max_vif >= 10.0:
        high_vif_cols = "、".join(it["name"] for it in coef_items if it["vif"] >= 10.0)
        conclusion += f" 注意：{high_vif_cols} 的方差膨胀因子 VIF ≥ 10（最大 {max_vif:.1f}），存在严重多重共线性。"
    elif max_vif >= 5.0:
        mid_vif_cols = "、".join(it["name"] for it in coef_items if it["vif"] >= 5.0)
        conclusion += f" 提示：{mid_vif_cols} 的 VIF ≥ 5（最大 {max_vif:.1f}），存在一定共线性。"

    chart_paths: list[str] = []
    if ctx.get("make_charts", True):
        t_crit = float(scipy_stats.t.ppf(1.0 - alpha / 2.0, df_resid))
        chart_paths.extend(
            charts.multiple_regression_figures(
                y,
                np.asarray(model.fittedvalues, dtype=float),
                coef_items,
                {
                    "y_name": y_disp,
                    "n": n,
                    "r2": r2,
                    "adj_r2": adj_r2,
                    "f_p": f_p,
                    "alpha": alpha,
                    "t_crit": t_crit,
                    "baselines": baselines_list,
                },
                Path(ctx["chart_dir"]),
            )
        )

    return {
        "metrics": metrics,
        "tables": tables,
        "conclusion": conclusion,
        "charts": chart_paths,
        "raw": "",
    }
