# -*- coding: utf-8 -*-
"""DOE 数据分析：2 水平因子设计的效应、ANOVA、曲率与失拟检验。

输入约定
--------
- 因子列在前，响应列在最后（至少 2 个因子 + 1 个响应）；
- 因子列可以是 -1/+1（含中心点 0）的编码值，也可以是任意两水平原始值；
  若因子有三个水平，中间水平必须等于低/高水平的中心值，分析前自动编码为
  -1/0/+1，报告里保留原始水平；
- 响应列必须是数值列；缺失行在 ``analysis_core`` 中已按行剔除。

模型与检验
----------
- 默认模型为主效应 + 二阶交互；若设计分辨度不足（二阶交互不能同时估计），
  自动退化为仅主效应并在报告中说明；
- ANOVA 使用 statsmodels 的 Type II 平方和（平衡正交设计下与 Minitab 一致）；
- 有仿行时计算纯误差与失拟检验；有中心点时检验曲率；
- 无足够残差自由度时（饱和设计），Pareto 图改用 Lenth PSE 误差界限。
"""
from __future__ import annotations

import itertools
import logging
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats
import statsmodels.api as sm
import statsmodels.formula.api as smf

from . import charts
from .common import fmt_num

log = logging.getLogger(__name__)

# 设计表自带的辅助列，自动识别因子时应跳过
_LAYOUT_COLUMNS = {
    "标准序",
    "运行序",
    "中心点",
    "区组",
    "stdorder",
    "runorder",
    "centerpt",
    "blocks",
    "block",
}


def _p_text(value) -> str:
    """P 值的展示文本（保留 <0.001 的写法）。"""
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not np.isfinite(number):
        return "—"
    if number < 0.001:
        return "<0.001"
    return f"{number:.4g}"


def _number(value, digits: int = 6):
    """把 numpy 数值转成可 JSON 序列化的 float；非有限值返回 None。"""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(number):
        return None
    return round(number, digits)


def _cell(value):
    """表格单元格：None 用长横线占位。"""
    return "—" if value is None else value


def detect_doe_columns(df: pd.DataFrame) -> dict:
    """从工作表自动识别 DOE 因子列与响应列（供 GUI 预填）。

    只把"同时出现 -1 和 +1"的数值列识别为编码因子列；两水平原始值列
    （例如 20/40）无法与普通数值列区分，需要用户在界面上手动选择。
    """
    numeric_columns: list[str] = []
    factor_candidates: list[str] = []
    for index in range(df.shape[1]):
        name = str(df.columns[index])
        series = pd.to_numeric(df.iloc[:, index], errors="coerce").dropna()
        if series.empty:
            continue
        numeric_columns.append(name)
        if name.strip().lower() in _LAYOUT_COLUMNS:
            continue
        levels = set(np.round(series.to_numpy(dtype=float), 9).tolist())
        if levels in ({-1.0, 1.0}, {-1.0, 0.0, 1.0}):
            factor_candidates.append(name)

    response = None
    for candidate in ("响应", "响应值", "Response", "Y"):
        if candidate in numeric_columns:
            response = candidate
            break
    if response is None:
        remaining = [name for name in numeric_columns if name not in factor_candidates]
        if remaining:
            response = remaining[-1]
        elif numeric_columns:
            response = numeric_columns[-1]

    return {
        "numeric_columns": numeric_columns,
        "factor_candidates": factor_candidates,
        "response": response,
    }


def _code_factor(name: str, values: np.ndarray) -> tuple[np.ndarray, dict]:
    """把一个因子编码为 -1/0/+1，并返回原始水平信息。

    - 已经是 {-1, +1} 或 {-1, 0, +1} 的列直接使用；
    - 两水平原始值映射到 -1/+1（低水平 → -1，高水平 → +1）；
    - 三水平原始值要求中间水平是中心值，映射到 -1/0/+1。
    """
    values = np.asarray(values, dtype=float)
    unique = np.unique(values)
    rounded = np.round(unique, 9)
    level_set = set(rounded.tolist())

    if unique.size < 2:
        raise ValueError(f"因子 {name} 只有一个水平，无法进行 DOE 分析")
    if unique.size > 3:
        raise ValueError(
            f"因子 {name} 有 {unique.size} 个不同水平，当前只支持 2 水平设计"
            "（可带一个中心水平）"
        )

    tolerance = max(abs(float(rounded[-1] - rounded[0])) * 1e-6, 1e-9)

    def matches(level: float) -> np.ndarray:
        return np.isclose(values, level, rtol=0.0, atol=tolerance)

    if level_set in ({-1.0, 1.0}, {-1.0, 0.0, 1.0}):
        coding = {
            "low": -1.0,
            "high": 1.0,
            "mid": 0.0 if 0.0 in level_set else None,
            "coded": True,
        }
        return values.copy(), coding

    low, high = float(rounded[0]), float(rounded[-1])
    if unique.size == 2:
        coded = np.where(matches(low), -1.0, 1.0)
        return coded, {"low": low, "high": high, "mid": None, "coded": False}

    mid = float(rounded[1])
    midpoint = (low + high) / 2.0
    if abs(mid - midpoint) > max(abs(high - low) * 1e-6, 1e-9):
        raise ValueError(
            f"因子 {name} 的三个水平 {unique.tolist()} 不是等间距的，"
            "无法按中心点设计编码"
        )
    coded = np.where(matches(low), -1.0, np.where(matches(high), 1.0, 0.0))
    return coded, {"low": low, "high": high, "mid": mid, "coded": False}


def _select_terms(
    factor_names: list[str], coded: np.ndarray, n_runs: int
) -> tuple[list[dict], list[str]]:
    """选择可估计的模型项：主效应优先，其次整组二阶交互。

    二阶交互只有在全部项都能同时估计时才纳入；否则（分辨度 III/IV 的部分
    因子设计）只保留主效应，避免把别名结构误当成可解释的交互作用。
    """
    base = np.ones((n_runs, 1))
    selected: list[dict] = []
    notes: list[str] = []

    current_rank = 1
    for index, name in enumerate(factor_names):
        vector = coded[:, index]
        trial = np.column_stack([base, *[term["values"] for term in selected], vector])
        rank = int(np.linalg.matrix_rank(trial))
        if rank > current_rank:
            selected.append({"label": name, "values": vector, "factors": (index,)})
            current_rank = rank

    missing_mains = len(selected) < len(factor_names)
    if missing_mains:
        notes.append("部分主效应不可估计（设计秩不足）")

    if len(factor_names) >= 2:
        pair_defs = [
            (i, j, coded[:, i] * coded[:, j])
            for i, j in itertools.combinations(range(len(factor_names)), 2)
        ]
        full = np.column_stack(
            [
                base,
                *[term["values"] for term in selected],
                *[vector for _, _, vector in pair_defs],
            ]
        )
        full_rank = int(np.linalg.matrix_rank(full))
        expected = 1 + len(selected) + len(pair_defs)
        if full_rank == expected and n_runs >= full_rank:
            for i, j, vector in pair_defs:
                selected.append(
                    {
                        "label": f"{factor_names[i]}×{factor_names[j]}",
                        "values": vector,
                        "factors": (i, j),
                    }
                )
        else:
            notes.append("二阶交互不可估计（设计分辨度不足），模型仅包含主效应")

    return selected, notes


def _lenth_margin(effects: list[float], alpha: float) -> tuple[float | None, str]:
    """无残差自由度时，用 Lenth PSE 估计效应显著性界限。"""
    magnitudes = np.abs(np.asarray([value for value in effects if value is not None], dtype=float))
    if magnitudes.size == 0:
        return None, "无效应可检验"
    s0 = 1.5 * float(np.median(magnitudes))
    if s0 <= 0:
        return 0.0, "Lenth PSE = 0（效应全为 0）"
    subset = magnitudes[magnitudes < 2.5 * s0]
    pse = 1.5 * float(np.median(subset)) if subset.size else s0
    df = max(magnitudes.size / 3.0, 1.0)
    critical = float(scipy_stats.t.ppf(1.0 - alpha / 2.0, df))
    margin = critical * pse
    return margin, (
        f"Lenth 误差界限 {fmt_num(margin)}（PSE = {fmt_num(pse)}，df = {df:.2f}）"
    )


def _group_replicates(coded: np.ndarray) -> dict[tuple, list[int]]:
    """按因子组合分组，用于纯误差与失拟检验。"""
    groups: dict[tuple, list[int]] = {}
    for index, row in enumerate(np.round(coded, 9)):
        groups.setdefault(tuple(row.tolist()), []).append(index)
    return groups


def _main_effects(coded: np.ndarray, y: np.ndarray, factor_names: list[str]) -> dict:
    """各因子在 -1/0/+1 水平上的响应均值。"""
    result: dict[str, dict[float, float]] = {}
    for index, name in enumerate(factor_names):
        levels: dict[float, float] = {}
        for level in (-1.0, 0.0, 1.0):
            mask = np.isclose(coded[:, index], level, rtol=0.0, atol=1e-9)
            if mask.any():
                levels[level] = float(y[mask].mean())
        if levels:
            result[name] = levels
    return result


def _interaction_means(coded: np.ndarray, y: np.ndarray, term: dict) -> dict:
    """一对因子的 2×2 交互作用单元格均值。"""
    i, j = term["factors"]
    data: dict[tuple[float, float], float] = {}
    for a_level in (-1.0, 1.0):
        for b_level in (-1.0, 1.0):
            mask = np.isclose(coded[:, i], a_level, atol=1e-9) & np.isclose(
                coded[:, j], b_level, atol=1e-9
            )
            if mask.any():
                data[(a_level, b_level)] = float(y[mask].mean())
    return data


def run_doe_analysis(bridge, columns, ctx: dict) -> dict:
    """DOE 分析 runner：效应、ANOVA、曲率/失拟 + 三张图。"""
    names = list(columns)
    if len(names) < 3:
        raise ValueError("DOE 试验分析至少需要 2 个因子列和 1 个响应列")

    response_name = names[-1]
    factor_names = names[:-1]
    y = np.asarray(columns[response_name], dtype=float)
    raw_factors = {
        name: np.asarray(columns[name], dtype=float) for name in factor_names
    }
    n_total = int(y.size)
    if n_total < 4:
        raise ValueError(f"DOE 试验分析至少需要 4 次有效运行（当前 {n_total} 次）")
    if np.ptp(y) == 0:
        raise ValueError(f"响应列 {response_name} 没有变异，无法分析")

    coded_columns = []
    coding_info: dict[str, dict] = {}
    for name in factor_names:
        coded, info = _code_factor(name, raw_factors[name])
        coded_columns.append(coded)
        coding_info[name] = info
    coded = np.column_stack(coded_columns)

    # 剔除响应或因子中的非有限值（Excel 里偶发的 inf 等）
    finite = np.isfinite(y) & np.all(np.isfinite(coded), axis=1)
    removed = int((~finite).sum())
    if removed:
        y = y[finite]
        coded = coded[finite]
    n = int(y.size)
    if n < 4:
        raise ValueError(f"剔除无效数据后只剩 {n} 次运行，无法进行 DOE 分析")

    center_mask = np.all(np.isclose(coded, 0.0, atol=1e-9), axis=1)
    center_count = int(center_mask.sum())

    terms, notes = _select_terms(factor_names, coded, n)
    if not terms:
        raise ValueError("没有可估计的模型项：请检查因子列是否为不同的两水平列")

    # 有中心点时把"中心点指示变量"作为曲率项纳入模型：曲率检验的误差项
    # 因此是中心点内部的纯误差，而不是被曲率本身放大的残差（与 Minitab 一致）。
    fit_terms = list(terms)
    if 0 < center_count < n:
        fit_terms.append(
            {
                "label": "曲率",
                "values": center_mask.astype(float),
                "factors": (),
            }
        )

    # statsmodels 0.15 的 anova_lm 只支持公式模型；项名换成安全的 x1..xk 后映射回中文。
    term_keys = [f"x{index + 1}" for index in range(len(fit_terms))]
    key_to_label = dict(zip(term_keys, [term["label"] for term in fit_terms]))
    design = pd.DataFrame({"y": y})
    for key, term in zip(term_keys, fit_terms):
        design[key] = term["values"]
    with warnings.catch_warnings():
        # 饱和设计（df_resid = 0）下 bse/p 值必然是 NaN，提前屏蔽除零警告
        warnings.simplefilter("ignore", RuntimeWarning)
        model = smf.ols("y ~ " + " + ".join(term_keys), data=design).fit()
        # 预先计算并缓存依赖残差自由度的统计量，避免后续访问重复触发警告
        for attribute in (
            "bse",
            "tvalues",
            "pvalues",
            "rsquared",
            "rsquared_adj",
            "mse_resid",
            "ssr",
        ):
            getattr(model, attribute)
    df_resid = int(round(model.df_resid)) if np.isfinite(model.df_resid) else 0
    alpha = float(ctx.get("alpha", 0.05))

    def model_value(attr, key):
        try:
            return _number(getattr(model, attr)[key])
        except (KeyError, TypeError, ValueError):
            return None

    # ---------- 效应与系数 ----------
    effect_rows: list[dict] = []
    for key, term in zip(term_keys, terms):  # 曲率项不进效应表
        label = term["label"]
        coefficient = model_value("params", key)
        std_error = model_value("bse", key)
        t_value = model_value("tvalues", key)
        p_value = model_value("pvalues", key)
        effect = None if coefficient is None else 2.0 * coefficient
        effect_rows.append(
            {
                "label": label,
                "effect": effect,
                "coef": coefficient,
                "se": std_error,
                "t": t_value,
                "p": p_value,
            }
        )

    top_effects = sorted(
        effect_rows,
        key=lambda row: abs(row["effect"]) if row["effect"] is not None else -1.0,
        reverse=True,
    )

    # 显著性：有残差自由度时用模型 P 值；饱和设计用 Lenth 界限
    if df_resid > 0:
        t_critical = float(scipy_stats.t.ppf(1.0 - alpha / 2.0, df_resid))
        pareto_items = [
            (row["label"], abs(row["t"]))
            for row in effect_rows
            if row["t"] is not None
        ]
        threshold = t_critical
        threshold_label = f"t 临界值 {t_critical:.4g}（α={alpha}，df={df_resid}）"
        x_label = "标准化效应 |t|"
        significant = [
            row["label"]
            for row in effect_rows
            if row["p"] is not None and row["p"] <= alpha
        ]
    else:
        margin, margin_text = _lenth_margin(
            [row["effect"] for row in effect_rows], alpha
        )
        threshold_label = margin_text
        x_label = "效应绝对值"
        if margin is None:
            pareto_items = []
            threshold = 0.0
            significant = []
        else:
            pareto_items = [
                (row["label"], abs(row["effect"]))
                for row in effect_rows
                if row["effect"] is not None
            ]
            threshold = margin
            significant = [
                row["label"]
                for row in effect_rows
                if row["effect"] is not None and abs(row["effect"]) >= threshold
            ]
        notes.append(
            "模型无残差自由度（饱和设计），显著性按 Lenth PSE 界限判断"
        )

    # ---------- ANOVA 表 ----------
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        if df_resid > 0:
            try:
                anova = sm.stats.anova_lm(model, typ=2)
            except Exception as exc:  # noqa: BLE001 - typ=2 失败时退回 typ=1
                log.warning("Type II ANOVA 失败，改用 Type I：%s", exc)
                anova = sm.stats.anova_lm(model, typ=1)
        else:
            # 饱和设计没有残差自由度，Type II 检验无定义，只输出平方和
            anova = sm.stats.anova_lm(model, typ=1)

    anova_rows = []
    for source, row in anova.iterrows():
        raw_name = str(source)
        if raw_name.lower() == "residual":
            name = "残差"
        elif raw_name == "Intercept":
            name = "截距"
        else:
            name = key_to_label.get(raw_name, raw_name)
        degrees = _number(row.get("df"), 4)
        sum_squares = _number(row.get("sum_sq"))
        mean_squares = _number(row.get("mean_sq"))
        if mean_squares is None and degrees and sum_squares is not None:
            # statsmodels 的 Type II 表不返回 mean_sq 列，按 SS/df 补算
            mean_squares = _number(sum_squares / degrees)
        anova_rows.append(
            [
                name,
                _cell(degrees),
                _cell(sum_squares),
                _cell(mean_squares),
                _cell(_number(row.get("F"))),
                _p_text(row.get("PR(>F)")),
            ]
        )

    # ---------- 纯误差 / 失拟 ----------
    groups = _group_replicates(coded)
    df_pure = sum(len(indices) - 1 for indices in groups.values())
    ss_pure = sum(
        float(((y[indices] - y[indices].mean()) ** 2).sum())
        for indices in groups.values()
        if len(indices) > 1
    )
    lof_p = None
    lof_text = "无重复运行，无法估计纯误差与失拟"
    lof_rows = []
    if df_pure > 0:
        sse = float(model.ssr)
        ss_lof = max(0.0, sse - ss_pure)
        df_lof = df_resid - df_pure
        if df_lof > 0 and ss_pure > 0:
            f_lof = (ss_lof / df_lof) / (ss_pure / df_pure)
            lof_p = float(scipy_stats.f.sf(f_lof, df_lof, df_pure))
            if lof_p <= alpha:
                lof_text = (
                    f"纯误差自由度 {df_pure}；失拟检验 P = {_p_text(lof_p)} ≤ "
                    f"α={alpha}，模型可能遗漏了重要项。"
                )
            else:
                lof_text = (
                    f"纯误差自由度 {df_pure}；失拟检验 P = {_p_text(lof_p)} > "
                    f"α={alpha}，未发现显著失拟。"
                )
            lof_rows = [
                ["纯误差", df_pure, _number(ss_pure), _number(ss_pure / df_pure), "—", "—"],
                [
                    "失拟",
                    df_lof,
                    _number(ss_lof),
                    _number(ss_lof / df_lof),
                    _number(f_lof),
                    _p_text(lof_p),
                ],
                [
                    "合计残差",
                    df_resid,
                    _number(sse),
                    _number(sse / df_resid) if df_resid > 0 else None,
                    "—",
                    "—",
                ],
            ]
        elif ss_pure <= 0:
            lof_text = (
                f"纯误差自由度 {df_pure}，但仿行结果完全一致（纯误差为 0），"
                "无法检验失拟"
            )
        else:
            lof_text = f"纯误差自由度 {df_pure}，但残差自由度不足，无法检验失拟"

    # ---------- 曲率（中心点） ----------
    curvature_p = None
    if 0 < center_count < n:
        mean_center = float(y[center_mask].mean())
        mean_factorial = float(y[~center_mask].mean())
        curvature_p = model_value("pvalues", term_keys[len(terms)])
        if curvature_p is not None:
            if curvature_p <= alpha:
                curvature_text = (
                    f"曲率显著（P = {_p_text(curvature_p)}）：中心点均值 "
                    f"{fmt_num(mean_center)} 与因子点均值 {fmt_num(mean_factorial)} "
                    "差异明显，响应可能存在弯曲。"
                )
            else:
                curvature_text = (
                    f"未发现显著曲率（P = {_p_text(curvature_p)}），"
                    "线性模型基本合适。"
                )
        else:
            curvature_text = "有中心点，但残差自由度为 0，无法检验曲率"
    elif center_count == 0:
        curvature_text = "无中心点，无法检验曲率"
    else:
        curvature_text = "所有运行都是中心点，无法分析"

    # ---------- 指标、表格、结论 ----------
    r2 = _number(model.rsquared)
    adj_r2 = _number(model.rsquared_adj)
    residual_sd = _number(np.sqrt(model.mse_resid)) if df_resid > 0 else None
    intercept = model_value("params", "Intercept")
    equation_parts = [fmt_num(intercept) if intercept is not None else "—"]
    for term, row in zip(terms, effect_rows):
        coefficient = row["coef"]
        if coefficient is None:
            continue
        sign = "+" if coefficient >= 0 else "-"
        equation_parts.append(f"{sign} {fmt_num(abs(coefficient))} {term['label']}")
    equation = f"{response_name} = " + " ".join(equation_parts)

    metrics = {
        "样本量 N": n,
        "因子数": len(factor_names),
        "模型项数": len(terms),
        "中心点数": center_count,
        "重复组合数": sum(1 for indices in groups.values() if len(indices) > 1),
        "R²": _cell(r2),
        "调整 R²": _cell(adj_r2),
        "残差标准差": _cell(residual_sd),
        "显著项": significant or ["无"],
        "最大效应项": top_effects[0]["label"] if top_effects else "—",
        "最大效应值": _cell(top_effects[0]["effect"]) if top_effects else "—",
        "效应排序（前 3）": [
            f"{row['label']}：效应 {fmt_num(row['effect'])}，P = {_p_text(row['p'])}"
            for row in top_effects[:3]
        ],
        "回归方程（编码单位）": equation,
        "曲率检验": curvature_text,
        "失拟检验": lof_text,
    }
    if curvature_p is not None:
        metrics["曲率 P 值"] = _number(curvature_p)
    if lof_p is not None:
        metrics["失拟 P 值"] = _number(lof_p)
    if removed:
        metrics["剔除的无效行"] = removed

    effect_table = {
        "title": "效应与系数（编码单位）",
        "columns": ["项", "效应", "系数", "标准误", "t 值", "P 值", "显著性"],
        "rows": [
            [
                row["label"],
                _cell(row["effect"]),
                _cell(row["coef"]),
                _cell(row["se"]),
                _cell(row["t"]),
                _p_text(row["p"]),
                "显著" if row["label"] in significant else "",
            ]
            for row in effect_rows
        ],
    }
    anova_table = {
        "title": "方差分析（ANOVA，Type II）",
        "columns": ["来源", "自由度", "平方和", "均方", "F 值", "P 值"],
        "rows": anova_rows,
    }
    coding_table = {
        "title": "因子编码",
        "columns": ["因子", "低水平", "中心水平", "高水平", "编码"],
        "rows": [
            [
                name,
                _cell(info["low"]),
                _cell(info["mid"]),
                _cell(info["high"]),
                "是" if info["coded"] else "自动编码",
            ]
            for name, info in coding_info.items()
        ],
    }
    tables = [effect_table, anova_table, coding_table]
    if lof_rows:
        tables.append(
            {
                "title": "失拟检验",
                "columns": ["来源", "自由度", "平方和", "均方", "F 值", "P 值"],
                "rows": lof_rows,
            }
        )

    significant_text = "、".join(significant) if significant else "无"
    conclusion = (
        f"{response_name} 的 2 水平因子分析（{len(factor_names)} 个因子，"
        f"{n} 次运行）：模型 R² = {_cell(r2)}，调整 R² = {_cell(adj_r2)}；"
        f"在 α={alpha} 下显著项：{significant_text}。"
    )
    if notes:
        conclusion += " " + "；".join(notes) + "。"
    conclusion += " " + curvature_text
    if df_pure > 0:
        conclusion += " " + lof_text

    # ---------- 图表 ----------
    chart_paths = []
    if ctx.get("make_charts", True):
        chart_dir = Path(ctx["chart_dir"])
        if pareto_items:
            chart_paths.append(
                charts.doe_pareto_figure(
                    pareto_items,
                    threshold,
                    {
                        "title": "效应 Pareto 图",
                        "x_label": x_label,
                        "threshold_label": threshold_label,
                        "response_name": response_name,
                    },
                    chart_dir / "doe_pareto.png",
                )
            )
        main_effects = _main_effects(coded, y, factor_names)
        if main_effects:
            chart_paths.append(
                charts.doe_main_effects_figure(
                    main_effects,
                    {
                        "title": "主效应图",
                        "response_name": response_name,
                        "grand_mean": float(y.mean()),
                    },
                    chart_dir / "doe_main_effects.png",
                )
            )
        interaction_terms = [
            term for term in terms if len(term["factors"]) == 2
        ]
        if interaction_terms:
            interaction_terms.sort(
                key=lambda term: next(
                    (
                        abs(row["effect"])
                        for row in effect_rows
                        if row["label"] == term["label"] and row["effect"] is not None
                    ),
                    0.0,
                ),
                reverse=True,
            )
            interactions = {}
            for term in interaction_terms[:3]:
                i, j = term["factors"]
                interactions[f"{factor_names[i]} × {factor_names[j]}"] = (
                    _interaction_means(coded, y, term)
                )
            chart_paths.append(
                charts.doe_interactions_figure(
                    interactions,
                    {
                        "title": "交互作用图",
                        "response_name": response_name,
                    },
                    chart_dir / "doe_interactions.png",
                )
            )

    return {
        "metrics": metrics,
        "conclusion": conclusion,
        "charts": chart_paths,
        "tables": tables,
        "raw": "",
    }
