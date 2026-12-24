# -*- coding: utf-8 -*-
"""分析方法注册表。

新增方法的步骤（以后加相关/回归/ANOVA 等只改这里，不动 GUI）：

1. 写一个 ``runner(bridge, columns, ctx) -> dict`` 函数，
   返回 ``{"metrics", "conclusion", "charts", "raw"}``；
2. 在 ``METHODS`` 里注册一行；
3. 需要新图就往 ``src/charts.py`` 加一个函数。

``runner`` 约定
---------------
- ``columns``：``{列名: np.ndarray}``，按分析所需列组织；
- ``ctx``：``{"alpha", "chart_dir", "make_charts"}``；
- 需要 Minitab 的方法把 ``engine`` 设为 ``"minitab"``，
  纯 Python 方法设为 ``"python"``（不会启动 Minitab）。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

import numpy as np
from scipy import stats as scipy_stats

from . import charts
from . import spc
from .common import clean_label, fmt_num
from .doe_analysis import run_doe_analysis

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class MethodSpec:
    label: str
    engine: str  # "minitab" | "python"
    # 固定列数；None 表示可变列数（由 min_columns / max_columns 约束）
    n_columns: int | None
    runner: Callable
    description: str = ""
    # 列类型：空元组表示全部按数值处理；ANOVA 用 ("numeric", "category")
    column_kinds: tuple[str, ...] = ()
    # GUI 中列选择框对应的语义角色，顺序与 runner 入参一致。
    column_roles: tuple[str, ...] = ()
    # 方法参数：(键, 默认值, 中文标签)，CLI 用 --param key=value 传入。
    # 默认值为 None 表示必填；为 NaN 表示可选（不传则不使用）。
    params: tuple[tuple[str, float | None, str], ...] = ()
    # 可变列数方法的列数范围（n_columns 为 None 时生效）
    min_columns: int = 1
    max_columns: int = 12
    # 多列方法是否按行成对对齐剔除缺失值（独立双样本检验应设为 False）
    align_rows: bool = True

    def column_requirement(self) -> str:
        """给 CLI / GUI 展示的列数要求。"""
        if self.n_columns is not None:
            return f"{self.n_columns} 列"
        return f"{self.min_columns}–{self.max_columns} 列"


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
    """多元线性回归（statsmodels OLS + 标准化系数 Beta + VIF 多重共线性诊断）。

    列约定：前 k 列为自变量 X1..Xk，最后 1 列为因变量 Y。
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

    kept_names: list[str] = []
    kept_arrays: list[np.ndarray] = []
    dropped_const: list[str] = []
    for raw_name, arr in x_raw_items:
        disp = clean_label(raw_name) or str(raw_name)
        vec = np.asarray(arr, dtype=float)
        if vec.size != n:
            raise ValueError("多元线性回归要求所有自变量与因变量按行对齐后长度一致")
        if np.ptp(vec) == 0:
            dropped_const.append(disp)
            continue
        kept_names.append(disp)
        kept_arrays.append(vec)

    p = len(kept_names)
    if p < 2:
        raise ValueError(
            "剔除常数列后有效自变量少于 2 列，无法执行多元线性回归（请改用一元「回归分析」或增加自变量）"
        )
    if n <= p + 1:
        raise ValueError(f"样本量 N={n} 不足，多元线性回归需要 N > 自变量数 + 1（至少 {p + 2} 行）")

    alpha = float(ctx.get("alpha", 0.05))
    x_mat = np.column_stack(kept_arrays)
    exog = sm.add_constant(x_mat, has_constant="add")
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
    for name, coef in zip(kept_names, params[1:]):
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
    for idx, name in enumerate(kept_names):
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

    sig_sorted = sorted(
        [it for it in coef_items if it["significant"]],
        key=lambda it: abs(it["t"]),
        reverse=True,
    )
    sig_names = [it["name"] for it in sig_sorted]

    metrics: dict = {
        "样本量 N": n,
        "自变量数": p,
        "回归方程": equation,
        "R²": round(r2, 6),
        "调整 R²": round(adj_r2, 6),
        "F 值": round(f_val, 4),
        "模型 P 值": f_p,
        "残差标准误": round(resid_se, 6),
        "最大 VIF": round(max_vif, 3),
        "显著因子": sig_names or ["无"],
    }
    if dropped_const:
        metrics["剔除常数列"] = dropped_const

    tables = [
        {
            "title": f"多元线性回归系数与共线性诊断表（因变量：{y_disp}，α={alpha}）",
            "columns": ["项", "系数 Coef", "标准误 SE", "标准化系数 Beta", "t 值", "P 值", "VIF", "显著性"],
            "rows": table_rows,
        }
    ]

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
            f"所选 {p} 个自变量对「{y_disp}」缺乏显著联合线性解释力。"
        )
    if max_vif >= 10.0:
        high_vif_cols = "、".join(it["name"] for it in coef_items if it["vif"] >= 10.0)
        conclusion += f" 注意：{high_vif_cols} 的方差膨胀因子 VIF ≥ 10（最大 {max_vif:.1f}），存在严重多重共线性。"
    elif max_vif >= 5.0:
        mid_vif_cols = "、".join(it["name"] for it in coef_items if it["vif"] >= 5.0)
        conclusion += f" 提示：{mid_vif_cols} 的 VIF ≥ 5（最大 {max_vif:.1f}），存在一定共线性。"

    chart_paths: list[str] = []
    if ctx.get("make_charts", True):
        df_resid = max(1, int(round(float(model.df_resid))))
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


def _round_or_none(value, digits: int = 6):
    return None if value is None else round(float(value), digits)


def _capability_level(cpk) -> str:
    if cpk is None:
        return "无法判断（缺少能力指数）"
    if cpk >= 1.33:
        return "过程能力充足（Cpk ≥ 1.33）"
    if cpk >= 1.0:
        return "过程能力勉强（1.00 ≤ Cpk < 1.33），建议改进"
    return "过程能力不足（Cpk < 1.00），需要立即改进"


def run_capability(bridge, columns: Mapping[str, np.ndarray], ctx: dict) -> dict:
    """过程能力分析（Minitab CAPA）：Cp/Cpk/Pp/Ppk/Cpm/PPM。"""
    name, values = next(iter(columns.items()))
    values = np.asarray(values, dtype=float)
    n = int(values.size)
    if n < 10:
        raise ValueError(f"过程能力分析建议至少 10 个数据（当前 {n} 个）")

    params = ctx.get("params", {})
    lsl = params.get("lsl")
    usl = params.get("usl")
    target = params.get("target")
    subgroup = int(round(params.get("subgroup") or 1))
    if lsl is None and usl is None:
        raise ValueError("过程能力分析至少需要提供规格下限 LSL 或规格上限 USL")
    if subgroup < 1:
        raise ValueError("子组大小必须 ≥ 1")

    bridge.set_column(values, 1)
    raw_metrics, raw = bridge.capability(
        1, lsl=lsl, usl=usl, target=target, subgroup=subgroup
    )
    cp = _round_or_none(raw_metrics.get("CP"))
    cpk = _round_or_none(raw_metrics.get("CPK"))
    pp = _round_or_none(raw_metrics.get("PP"))
    ppk = _round_or_none(raw_metrics.get("PPK"))
    cpm = _round_or_none(raw_metrics.get("CPM"))
    ppm_total = raw_metrics.get("PPMT")
    sd_within = _round_or_none(raw_metrics.get("SDT"))
    sd_overall = _round_or_none(raw_metrics.get("SDO"))
    mean = float(values.mean())

    metrics = {
        "样本量 N": n,
        "均值": round(mean, 6),
        "规格下限 LSL": lsl if lsl is not None else "未设置",
        "规格上限 USL": usl if usl is not None else "未设置",
        "组内标准差 SDT": sd_within,
        "整体标准差 SDO": sd_overall,
        "Cp": cp,
        "Cpk": cpk,
        "Pp": pp,
        "Ppk": ppk,
        "Cpm": cpm,
        "PPM 合计（预期）": None if ppm_total is None else int(round(ppm_total)),
        "子组大小": subgroup,
    }
    if target is not None:
        metrics["目标值"] = target

    level = _capability_level(cpk)
    center_note = ""
    if cp is not None and cpk is not None and cp - cpk > 0.2:
        center_note = " Cp 与 Cpk 差距较大，说明过程中心偏离规格中心。"
    conclusion = (
        f"{name} 的过程能力：Cp = {fmt_num(cp) if cp is not None else '—'}，"
        f"Cpk = {fmt_num(cpk) if cpk is not None else '—'}，"
        f"Pp = {fmt_num(pp) if pp is not None else '—'}，"
        f"Ppk = {fmt_num(ppk) if ppk is not None else '—'}。"
        f"{level}。{center_note}"
    )
    if metrics["PPM 合计（预期）"] is not None:
        conclusion += f"预期不良率约 {metrics['PPM 合计（预期）']} PPM。"

    chart_paths = []
    if ctx.get("make_charts", True):
        chart_paths.extend(
            charts.capability_figures(
                values,
                {
                    "column": name,
                    "lsl": lsl,
                    "usl": usl,
                    "target": target,
                    "mean": mean,
                    "sd_within": sd_within,
                    "sd_overall": sd_overall,
                    "cp": cp,
                    "cpk": cpk,
                    "pp": pp,
                    "ppk": ppk,
                    "cpm": cpm,
                },
                Path(ctx["chart_dir"]),
            )
        )

    return {"metrics": metrics, "conclusion": conclusion, "charts": chart_paths, "raw": raw}


def _control_chart_result(data: dict, name: str, ctx: dict, filename: str) -> dict:
    """把桥接层返回的控制图数据整理成结果（两张图 + 8 条判异规则）。"""
    points = data["points"]
    series_1 = [row[0] for row in points]
    series_2 = [row[1] if len(row) > 1 else None for row in points]
    cl1, cl2 = data["center"][0], data["center"][1]
    lcl1, ucl1, lcl2, ucl2 = data["limits"][:4]
    subgroup = data.get("subgroup", 1)
    chart_type = data.get("chart", "Xbar-R")

    sigma_1 = spc.estimate_sigma(cl1, ucl1, lcl1)
    sigma_2 = spc.estimate_sigma(cl2, ucl2, lcl2)
    rules_top = spc.detect_rules(series_1, cl1, sigma_1, ucl1, lcl1)
    rules_bottom = spc.detect_rules(series_2, cl2, sigma_2, ucl2, lcl2)
    out_1 = rules_top.get(1, [])
    out_2 = rules_bottom.get(1, [])
    rule_lines_top = spc.describe_violations(rules_top)
    rule_lines_bottom = spc.describe_violations(rules_bottom)
    triggered_rules = sorted(set(rules_top) | set(rules_bottom))

    if chart_type == "Xbar-R":
        labels = ("Xbar 中心线", "R 中心线", "Xbar UCL", "Xbar LCL", "R UCL", "R LCL")
        x_label, r_label = "Xbar 图超限点数", "R 图超限点数"
        top_label, bottom_label = "Xbar 图", "R 图"
    else:
        labels = ("I 中心线", "MR 中心线", "I UCL", "I LCL", "MR UCL", "MR LCL")
        x_label, r_label = "I 图超限点数", "MR 图超限点数"
        top_label, bottom_label = "I 图", "MR 图"

    metrics = {
        "样本量 N": len(points) * subgroup,
        "子组数": len(points),
        "子组大小": subgroup,
        labels[0]: round(float(cl1), 6),
        labels[1]: round(float(cl2), 6),
        labels[2]: round(float(ucl1), 6),
        labels[3]: round(float(lcl1), 6),
        labels[4]: round(float(ucl2), 6),
        labels[5]: round(float(lcl2), 6),
        x_label: out_1,
        r_label: out_2,
        f"{top_label}判异规则": rule_lines_top,
        f"{bottom_label}判异规则": rule_lines_bottom,
        "触发判异规则": [f"规则{rule}" for rule in triggered_rules],
    }

    if not triggered_rules:
        conclusion = (
            f"{name} 的 {chart_type} 控制图：未触发 8 条判异规则中的任何一条，"
            "过程可视为统计受控。"
        )
    else:
        top_points = sorted({point for points in rules_top.values() for point in points})
        bottom_points = sorted({point for points in rules_bottom.values() for point in points})
        conclusion = (
            f"{name} 的 {chart_type} 控制图触发 {len(triggered_rules)} 类判异规则"
            f"（{'、'.join(f'规则{rule}' for rule in triggered_rules)}），"
            "提示存在特殊原因变异，需要排查。"
            f" 上图涉及 {len(top_points)} 个点、下图涉及 {len(bottom_points)} 个点，"
            "详细规则与点号见统计结果中的判异规则列表。"
        )

    chart_paths = []
    if ctx.get("make_charts", True):
        chart_data = dict(data)
        chart_data["violations"] = {"top": rules_top, "bottom": rules_bottom}
        chart_paths.extend(
            charts.control_chart_figures(
                chart_data,
                {"column": name, "chart": chart_type},
                Path(ctx["chart_dir"]),
            )
        )
    raw = "\n".join(
        [
            f"中心线: {data['center']}",
            f"控制限: {data['limits']}",
            "判异（上图）: " + ("；".join(rule_lines_top) if rule_lines_top else "无"),
            "判异（下图）: " + ("；".join(rule_lines_bottom) if rule_lines_bottom else "无"),
        ]
    )
    return {"metrics": metrics, "conclusion": conclusion, "charts": chart_paths, "raw": raw}


def run_xbar_r(bridge, columns: Mapping[str, np.ndarray], ctx: dict) -> dict:
    """Xbar-R 控制图（Minitab XRCHART，子组在连续行内）。"""
    name, values = next(iter(columns.items()))
    values = np.asarray(values, dtype=float)
    n = int(values.size)
    subgroup = int(round(ctx.get("params", {}).get("subgroup") or 5))
    if subgroup < 2:
        raise ValueError("Xbar-R 控制图的子组大小必须 ≥ 2")
    if n < subgroup * 2:
        raise ValueError(
            f"数据量 {n} 不足以形成至少 2 个大小为 {subgroup} 的子组"
        )
    bridge.set_column(values, 1)
    data = bridge.xbar_r(1, subgroup)
    return _control_chart_result(data, name, ctx, "xbar_r.png")


def run_imr(bridge, columns: Mapping[str, np.ndarray], ctx: dict) -> dict:
    """I-MR 控制图（Minitab IMRCHART，单值-移动极差）。"""
    name, values = next(iter(columns.items()))
    values = np.asarray(values, dtype=float)
    n = int(values.size)
    if n < 3:
        raise ValueError(f"I-MR 控制图至少需要 3 个数值（当前 {n} 个）")
    bridge.set_column(values, 1)
    data = bridge.imr(1)
    return _control_chart_result(data, name, ctx, "imr.png")


def _clean_label(value) -> str:
    """把分类值格式化成干净标签（1.0 → "1"）。"""
    text = str(value).strip()
    if text.endswith(".0") and text[:-2].lstrip("-").isdigit():
        return text[:-2]
    return text


def _encode_categories(values) -> tuple[list[int], dict[str, int]]:
    """把分类值编码为 1..K 的整数（Minitab GAGERR 的部件/操作员列）。"""
    mapping: dict[str, int] = {}
    codes: list[int] = []
    for value in values:
        label = _clean_label(value)
        if label not in mapping:
            mapping[label] = len(mapping) + 1
        codes.append(mapping[label])
    return codes, mapping


def _gage_level(pct_grr):
    if pct_grr is None:
        return "无法判定测量系统能力"
    if pct_grr < 10:
        return "测量系统良好（%GRR < 10%）"
    if pct_grr <= 30:
        return "测量系统可接受（10% ≤ %GRR ≤ 30%），视应用与成本决定是否改进"
    return "测量系统不可接受（%GRR > 30%），需要改进"


def run_gage_rr(bridge, columns: Mapping[str, np.ndarray], ctx: dict) -> dict:
    """测量系统分析：交叉 Gage R&R（Minitab GAGERR，ANOVA 法）。

    输入为长表 3 列：部件、操作员、测量值（部件/操作员可为文本或数字）。
    """
    names = list(columns.keys())
    if len(names) < 3:
        raise ValueError("Gage R&R 需要 3 列数据：部件、操作员、测量值")

    part_name, oper_name, response_name = names[0], names[1], names[2]
    part_values = [_clean_label(value) for value in columns[part_name]]
    oper_values = [_clean_label(value) for value in columns[oper_name]]
    measurements = np.asarray(columns[response_name], dtype=float)
    n = int(measurements.size)
    if n < 6:
        raise ValueError(f"Gage R&R 数据量太少（当前 {n} 行）")

    part_labels = list(dict.fromkeys(part_values))
    oper_labels = list(dict.fromkeys(oper_values))
    if len(part_labels) < 2:
        raise ValueError("Gage R&R 至少需要 2 个部件")
    if len(oper_labels) < 2:
        raise ValueError("Gage R&R 至少需要 2 个操作员")

    counts: dict[tuple[str, str], int] = {}
    for part, oper in zip(part_values, oper_values):
        counts[(part, oper)] = counts.get((part, oper), 0) + 1
    if len(counts) != len(part_labels) * len(oper_labels):
        raise ValueError("数据不完整：每个操作员都必须测量每个部件（交叉设计）")
    trial_counts = set(counts.values())
    if len(trial_counts) != 1:
        raise ValueError("数据不平衡：每个 部件×操作员 组合的重复测量次数必须相同")
    trials = trial_counts.pop()
    if trials < 2:
        raise ValueError("每个 部件×操作员 组合至少需要 2 次重复测量")

    part_codes, _part_map = _encode_categories(part_values)
    oper_codes, _oper_map = _encode_categories(oper_values)
    bridge.set_columns({1: part_codes, 2: oper_codes, 3: measurements.tolist()})

    studyvar = float(ctx.get("params", {}).get("studyvar") or 6.0)
    data, raw = bridge.gage_rr(1, 2, 3, studyvar=studyvar)

    total = data["Total Gage R&R"]
    repeatability = data["Repeatability"]
    reproducibility = data["Reproducibility"]
    part_to_part = data["Part-to-Part"]
    total_variation = data["Total Variation"]
    ndc = data.get("distinct_categories")

    def rounded(entry, key, digits=6):
        value = entry.get(key)
        return None if value is None else round(float(value), digits)

    pct_grr = rounded(total, "pct_study_var")
    pct_contrib = rounded(total, "pct_contribution")
    metrics = {
        "部件数": len(part_labels),
        "操作员数": len(oper_labels),
        "重复测量次数": trials,
        "测量次数 N": n,
        "合计量具 R&R（SD）": rounded(total, "sd"),
        "%贡献（GRR）": pct_contrib,
        "%研究变异（GRR）": pct_grr,
        "重复性（SD）": rounded(repeatability, "sd"),
        "%贡献（重复性）": rounded(repeatability, "pct_contribution"),
        "再现性（SD）": rounded(reproducibility, "sd"),
        "%贡献（再现性）": rounded(reproducibility, "pct_contribution"),
        "部件间（SD）": rounded(part_to_part, "sd"),
        "%贡献（部件间）": rounded(part_to_part, "pct_contribution"),
        "合计变异（SD）": rounded(total_variation, "sd"),
        "可区分类别数 NDC": None if ndc is None else int(round(float(ndc))),
        "研究变异倍数": studyvar,
    }

    rep_sd = repeatability.get("sd") or 0.0
    repro_sd = reproducibility.get("sd") or 0.0
    if rep_sd > repro_sd * 1.5:
        focus = "重复性占比明显更大，问题主要在量具/测量方法（设备、夹具、读数方式）。"
    elif repro_sd > rep_sd * 1.5:
        focus = "再现性占比明显更大，问题主要在操作员之间的一致性（培训、操作规范）。"
    else:
        focus = "重复性与再现性接近，需要同时改善量具和操作一致性。"

    ndc_text = "未知" if ndc is None else f"{int(round(float(ndc)))}"
    conclusion = (
        f"{part_name} × {oper_name} 的 Gage R&R（ANOVA 法，"
        f"{len(part_labels)} 部件 × {len(oper_labels)} 操作员 × {trials} 次）："
        f"%GRR = {fmt_num(pct_grr)}%，NDC = {ndc_text}。{_gage_level(pct_grr)}。"
        f"{focus}"
    )

    chart_paths = []
    if ctx.get("make_charts", True):
        measurements_by_operator: dict[str, list[float]] = {label: [] for label in oper_labels}
        for value, oper in zip(measurements, oper_values):
            measurements_by_operator[oper].append(float(value))
        means_by_part: dict[str, dict[int, float]] = {}
        for oper in oper_labels:
            means: dict[int, float] = {}
            for part in part_labels:
                values = [
                    float(m)
                    for m, p, o in zip(measurements, part_values, oper_values)
                    if p == part and o == oper
                ]
                means[_part_map[part]] = float(np.mean(values))
            means_by_part[oper] = means
        components = {
            "repeatability": repeatability.get("pct_contribution") or 0.0,
            "reproducibility": reproducibility.get("pct_contribution") or 0.0,
            "part_to_part": part_to_part.get("pct_contribution") or 0.0,
        }
        chart_paths.extend(
            charts.gage_rr_figures(
                measurements_by_operator,
                means_by_part,
                components,
                {
                    "column": response_name,
                    "pct_grr": pct_grr or 0.0,
                    "ndc": ndc_text,
                },
                Path(ctx["chart_dir"]),
            )
        )

    return {"metrics": metrics, "conclusion": conclusion, "charts": chart_paths, "raw": raw}


# ---------------------------------------------------------------------------
# 方法注册表：GUI / CLI / Agent 共用
# 后续扩展示例（按路线图顺序）：
#   "相关性分析": MethodSpec(..., engine="python", n_columns=2, runner=run_correlation)
#   "回归分析":   MethodSpec(..., engine="python", n_columns=2, runner=run_regression)
#   "过程能力分析": MethodSpec(..., engine="minitab", n_columns=1, runner=run_capability)
# ---------------------------------------------------------------------------
METHODS: dict[str, MethodSpec] = {
    "描述性统计": MethodSpec(
        label="描述性统计",
        engine="minitab",
        n_columns=1,
        runner=run_describe,
        column_roles=("测量值",),
        description="调用 Minitab DESCRIBE，输出 N/N*/均值/标准误/标准差/四分位数/极值，"
        "并生成直方图、箱线图、运行图。",
    ),
    "正态性检验": MethodSpec(
        label="正态性检验",
        engine="minitab",
        n_columns=1,
        runner=run_normality,
        column_roles=("待检验变量",),
        description="调用 Minitab Anderson-Darling 正态性检验并读取 P 值（兼容 <0.005），"
        "生成直方图+正态拟合、Q-Q 图、箱线图。",
    ),
    "相关性分析": MethodSpec(
        label="相关性分析",
        engine="python",
        n_columns=2,
        runner=run_correlation,
        column_roles=("X（解释变量）", "Y（响应变量）"),
        description="Python 计算 Pearson / Spearman 相关系数与显著性（第 1 列为 X、第 2 列为 Y），"
        "生成散点+线性拟合图。",
    ),
    "回归分析": MethodSpec(
        label="回归分析",
        engine="python",
        n_columns=2,
        runner=run_linear_regression,
        column_roles=("X（预测变量）", "Y（响应变量）"),
        description="Python（statsmodels OLS）一元线性回归：回归方程、R²、系数显著性，"
        "生成散点+95% 置信带、残差图、残差 Q-Q 图。",
    ),
    "多元线性回归": MethodSpec(
        label="多元线性回归",
        engine="python",
        n_columns=None,
        min_columns=3,
        max_columns=16,
        runner=run_multiple_regression,
        column_roles=("自变量 X（多选，2–15 列）", "因变量 Y"),
        description="Python（statsmodels OLS）多因素线性回归：联合拟合多个自变量 X 对因变量 Y 的偏回归系数、"
        "标准化系数 Beta 与共线性方差膨胀因子 VIF，识别剔除共线性后的独立显著因子。",
    ),
    "单样本 t 检验": MethodSpec(
        label="单样本 t 检验",
        engine="python",
        n_columns=1,
        runner=run_one_sample_t,
        column_roles=("样本测量值",),
        params=(("popmean", 0.0, "原假设均值 μ0"),),
        description="样本均值是否显著等于 μ0（默认 μ0=0，可用 --param popmean=... 修改），"
        "输出 t/P、95% 置信区间，生成直方图+参考线。",
    ),
    "双样本 t 检验": MethodSpec(
        label="双样本 t 检验",
        engine="python",
        n_columns=2,
        runner=run_two_sample_t,
        column_roles=("样本组 A", "样本组 B"),
        align_rows=False,
        description="Welch 双样本 t 检验（不假设方差齐，支持两组样本量不等）：第 1、2 列分别为两组独立数据，"
        "输出均值差、t/P、差值置信区间，生成箱线+散点图。",
    ),
    "配对 t 检验": MethodSpec(
        label="配对 t 检验",
        engine="python",
        n_columns=2,
        runner=run_paired_t,
        column_roles=("配对前", "配对后"),
        description="配对 t 检验：第 1 列为处理前、第 2 列为处理后，按行配对，"
        "输出差值均值、t/P、差值置信区间，生成差值分布+配对连线图。",
    ),
    "单因素方差分析": MethodSpec(
        label="单因素方差分析",
        engine="python",
        n_columns=2,
        runner=run_anova,
        column_kinds=("numeric", "category"),
        column_roles=("响应变量", "分组变量"),
        description="单因素 ANOVA（长表格式）：第 1 列为数值响应，第 2 列为分组（文本或数字），"
        "输出 F/P、效应量 η²、Levene 方差齐性检验及 Tukey HSD 事后多重比较，生成分组箱线+散点图。",
    ),
    "Mann-Whitney U 检验": MethodSpec(
        label="Mann-Whitney U 检验",
        engine="python",
        n_columns=2,
        runner=run_mann_whitney,
        column_roles=("样本组 A", "样本组 B"),
        align_rows=False,
        description="两独立样本非参数检验（不依赖正态假设，支持两组样本量不等）：比较两组中位数/分布位置差异，"
        "输出 U 统计量、P 值与秩双列相关效应量 r，生成箱线+散点图。",
    ),
    "Kruskal-Wallis 检验": MethodSpec(
        label="Kruskal-Wallis 检验",
        engine="python",
        n_columns=2,
        runner=run_kruskal_wallis,
        column_kinds=("numeric", "category"),
        column_roles=("响应变量", "分组变量"),
        description="多组非参数比较（长表格式，单因素 ANOVA 的非参数替代）：第 1 列为数值响应，第 2 列为分组，"
        "输出 H 统计量、P 值与效应量 ε²，生成分组箱线+散点图。",
    ),
    "过程能力分析": MethodSpec(
        label="过程能力分析",
        engine="minitab",
        n_columns=1,
        runner=run_capability,
        column_roles=("过程测量值",),
        params=(
            ("lsl", float("nan"), "规格下限 LSL（可选）"),
            ("usl", float("nan"), "规格上限 USL（可选）"),
            ("target", float("nan"), "目标值（可选）"),
            ("subgroup", 1.0, "子组大小"),
        ),
        description="Minitab CAPA：Cp/Cpk/Pp/Ppk/Cpm/PPM（规格限、目标值、子组大小用参数设置），"
        "生成分布+规格限图和能力指数条形图。",
    ),
    "控制图（Xbar-R）": MethodSpec(
        label="控制图（Xbar-R）",
        engine="minitab",
        n_columns=1,
        runner=run_xbar_r,
        column_roles=("过程测量值（按行组成子组）",),
        params=(("subgroup", 5.0, "子组大小"),),
        description="Minitab XRCHART：按连续行划分子组，输出 Xbar 图 / R 图的中心线与控制限、"
        "超限点，生成双面板控制图。",
    ),
    "控制图（I-MR）": MethodSpec(
        label="控制图（I-MR）",
        engine="minitab",
        n_columns=1,
        runner=run_imr,
        column_roles=("过程测量值",),
        description="Minitab IMRCHART：单值-移动极差控制图，输出 I 图 / MR 图中心线与控制限、"
        "8 条判异规则，生成双面板控制图。",
    ),
    "测量系统分析（Gage R&R）": MethodSpec(
        label="测量系统分析（Gage R&R）",
        engine="minitab",
        n_columns=3,
        runner=run_gage_rr,
        column_kinds=("category", "category", "numeric"),
        column_roles=("部件", "操作员", "测量值"),
        params=(("studyvar", 6.0, "研究变异倍数"),),
        description="Minitab GAGERR（ANOVA 法）：长表 3 列（部件、操作员、测量值），"
        "输出 %GRR、重复性/再现性、可区分类别数 NDC，生成方差分量/操作员/部件均值三联图。",
    ),
    "DOE 试验分析": MethodSpec(
        label="DOE 试验分析",
        engine="python",
        n_columns=None,
        min_columns=3,
        max_columns=12,
        runner=run_doe_analysis,
        description="2 水平全因子/部分因子设计分析（Python OLS）：因子列在前、响应列在最后，"
        "自动编码 ±1/0 因子，输出效应、ANOVA、曲率与失拟检验，"
        "生成 Pareto、主效应与交互作用图。",
    ),
}


def get_method(label: str) -> MethodSpec:
    try:
        return METHODS[label]
    except KeyError as exc:
        available = "、".join(METHODS)
        raise KeyError(f"未知的分析方法：{label}。可选：{available}") from exc


def method_labels() -> list[str]:
    return list(METHODS)


def method_infos() -> list[dict]:
    return [
        {
            "label": spec.label,
            "engine": spec.engine,
            "n_columns": spec.n_columns,
            "column_roles": list(spec.column_roles),
            "description": spec.description,
        }
        for spec in METHODS.values()
    ]
