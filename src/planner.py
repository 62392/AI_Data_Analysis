# -*- coding: utf-8 -*-
"""数据体检与智能分析规划器：变量驱动 + 意图驱动的方法与图表推荐。

核心理念
--------
把决策从"用户盲选单一算法"翻转为：
1. 导入即完成全表列体检（数值/分类/ID、缺失率、偏度、离群点、正态性初筛）；
2. 用户只需勾选关心的变量（目标 Y / 候选因子 X / 分组列）或输入一句自然语言意图；
3. 规划器基于数据特征与统计假设（正态性、方差齐性、变量类型、规格限），
   生成可自由勾选的「推荐分析清单」与「独立图表清单」，并附带清晰理由；
4. 所有逻辑默认纯本地毫秒级运行，零外部依赖。
"""
from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats

from .common import clean_label

_ID_NAME_RE = re.compile(r"^(序号|序列|编号|id|index|no\.?|row|行号|标准序|运行序)$", re.IGNORECASE)


def _is_datetime_series(series: pd.Series) -> bool:
    return bool(pd.api.types.is_datetime64_any_dtype(series))


def profile_dataframe(df: pd.DataFrame, alpha: float = 0.05) -> list[dict]:
    """对 DataFrame 每一列做秒级体检，返回结构化列画像列表。"""
    profiles: list[dict] = []
    n_rows = int(len(df))
    for index in range(df.shape[1]):
        name = str(df.columns[index])
        series = df.iloc[:, index]
        non_null = int(series.notna().sum())
        missing = n_rows - non_null
        missing_pct = round(missing / n_rows * 100.0, 1) if n_rows > 0 else 0.0

        info: dict[str, Any] = {
            "index": index,
            "name": name,
            "total": n_rows,
            "non_null": non_null,
            "missing": missing,
            "missing_pct": missing_pct,
            "kind": "category",
            "is_numeric": False,
            "is_id_like": False,
            "is_two_level": False,
            "n_unique": int(series.dropna().nunique()) if non_null else 0,
            "mean": None,
            "std": None,
            "median": None,
            "min": None,
            "max": None,
            "skewness": None,
            "outlier_count": 0,
            "normality_p": None,
            "looks_normal": None,
            "top_values": [],
            "summary_tag": "",
        }

        if _is_datetime_series(series):
            info["kind"] = "datetime"
            info["summary_tag"] = f"时间 · {non_null:,} 行"
            profiles.append(info)
            continue

        if pd.api.types.is_bool_dtype(series):
            valid_num = np.empty(0, dtype=float)
            had_inf = False
        elif pd.api.types.is_numeric_dtype(series):
            raw_arr = series.to_numpy(dtype=float, copy=False)
            finite_mask = np.isfinite(raw_arr)
            had_inf = bool(np.isinf(raw_arr).any())
            valid_num = raw_arr[finite_mask] if not finite_mask.all() else raw_arr
        else:
            raw_arr = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
            finite_mask = np.isfinite(raw_arr)
            had_inf = bool(np.isinf(raw_arr).any())
            valid_num = raw_arr[finite_mask]
        is_numeric = valid_num.size > 0 and (non_null == 0 or valid_num.size >= non_null * 0.5)

        if is_numeric:
            info["is_numeric"] = True
            n_val = int(valid_num.size)
            raw_unique = int(info["n_unique"])
            if raw_unique <= 10 or had_inf or not pd.api.types.is_numeric_dtype(series):
                unique_vals = np.unique(np.round(valid_num, 9))
                n_unique = int(unique_vals.size)
            else:
                unique_vals = None
                n_unique = raw_unique
            info["n_unique"] = n_unique
            info["mean"] = round(float(np.mean(valid_num)), 6)
            info["std"] = round(float(np.std(valid_num, ddof=1)), 6) if n_val >= 2 else 0.0
            info["median"] = round(float(np.median(valid_num)), 6)
            info["min"] = round(float(np.min(valid_num)), 6)
            info["max"] = round(float(np.max(valid_num)), 6)

            # 判断是否为序号/ID 列（先判断等步长差分，非序列数值 O(1) 短路）
            is_int_seq = (
                n_val >= 5
                and n_unique == n_val
                and bool(np.all(np.diff(valid_num) == 1))
                and bool(np.all(np.isclose(valid_num, np.round(valid_num))))
            )
            if _ID_NAME_RE.match(name.strip()) or is_int_seq:
                info["kind"] = "id_like"
                info["is_id_like"] = True
            else:
                info["kind"] = "numeric"

            # 判断是否为 2 水平（或含中心点的 3 水平）DOE 因子候选
            if n_unique == 2:
                info["is_two_level"] = True
            elif n_unique == 3 and unique_vals is not None:
                low, mid, high = float(unique_vals[0]), float(unique_vals[1]), float(unique_vals[2])
                if abs(mid - (low + high) / 2.0) <= max(abs(high - low) * 1e-6, 1e-9):
                    info["is_two_level"] = True

            # 离群点（IQR 1.5 倍法则）
            if n_val >= 4:
                q1, q3 = np.percentile(valid_num, [25, 75])
                iqr = float(q3 - q1)
                if iqr > 0:
                    outliers = int(np.sum((valid_num < q1 - 1.5 * iqr) | (valid_num > q3 + 1.5 * iqr)))
                    info["outlier_count"] = outliers

            # 偏度与快速正态性初筛（>5000 点等步长抽样避免 Shapiro 警告与耗时）
            if n_val >= 3 and np.ptp(valid_num) > 0:
                skew = float(scipy_stats.skew(valid_num))
                if np.isfinite(skew):
                    info["skewness"] = round(skew, 3)
                sample = (
                    valid_num
                    if n_val <= 5000
                    else valid_num[np.linspace(0, n_val - 1, 5000, dtype=int)]
                )
                try:
                    _, p_norm = scipy_stats.shapiro(sample)
                    if np.isfinite(p_norm):
                        info["normality_p"] = float(p_norm)
                        info["looks_normal"] = bool(p_norm > alpha)
                except Exception:  # noqa: BLE001
                    pass

            tags = ["序号" if info["is_id_like"] else "数值", f"n={n_val:,}"]
            if not info["is_id_like"]:
                if info["looks_normal"] is False:
                    tags.append("偏态/非正态")
                if info["outlier_count"] > 0:
                    tags.append(f"{info['outlier_count']}离群")
                if missing > 0:
                    tags.append(f"缺{missing_pct:g}%")
            info["summary_tag"] = " · ".join(tags)
        else:
            info["kind"] = "category"
            counts = series.dropna().astype(str).value_counts()
            info["top_values"] = [(str(k), int(v)) for k, v in counts.head(3).items()]
            tags = ["分类", f"{info['n_unique']}类"]
            if missing > 0:
                tags.append(f"缺{missing_pct:g}%")
            info["summary_tag"] = " · ".join(tags)

        profiles.append(info)
    return profiles


# ---------------------------------------------------------------------------
# 自然语言意图解析（纯本地规则，毫秒级）
# ---------------------------------------------------------------------------
_NUM_PATTERN = r"[-+]?\d+(?:\.\d+)?"


def _extract_specs_from_text(text: str) -> dict[str, float | None]:
    specs: dict[str, float | None] = {}
    if not text:
        return specs

    # 1. 显式 LSL / USL / Target / Subgroup
    lsl_m = re.search(rf"(?:lsl|规格下限|下限)\s*[=:：为是]?\s*({_NUM_PATTERN})", text, re.IGNORECASE)
    usl_m = re.search(rf"(?:usl|规格上限|上限)\s*[=:：为是]?\s*({_NUM_PATTERN})", text, re.IGNORECASE)
    target_m = re.search(rf"(?:target|目标值?|均值|μ0|mu0)\s*[=:：为是]?\s*({_NUM_PATTERN})", text, re.IGNORECASE)
    sub_m = re.search(r"(?:subgroup|子组(?:大小)?)\s*[=:：为是]?\s*(\d+)", text, re.IGNORECASE)

    if lsl_m:
        specs["lsl"] = float(lsl_m.group(1))
    if usl_m:
        specs["usl"] = float(usl_m.group(1))
    if target_m:
        specs["target"] = float(target_m.group(1))
    if sub_m:
        specs["subgroup"] = float(int(sub_m.group(1)))

    # 2. 公差写法：如 "10±0.2" 或 "50 +- 2"
    pm_m = re.search(rf"({_NUM_PATTERN})\s*(?:±|\+/-|\+-)\s*({_NUM_PATTERN})", text)
    if pm_m and "lsl" not in specs and "usl" not in specs:
        center = float(pm_m.group(1))
        tol = abs(float(pm_m.group(2)))
        specs["lsl"] = round(center - tol, 6)
        specs["usl"] = round(center + tol, 6)
        specs.setdefault("target", center)

    # 3. 区间写法：如 "规格 9.8~10.2" / "范围 44-56" / "9.8 到 10.2"
    range_m = re.search(
        rf"(?:规格(?:限)?|公差|范围)\s*[=:：为是在]?\s*({_NUM_PATTERN})\s*(?:~|～|到|至|-|—)\s*({_NUM_PATTERN})",
        text,
    )
    if range_m and "lsl" not in specs and "usl" not in specs:
        low, high = float(range_m.group(1)), float(range_m.group(2))
        if low > high:
            low, high = high, low
        specs["lsl"] = low
        specs["usl"] = high

    return specs


def parse_intent(
    df: pd.DataFrame,
    intent_text: str,
    profiles: list[dict] | None = None,
) -> dict:
    """从自然语言描述中提取目标列、候选因子列、分组列、规格参数和分析意图。"""
    text = (intent_text or "").strip()
    profiles = profiles if profiles is not None else profile_dataframe(df)
    specs = _extract_specs_from_text(text)

    # 按列名长度倒序匹配，避免短列名误命中长列名子串；同时兼容表头含换行符的列（如 "氨气\n流量"）
    lower_text = text.lower()
    matched_positions: list[tuple[int, int, dict, int]] = []
    occupied: list[tuple[int, int]] = []
    for info in sorted(profiles, key=lambda p: len(clean_label(p["name"])), reverse=True):
        raw_name = info["name"].strip()
        cleaned_name = clean_label(info["name"])
        candidates = []
        for cand in (raw_name, cleaned_name):
            if cand and cand not in candidates:
                candidates.append(cand)
        if not candidates:
            continue
        hit: tuple[int, int] | None = None
        for cand in candidates:
            pos = lower_text.find(cand.lower())
            if pos >= 0:
                hit = (pos, len(cand))
                break
        if hit is None:
            continue
        pos, match_len = hit
        span = (pos, pos + match_len)
        if any(not (span[1] <= a or span[0] >= b) for a, b in occupied):
            continue
        occupied.append(span)
        matched_positions.append((pos, info["index"], info, match_len))
    matched_positions.sort(key=lambda item: item[0])
    matched_profiles = [item[2] for item in matched_positions]

    target_col: int | None = None
    factor_cols: list[int] = []
    group_col: int | None = None

    # 尝试从"影响 Y" / "对 Y 的影响" / "Y 的能力/分布/控制图"识别目标列
    for pos, idx, info, match_len in matched_positions:
        if not info["is_numeric"] or info["is_id_like"]:
            continue
        before = text[max(0, pos - 4) : pos].rstrip(" ：:「『\"'(")
        after = text[pos + match_len : pos + match_len + 6].lstrip(" ：:」』\"')")
        if before.endswith(("影响", "对", "决定", "预测", "响应")) or after.startswith(
            ("的影响", "的能力", "合格", "是否正态", "稳定性", "波动", "差异")
        ):
            target_col = idx
            break

    # 若未命中语义线索，从匹配到的数值列里挑目标列
    matched_nums = [p for p in matched_profiles if p["is_numeric"] and not p["is_id_like"]]
    matched_cats = [p for p in matched_profiles if p["kind"] == "category"]

    if target_col is None and matched_nums:
        # "X 和 Y 相关/回归" 时最后一个数值列更常作为 Y；单列时即该列
        target_col = matched_nums[-1]["index"]

    for p in matched_profiles:
        if p["index"] == target_col:
            continue
        if p["kind"] == "category" and group_col is None:
            group_col = p["index"]
        factor_cols.append(p["index"])

    goals = {
        "capability": any(k in lower_text for k in ("cpk", "ppk", "能力", "规格", "合格", "良率", "ppm", "lsl", "usl", "公差", "六合一", "sixpack")),
        "spc": any(k in lower_text for k in ("控制图", "稳定", "失控", "spc", "imr", "xbar", "波动", "趋势", "漂移")),
        "normality": any(k in lower_text for k in ("正态", "分布", "qq", "偏态", "直方")),
        "screening": any(k in lower_text for k in ("原因", "影响", "筛查", "筛选", "关键因子", "哪个因素", "哪些参数", "驱动", "所有", "全部")),
        "compare": any(k in lower_text for k in ("对比", "比较", "差异", "不同", "分组", "机台", "批次", "操作员", "班次", "前后", "改善")),
        "correlation": any(k in lower_text for k in ("相关", "回归", "线性", "关系", "拟合", "散点")),
        "doe": any(k in lower_text for k in ("doe", "试验", "实验", "交互", "曲率", "主效应")),
        "msa": any(k in lower_text for k in ("gage", "grr", "msa", "量具", "测量系统", "重复性", "再现性")),
        "paired": any(k in lower_text for k in ("配对", "前后", "改善前", "改善后")),
        "multivari": any(k in lower_text for k in ("多变量", "multi-vari", "multivari", "分层")),
        "heatmap": any(k in lower_text for k in ("热力图", "相关矩阵", "相关性矩阵")),
        "interval": any(k in lower_text for k in ("区间图", "置信区间", "均值图")),
    }

    # 若用户说“找所有影响 Y 的因子”且没逐一点名因子，自动把其余非 ID 列都纳为候选因子
    if goals["screening"] and not factor_cols:
        if target_col is None:
            non_id_nums = [p["index"] for p in profiles if p["is_numeric"] and not p["is_id_like"]]
            if non_id_nums:
                target_col = non_id_nums[-1]
        if target_col is not None:
            factor_cols = [
                p["index"]
                for p in profiles
                if p["index"] != target_col and p["kind"] in ("numeric", "category")
            ]

    # 若用户说"对比差异"且没点名分组列，自动挑选首个分类列
    if goals["compare"] and group_col is None and not factor_cols:
        cats = [p["index"] for p in profiles if p["kind"] == "category" and 2 <= p["n_unique"] <= 20]
        if cats:
            group_col = cats[0]
            factor_cols.append(cats[0])

    # 如果仍然没有 target_col，挑选首个非 ID 数值列作为默认目标
    if target_col is None and any(goals.values()):
        non_id_nums = [p["index"] for p in profiles if p["is_numeric"] and not p["is_id_like"]]
        if non_id_nums:
            target_col = non_id_nums[0]

    return {
        "intent_text": text,
        "target_col": target_col,
        "factor_cols": factor_cols,
        "group_col": group_col,
        "specs": specs,
        "goals": goals,
    }


# ---------------------------------------------------------------------------
# 统计假设初检（用于自动分流参数 vs 非参数方法）
# ---------------------------------------------------------------------------
def _assess_group_assumptions(
    df: pd.DataFrame, target_idx: int, group_idx: int, alpha: float = 0.05
) -> dict:
    """快速评估各组样本量、组内正态性与 Levene 方差齐性。"""
    y_num = pd.to_numeric(df.iloc[:, target_idx], errors="coerce")
    g_raw = df.iloc[:, group_idx].astype("string")
    valid = y_num.notna() & g_raw.notna()
    y_vals = y_num[valid].to_numpy(dtype=float)
    g_vals = g_raw[valid].astype(str).to_numpy(dtype=object)

    groups: list[np.ndarray] = []
    for label in dict.fromkeys(g_vals):
        arr = y_vals[g_vals == label]
        if arr.size >= 2:
            groups.append(arr)

    k = len(groups)
    all_normal = True
    min_group_p = 1.0
    for arr in groups:
        if arr.size >= 3 and np.ptp(arr) > 0:
            sample = arr if arr.size <= 5000 else arr[np.linspace(0, arr.size - 1, 5000, dtype=int)]
            try:
                _, p_val = scipy_stats.shapiro(sample)
                if np.isfinite(p_val):
                    min_group_p = min(min_group_p, float(p_val))
                    if p_val <= alpha:
                        all_normal = False
            except Exception:  # noqa: BLE001
                pass

    equal_var = True
    levene_p = None
    if k >= 2:
        try:
            _, lp = scipy_stats.levene(*groups)
            if np.isfinite(lp):
                levene_p = float(lp)
                equal_var = levene_p > alpha
        except Exception:  # noqa: BLE001
            pass

    return {
        "n_groups": k,
        "all_normal": all_normal,
        "min_normality_p": min_group_p,
        "equal_var": equal_var,
        "levene_p": levene_p,
    }


# ---------------------------------------------------------------------------
# 智能推荐主入口：根据选中变量 + 规格限 + 意图生成可勾选的分析与图表清单
# ---------------------------------------------------------------------------
def recommend_plan(
    df: pd.DataFrame,
    *,
    target_col: int | None = None,
    factor_cols: list[int] | None = None,
    group_col: int | None = None,
    intent_text: str = "",
    specs: dict | None = None,
    alpha: float = 0.05,
    profiles: list[dict] | None = None,
) -> dict:
    """根据当前变量选择与可选意图，生成推荐的分析方法清单与独立图表清单。"""
    profiles = profiles if profiles is not None else profile_dataframe(df, alpha=alpha)
    profile_by_idx = {p["index"]: p for p in profiles}

    parsed = parse_intent(df, intent_text, profiles) if intent_text else {
        "target_col": None,
        "factor_cols": [],
        "group_col": None,
        "specs": {},
        "goals": {},
    }
    goals = parsed["goals"]

    # 合并显式传入的规格限与意图提取的规格限（显式优先）
    merged_specs: dict[str, float | None] = dict(parsed["specs"])
    for key, val in (specs or {}).items():
        if val is not None and str(val).strip() != "":
            try:
                merged_specs[key] = float(val)
            except (TypeError, ValueError):
                pass

    if target_col is None:
        target_col = parsed["target_col"]
    if factor_cols is None:
        factor_cols = list(parsed["factor_cols"])
    else:
        factor_cols = [idx for idx in factor_cols if idx in profile_by_idx and idx != target_col]
    if group_col is None:
        group_col = parsed["group_col"]
    if group_col == target_col:
        group_col = None

    # 去掉重复因子列，保持顺序
    clean_factors: list[int] = []
    for idx in factor_cols:
        if idx in profile_by_idx and idx != target_col and idx not in clean_factors:
            clean_factors.append(idx)
    factor_cols = clean_factors

    reasons: list[str] = []
    analyses: list[dict] = []
    charts: list[dict] = []
    seen_analyses: set[str] = set()
    seen_charts: set[str] = set()

    def add_analysis(
        item_id: str,
        label: str,
        *,
        kind: str = "method",
        engine: str = "python",
        columns: list[int],
        params: dict | None = None,
        recommended: bool = True,
        reason: str = "",
    ) -> None:
        if item_id in seen_analyses:
            return
        seen_analyses.add(item_id)
        analyses.append(
            {
                "id": item_id,
                "label": label,
                "kind": kind,
                "engine": engine,
                "columns": list(columns),
                "params": dict(params or {}),
                "recommended": bool(recommended),
                "reason": reason,
            }
        )

    def add_chart(
        chart_id: str,
        label: str,
        *,
        recommended: bool = True,
        reason: str = "",
        config: dict | None = None,
    ) -> None:
        if chart_id in seen_charts:
            return
        seen_charts.add(chart_id)
        charts.append(
            {
                "id": chart_id,
                "label": label,
                "recommended": bool(recommended),
                "reason": reason,
                "config": dict(config or {}),
            }
        )

    if target_col is None or target_col not in profile_by_idx:
        return {
            "target_col": None,
            "factor_cols": factor_cols,
            "group_col": group_col,
            "specs": merged_specs,
            "profiles": profiles,
            "reasons": ["请选择一个目标变量 Y，或输入分析意图点击「智能规划」。"],
            "analyses": [],
            "charts": [],
        }

    target_info = profile_by_idx[target_col]
    numeric_factors = [idx for idx in factor_cols if profile_by_idx[idx]["is_numeric"]]
    cat_factors = [idx for idx in factor_cols if profile_by_idx[idx]["kind"] == "category"]
    all_cat_for_plots = list(dict.fromkeys(([group_col] if group_col is not None else []) + cat_factors))
    has_spec = merged_specs.get("lsl") is not None or merged_specs.get("usl") is not None
    subgroup = int(round(merged_specs.get("subgroup") or 1))

    # 目标列体检提示
    if target_info["is_numeric"]:
        if target_info["looks_normal"] is False:
            reasons.append(
                f"目标列「{target_info['name']}」初筛偏离正态（Shapiro P={target_info['normality_p']:.3g}），建议重点关注非参数方法或数据变换。"
            )
        elif target_info["looks_normal"] is True:
            reasons.append(f"目标列「{target_info['name']}」分布近似正态，适合常规参数检验与过程能力评估。")
        if target_info["outlier_count"] > 0:
            reasons.append(f"检测到 {target_info['outlier_count']} 个 IQR 潜在离群点，建议结合箱线图与运行图排查。")

    # ------------------------------------------------------------------
    # 场景 1：多因子（>=2 个候选 X）—— 关键因子筛查 / DOE / Gage R&R
    # ------------------------------------------------------------------
    if len(factor_cols) >= 2:
        reasons.append(
            f"已选择 {len(factor_cols)} 个候选因子，推荐一键运行「多因子关键原因筛查」，按显著性与效应量自动排序定位核心因子。"
        )
        add_analysis(
            "screen_factors",
            "多因子关键原因筛查（Y-X Screening）",
            kind="screening",
            engine="python",
            columns=[target_col] + factor_cols,
            recommended=True,
            reason="自动对全部数值/分类因子执行相关/回归/ANOVA/Kruskal 检验并排序",
        )
        add_chart(
            "screening_pareto",
            "关键因子影响力排序图（Screening Pareto）",
            recommended=True,
            reason="按 -log10(P) 综合排序全部数值与分类因子对目标 Y 的显著程度",
            config={"target": target_col, "factors": factor_cols},
        )
        if len(numeric_factors) >= 2:
            target_disp = clean_label(target_info["name"]) or target_info["name"]
            add_chart(
                "corr_r_p_bar",
                f"各因素与 {target_disp} 的相关系数 r & P 值对照图",
                recommended=True,
                reason="双向条形图同时展示正负相关方向 r 与显著性 P 值，适合直接进汇报 PPT",
                config={"target": target_col, "factors": numeric_factors},
            )

        # 若所有因子都是 2 水平数值，推荐 DOE 试验分析
        is_doe_structure = bool(
            numeric_factors
            and len(numeric_factors) == len(factor_cols)
            and all(profile_by_idx[i]["is_two_level"] for i in numeric_factors)
        )
        if is_doe_structure:
            reasons.append("所选因子均为 2 水平设计（含或不含中心点），自动推荐「DOE 试验分析」。")
            add_analysis(
                "DOE 试验分析",
                "DOE 试验分析（效应 / ANOVA / 曲率）",
                kind="method",
                engine="python",
                columns=numeric_factors + [target_col],
                recommended=True,
                reason="检测到 2 水平因子结构，可计算主效应、二阶交互与曲率",
            )

        # 若包含 >=2 个有效自变量（支持数值 + 分类混合 GLM/ANCOVA 建模）且样本量充足，提供多元线性回归
        valid_num_factors = [i for i in numeric_factors if profile_by_idx[i]["n_unique"] >= 2]
        valid_cat_factors = [i for i in cat_factors if 2 <= profile_by_idx[i]["n_unique"] <= 12]
        valid_reg_set = set(valid_num_factors) | set(valid_cat_factors)
        valid_reg_factors = [i for i in factor_cols if i in valid_reg_set][:15]
        est_terms = sum(
            1 if i in set(valid_num_factors) else max(1, int(profile_by_idx[i]["n_unique"]) - 1)
            for i in valid_reg_factors
        )
        if (
            len(valid_reg_factors) >= 2
            and len(valid_num_factors) >= 1
            and target_info["non_null"] > est_terms + 2
        ):
            has_mixed_cat = any(i in set(valid_cat_factors) for i in valid_reg_factors)
            rec_multireg = bool(goals.get("correlation") or (not is_doe_structure and not goals.get("msa")))
            reg_label = (
                "多元线性回归（GLM 数值+分类混合建模 + VIF 诊断）"
                if has_mixed_cat
                else "多元线性回归（联合显著性 + VIF 共线性诊断）"
            )
            add_analysis(
                "多元线性回归",
                reg_label,
                kind="method",
                engine="python",
                columns=valid_reg_factors + [target_col],
                recommended=rec_multireg,
                reason="联合拟合数值与分类因子（自动 Dummy 编码 + Type II 偏 F + VIF），剔除共线性伴随变量",
            )

        # 若恰有 2 个分类因子 + 数值 Y，提供 Gage R&R 选项
        if len(cat_factors) >= 2:
            add_analysis(
                "测量系统分析（Gage R&R）",
                "测量系统分析（Gage R&R，交叉 ANOVA）",
                kind="method",
                engine="minitab",
                columns=[cat_factors[0], cat_factors[1], target_col],
                params={"studyvar": 6.0},
                recommended=bool(goals.get("msa")),
                reason="适合「部件 × 操作员 × 测量值」平衡交叉测量数据",
            )

        # 多变量图（至少 1 个分类因子）
        if all_cat_for_plots:
            add_chart(
                "multi_vari",
                "多变量图（Multi-Vari 分层均值图）",
                recommended=True if (len(all_cat_for_plots) >= 2 or goals.get("multivari")) else False,
                reason="同时查看多个分类层级（如机台 × 操作员）下的组内/组间波动",
                config={"target": target_col, "factors": all_cat_for_plots[:2]},
            )

        # 数值列相关性热力图（目标 Y + >=2 个数值因子）
        num_for_heat = [target_col] + numeric_factors
        if len(num_for_heat) >= 3:
            add_chart(
                "corr_heatmap",
                "数值变量相关性热力图",
                recommended=True if (goals.get("heatmap") or len(numeric_factors) >= 2) else False,
                reason="一图查看目标 Y 与多个数值因子之间的两两相关性",
                config={"columns": num_for_heat[:12]},
            )

        # 若同时有数值因子和分组列，支持按分组着色的散点图
        if numeric_factors and all_cat_for_plots:
            add_chart(
                "grouped_scatter",
                f"分组散点拟合图（{profile_by_idx[numeric_factors[0]]['name']} vs {target_info['name']}）",
                recommended=False,
                reason="按分组着色的 X-Y 散点与拟合趋势",
                config={"x": numeric_factors[0], "y": target_col, "group": all_cat_for_plots[0]},
            )

    # ------------------------------------------------------------------
    # 场景 2：1 个目标 Y + 1 个分类因子（或仅选了分组列）—— 智能组间对比分流
    # ------------------------------------------------------------------
    elif len(cat_factors) == 1 or (not factor_cols and group_col is not None):
        cat_idx = cat_factors[0] if cat_factors else group_col
        assert cat_idx is not None
        assump = _assess_group_assumptions(df, target_col, cat_idx, alpha=alpha)
        k = assump["n_groups"]
        cat_name = profile_by_idx[cat_idx]["name"]

        if k >= 2:
            use_nonparam = (not assump["all_normal"]) or (not assump["equal_var"])
            if use_nonparam:
                detail = []
                if not assump["all_normal"]:
                    detail.append(f"组内偏离正态(min P={assump['min_normality_p']:.3g})")
                if not assump["equal_var"] and assump["levene_p"] is not None:
                    detail.append(f"Levene 方差不齐(P={assump['levene_p']:.3g})")
                reasons.append(
                    f"按「{cat_name}」分组（{k} 组）检验假设：{'、'.join(detail)}，已自动优先勾选非参数「Kruskal-Wallis 检验」，同时保留 ANOVA 供对照。"
                )
            else:
                reasons.append(
                    f"按「{cat_name}」分组（{k} 组）满足正态性与方差齐性，已自动优先勾选「单因素方差分析（含 Levene + Tukey HSD）」。"
                )

            add_analysis(
                "单因素方差分析",
                "单因素方差分析（含 Levene + Tukey HSD）",
                kind="method",
                engine="python",
                columns=[target_col, cat_idx],
                recommended=not use_nonparam,
                reason="检验各组均值差异并自动输出 Tukey HSD 两两比较表",
            )
            add_analysis(
                "Kruskal-Wallis 检验",
                "Kruskal-Wallis 非参数多组检验",
                kind="method",
                engine="python",
                columns=[target_col, cat_idx],
                recommended=use_nonparam,
                reason="不依赖正态与方差齐性假设，对偏态和离群点稳健",
            )

        add_chart(
            "grouped_boxplot",
            f"分组箱线散点图（按 {cat_name}）",
            recommended=True,
            reason="直观对比各组中位数、离散程度与异常点",
            config={"target": target_col, "group": cat_idx},
        )
        add_chart(
            "interval_plot",
            f"区间图（各组均值 ± {(1 - alpha) * 100:g}% CI）",
            recommended=True,
            reason="Minitab 经典区间图，一眼判断各组均值置信区间是否重叠",
            config={"target": target_col, "group": cat_idx},
        )
        add_chart(
            "grouped_histogram",
            f"分组分布直方/密度对比图（按 {cat_name}）",
            recommended=bool(goals.get("normality")),
            reason="对比各组分布形状与偏移情况",
            config={"target": target_col, "group": cat_idx},
        )

    # ------------------------------------------------------------------
    # 场景 3：1 个目标 Y + 1 个数值因子 X —— 相关/回归/双样本/配对
    # ------------------------------------------------------------------
    elif len(numeric_factors) == 1:
        x_idx = numeric_factors[0]
        x_name = profile_by_idx[x_idx]["name"]
        prefer_compare = bool(goals.get("compare") or goals.get("paired"))

        if goals.get("paired"):
            reasons.append(f"识别到前后配对对比意图，已优先勾选「配对 t 检验」。")
        elif prefer_compare:
            reasons.append(f"识别到两组数值对比意图，已优先勾选「双样本 t 检验」与非参数备选。")
        else:
            reasons.append(f"已选数值变量「{x_name}」与「{target_info['name']}」，默认推荐相关性与线性回归分析。")

        add_analysis(
            "相关性分析",
            "相关性分析（Pearson + Spearman）",
            kind="method",
            engine="python",
            columns=[x_idx, target_col],
            recommended=not prefer_compare,
            reason="同时评估线性相关与单调非线性相关",
        )
        add_analysis(
            "回归分析",
            "一元线性回归（OLS + 残差诊断）",
            kind="method",
            engine="python",
            columns=[x_idx, target_col],
            recommended=(not prefer_compare) or bool(goals.get("correlation")),
            reason="拟合回归方程、R²、系数显著性及残差图",
        )
        add_analysis(
            "双样本 t 检验",
            "双样本 t 检验（Welch）",
            kind="method",
            engine="python",
            columns=[x_idx, target_col],
            recommended=bool(goals.get("compare") and not goals.get("paired")),
            reason="把两列视为独立样本组比较均值差异",
        )
        add_analysis(
            "配对 t 检验",
            "配对 t 检验（按行前后对比）",
            kind="method",
            engine="python",
            columns=[x_idx, target_col],
            recommended=bool(goals.get("paired")),
            reason="同一批对象前后两列按行求差检验变化是否显著",
        )
        add_analysis(
            "Mann-Whitney U 检验",
            "Mann-Whitney U 非参数两样本检验",
            kind="method",
            engine="python",
            columns=[x_idx, target_col],
            recommended=bool(goals.get("compare") and target_info["looks_normal"] is False),
            reason="数据非正态时的双样本 t 检验非参数替代",
        )

        add_chart(
            "grouped_scatter",
            f"散点拟合图（{x_name} vs {target_info['name']}"
            + (f"，按 {profile_by_idx[group_col]['name']} 着色" if group_col is not None else "")
            + "）",
            recommended=True,
            reason="展示两变量散点、拟合线及可选分组着色",
            config={"x": x_idx, "y": target_col, "group": group_col},
        )
        add_chart(
            "two_group_boxplot",
            f"两列分布对比箱线图（{x_name} vs {target_info['name']}）",
            recommended=prefer_compare,
            reason="并排对比两列数据的中位数与离散范围",
            config={"x": x_idx, "y": target_col},
        )

    # ------------------------------------------------------------------
    # 场景 4：单目标列 Y（或任意场景都可叠加的单指标质量体检）
    # ------------------------------------------------------------------
    single_mode = not factor_cols and group_col is None
    if single_mode or has_spec or goals.get("capability") or goals.get("spc") or goals.get("normality"):
        if single_mode and has_spec:
            reasons.append("已检测到规格限，推荐「单指标质量体检套餐」（正态性 + 控制图稳定性 + 过程能力 + 六合一诊断图）。")
        elif single_mode:
            reasons.append("单变量探索模式：推荐描述统计、正态性与控制图；填入 LSL/USL 后可一键叠加过程能力与六合一图。")

        add_analysis(
            "描述性统计",
            "描述性统计（Minitab DESCRIBE）",
            kind="method",
            engine="minitab",
            columns=[target_col],
            recommended=single_mode and not has_spec and not goals.get("spc"),
            reason="输出均值、中位数、标准差、四分位数与极值",
        )
        if target_info["non_null"] >= 8:
            add_analysis(
                "正态性检验",
                "Anderson-Darling 正态性检验（Minitab）",
                kind="method",
                engine="minitab",
                columns=[target_col],
                recommended=single_mode or has_spec or bool(goals.get("normality") or goals.get("capability")),
                reason="过程能力与参数检验的前提核查",
            )
        if target_info["non_null"] >= 3:
            if subgroup >= 2 and target_info["non_null"] >= subgroup * 2:
                add_analysis(
                    "控制图（Xbar-R）",
                    f"Xbar-R 控制图（子组={subgroup}，含 8 条判异）",
                    kind="method",
                    engine="minitab",
                    columns=[target_col],
                    params={"subgroup": float(subgroup)},
                    recommended=single_mode or has_spec or bool(goals.get("spc") or goals.get("capability")),
                    reason="检验子组均值与极差是否处于统计受控状态",
                )
            else:
                add_analysis(
                    "控制图（I-MR）",
                    "I-MR 单值移动极差控制图（含 8 条判异）",
                    kind="method",
                    engine="minitab",
                    columns=[target_col],
                    recommended=single_mode or has_spec or bool(goals.get("spc") or goals.get("capability")),
                    reason="检验过程是否稳定受控（8 条 Western Electric 规则）",
                )
        if has_spec and target_info["non_null"] >= 10:
            cap_params = {
                k: v
                for k, v in (
                    ("lsl", merged_specs.get("lsl")),
                    ("usl", merged_specs.get("usl")),
                    ("target", merged_specs.get("target")),
                    ("subgroup", float(max(1, subgroup))),
                )
                if v is not None
            }
            add_analysis(
                "过程能力分析",
                "过程能力分析（Minitab CAPA：Cp/Cpk/Pp/Ppk/PPM）",
                kind="method",
                engine="minitab",
                columns=[target_col],
                params=cap_params,
                recommended=True,
                reason="基于所设规格限计算短期与长期过程能力指数",
            )
        if merged_specs.get("target") is not None and not has_spec and target_info["non_null"] >= 3:
            add_analysis(
                "单样本 t 检验",
                f"单样本 t 检验（对比目标值 μ0={merged_specs['target']:g}）",
                kind="method",
                engine="python",
                columns=[target_col],
                params={"popmean": float(merged_specs["target"])},
                recommended=True,
                reason="检验样本均值是否显著偏离给定目标值",
            )

        # 单指标独立图表（默认一图一文件，便于单独查看与粘贴进报告/PPT）
        add_chart(
            "histogram_fit",
            "分布直方图 + 正态拟合 & KDE",
            recommended=single_mode or has_spec,
            reason="独立分布图，含正态曲线、KDE 与规格线位置",
            config={"target": target_col, "specs": merged_specs},
        )
        add_chart(
            "run_chart",
            "时间 / 顺序运行图（含 ±2σ/±3σ 线）",
            recommended=single_mode or has_spec,
            reason="独立顺序运行图，检查随时间的漂移、周期或突跳",
            config={"target": target_col},
        )
        add_chart(
            "qq_plot",
            "正态概率 Q-Q 图",
            recommended=bool(goals.get("normality") or has_spec),
            reason="独立 Q-Q 图，直观诊断尾部偏离与离群点",
            config={"target": target_col},
        )
        if has_spec and target_info["non_null"] >= 6:
            add_chart(
                "sixpack",
                "过程能力六合一汇总图（拼接版，可选）",
                recommended=False,
                reason="仿 Minitab Capability Sixpack，将 6 个视角拼为一张总览图",
                config={"target": target_col, "specs": merged_specs},
            )

    return {
        "target_col": target_col,
        "factor_cols": factor_cols,
        "group_col": group_col,
        "specs": merged_specs,
        "profiles": profiles,
        "reasons": reasons,
        "analyses": analyses,
        "charts": charts,
    }
