# -*- coding: utf-8 -*-
"""纯 Python 统计引擎桥接层（MinitabBridge 的无感降级替代实现）。

设计原则
--------
1. 实现与 ``MinitabBridge`` 完全一致的方法签名与返回结构：
   ``set_column`` / ``set_columns`` / ``describe`` / ``normality`` /
   ``capability`` / ``xbar_r`` / ``imr`` / ``gage_rr`` / ``shutdown``；
2. 数学公式严格对齐 Minitab / AIAG 标准：
   - 描述统计 Q1/Q3 采用 Weibull（R-6，Minitab 默认）；
   - 正态性检验采用 Anderson-Darling 修正统计量 A²* 与 D'Agostino-Stephens (1986) P 值公式；
   - 过程能力与 Xbar-R / I-MR 控制图采用标准 AIAG d2 / A2 / D3 / D4 常数表；
   - Gage R&R 采用双因素交叉 ANOVA 法（交互项 α=0.25 合并策略与 Minitab 一致）。
3. 零外部商业软件依赖，毫秒级运行，可在未安装 Minitab 或 COM 不可用时自动无缝兜底。
"""
from __future__ import annotations

import math
from typing import Iterable, Mapping

import numpy as np
from scipy import stats as scipy_stats

# AIAG / Minitab 控制图与组内标准差常数表（子组大小 n = 2..25）
_D2 = {
    2: 1.128379,
    3: 1.692569,
    4: 2.058751,
    5: 2.325929,
    6: 2.534413,
    7: 2.704357,
    8: 2.847201,
    9: 2.970026,
    10: 3.077505,
    11: 3.172873,
    12: 3.258455,
    13: 3.335980,
    14: 3.406763,
    15: 3.471827,
    16: 3.531983,
    17: 3.587884,
    18: 3.640064,
    19: 3.688963,
    20: 3.734950,
    21: 3.778336,
    22: 3.819385,
    23: 3.858323,
    24: 3.895348,
    25: 3.930629,
}

_D3 = {
    2: 0.0,
    3: 0.0,
    4: 0.0,
    5: 0.0,
    6: 0.0,
    7: 0.0757,
    8: 0.1362,
    9: 0.1840,
    10: 0.2231,
    11: 0.2557,
    12: 0.2837,
    13: 0.3081,
    14: 0.3294,
    15: 0.3484,
    16: 0.3653,
    17: 0.3806,
    18: 0.3944,
    19: 0.4071,
    20: 0.4187,
    21: 0.4294,
    22: 0.4393,
    23: 0.4486,
    24: 0.4573,
    25: 0.4654,
}

_D4 = {
    2: 3.2665,
    3: 2.5746,
    4: 2.2821,
    5: 2.1145,
    6: 2.0038,
    7: 1.9243,
    8: 1.8638,
    9: 1.8160,
    10: 1.7769,
    11: 1.7443,
    12: 1.7163,
    13: 1.6919,
    14: 1.6706,
    15: 1.6516,
    16: 1.6347,
    17: 1.6194,
    18: 1.6056,
    19: 1.5929,
    20: 1.5813,
    21: 1.5706,
    22: 1.5607,
    23: 1.5514,
    24: 1.5427,
    25: 1.5346,
}

_A2 = {
    2: 1.8800,
    3: 1.0231,
    4: 0.7286,
    5: 0.5768,
    6: 0.4832,
    7: 0.4193,
    8: 0.3725,
    9: 0.3367,
    10: 0.3083,
    11: 0.2851,
    12: 0.2658,
    13: 0.2494,
    14: 0.2354,
    15: 0.2231,
    16: 0.2123,
    17: 0.2028,
    18: 0.1942,
    19: 0.1865,
    20: 0.1796,
    21: 0.1733,
    22: 0.1675,
    23: 0.1622,
    24: 0.1573,
    25: 0.1526,
}


def _c4(n: int) -> float:
    """无偏标准差校正系数 c4(n)，用于子组大小 > 25 时的组内标准差估计。"""
    if n <= 1:
        return 1.0
    return float(
        math.sqrt(2.0 / (n - 1)) * math.exp(math.lgamma(n / 2.0) - math.lgamma((n - 1) / 2.0))
    )


def _anderson_darling_p(ad_stat: float, n: int) -> float:
    """D'Agostino & Stephens (1986) 正态性 Anderson-Darling 修正 P 值（与 Minitab 一致）。"""
    z = float(ad_stat) * (1.0 + 0.75 / n + 2.25 / (n * n))
    if z >= 0.6:
        p = math.exp(1.2937 - 5.709 * z + 0.0186 * z * z)
    elif z >= 0.34:
        p = math.exp(0.9177 - 4.279 * z - 1.38 * z * z)
    elif z > 0.2:
        p = 1.0 - math.exp(-8.318 + 42.796 * z - 59.938 * z * z)
    else:
        p = 1.0 - math.exp(-13.436 + 101.14 * z - 223.73 * z * z)
    return max(0.0, min(1.0, p))


class PythonStatsBridge:
    """纯 Python 统计桥接器，作为 ``MinitabBridge`` 的透明降级实现。"""

    is_python_fallback: bool = True

    def __init__(self, reason: str = ""):
        self._columns: dict[int, np.ndarray] = {}
        self.fallback_reason = reason
        self.version = "Python/SciPy (Fallback)"

    def __enter__(self) -> "PythonStatsBridge":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.shutdown()

    def shutdown(self) -> None:
        self._columns.clear()

    def set_column(self, values: Iterable, column: int = 1) -> None:
        arr = np.asarray(list(values), dtype=float)
        self._columns[int(column)] = arr

    def set_columns(self, mapping: Mapping[int, Iterable]) -> None:
        for col, vals in mapping.items():
            self.set_column(vals, col)

    def _get_clean(self, column: int) -> np.ndarray:
        raw = self._columns[int(column)]
        return raw[np.isfinite(raw)]

    def describe(self, column: int = 1) -> tuple[dict, str]:
        raw = self._columns[int(column)]
        vals = raw[np.isfinite(raw)]
        n = int(vals.size)
        n_miss = int(raw.size - n)
        if n == 0:
            raise ValueError(f"列 C{column} 没有有效数值")
        mean = float(np.mean(vals))
        sd = float(np.std(vals, ddof=1)) if n >= 2 else 0.0
        se_mean = sd / math.sqrt(n) if n >= 2 else 0.0
        q1 = float(np.percentile(vals, 25, method="weibull")) if n >= 2 else float(vals[0])
        median = float(np.median(vals))
        q3 = float(np.percentile(vals, 75, method="weibull")) if n >= 2 else float(vals[0])
        metrics = {
            "N": n,
            "N*": n_miss,
            "Mean": round(mean, 6),
            "SE Mean": round(se_mean, 6),
            "StDev": round(sd, 6),
            "Minimum": round(float(np.min(vals)), 6),
            "Q1": round(q1, 6),
            "Median": round(median, 6),
            "Q3": round(q3, 6),
            "Maximum": round(float(np.max(vals)), 6),
        }
        note = f"Python Fallback DESCRIBE (n={n}, mean={mean:.6g}, sd={sd:.6g})"
        return metrics, note

    def normality(self, column: int = 1) -> tuple[dict, str]:
        vals = self._get_clean(column)
        n = int(vals.size)
        if n < 8:
            raise ValueError(f"正态性检验至少需要 8 个有效数值（当前 {n} 个）")
        if float(np.ptp(vals)) == 0.0:
            p_val = 0.0
            ad_stat = float("inf")
        else:
            mean = float(np.mean(vals))
            sd = float(np.std(vals, ddof=1))
            z_sorted = np.sort((vals - mean) / sd)
            cdf = np.clip(scipy_stats.norm.cdf(z_sorted), 1e-15, 1.0 - 1e-15)
            idx = np.arange(1, n + 1, dtype=float)
            ad_stat = float(-n - np.mean((2.0 * idx - 1.0) * (np.log(cdf) + np.log(1.0 - cdf[::-1]))))
            p_val = _anderson_darling_p(ad_stat, n)
        if p_val < 0.005:
            info = {
                "p_text": "<0.005",
                "p_value": 0.005,
                "is_upper_bound": True,
                "raw": f"Python Fallback Anderson-Darling: A2={ad_stat:.4f}, P<0.005",
            }
        else:
            p_txt = f"{p_val:.3f}"
            info = {
                "p_text": p_txt,
                "p_value": round(p_val, 6),
                "is_upper_bound": False,
                "raw": f"Python Fallback Anderson-Darling: A2={ad_stat:.4f}, P={p_txt}",
            }
        return info, info["raw"]

    def capability(
        self,
        column: int = 1,
        *,
        lsl: float | None = None,
        usl: float | None = None,
        target: float | None = None,
        subgroup: int = 1,
    ) -> tuple[dict, str]:
        vals = self._get_clean(column)
        n = int(vals.size)
        if n < 2:
            raise ValueError("过程能力分析有效数据不足")
        sub = max(1, int(round(subgroup)))
        mean = float(np.mean(vals))
        sd_overall = float(np.std(vals, ddof=1))

        # 组内标准差估计（与 Minitab Rbar/d2 或平均移动极差/d2(2) 一致）
        if sub == 1:
            mr = np.abs(np.diff(vals))
            sd_within = float(np.mean(mr)) / _D2[2] if mr.size > 0 else sd_overall
        else:
            k = n // sub
            if k < 1:
                sd_within = sd_overall
            else:
                groups = vals[: k * sub].reshape(k, sub)
                if sub in _D2:
                    ranges = np.ptp(groups, axis=1)
                    sd_within = float(np.mean(ranges)) / _D2[sub]
                else:
                    stds = np.std(groups, axis=1, ddof=1)
                    sd_within = float(np.mean(stds)) / _c4(sub)

        cp = cpk = pp = ppk = cpm = None
        if lsl is not None and usl is not None and usl > lsl:
            if sd_within > 0:
                cp = (usl - lsl) / (6.0 * sd_within)
            if sd_overall > 0:
                pp = (usl - lsl) / (6.0 * sd_overall)
            if target is not None:
                denom = 6.0 * math.sqrt(sd_overall * sd_overall + (mean - float(target)) ** 2)
                if denom > 0:
                    cpm = (usl - lsl) / denom

        if sd_within > 0:
            cands = []
            if usl is not None:
                cands.append((usl - mean) / (3.0 * sd_within))
            if lsl is not None:
                cands.append((mean - lsl) / (3.0 * sd_within))
            if cands:
                cpk = min(cands)

        ppm_total = 0.0
        if sd_overall > 0:
            cands = []
            if usl is not None:
                cands.append((usl - mean) / (3.0 * sd_overall))
                ppm_total += float(scipy_stats.norm.sf(usl, loc=mean, scale=sd_overall)) * 1e6
            if lsl is not None:
                cands.append((mean - lsl) / (3.0 * sd_overall))
                ppm_total += float(scipy_stats.norm.cdf(lsl, loc=mean, scale=sd_overall)) * 1e6
            if cands:
                ppk = min(cands)
        else:
            ppm_total = None

        raw_metrics = {
            "CP": cp,
            "CPK": cpk,
            "PP": pp,
            "PPK": ppk,
            "CPM": cpm,
            "PPMT": ppm_total,
            "SDT": sd_within,
            "SDO": sd_overall,
        }
        raw = f"Python Fallback CAPA (n={n}, subgroup={sub}, SDT={sd_within:.6g}, SDO={sd_overall:.6g})"
        return raw_metrics, raw

    def xbar_r(self, column: int = 1, subgroup: int = 5) -> dict:
        vals = self._get_clean(column)
        sub = int(round(subgroup))
        if sub < 2 or sub > 25:
            raise ValueError(f"纯 Python Xbar-R 子组大小需在 2–25 之间（当前 {sub}）")
        k = int(vals.size) // sub
        if k < 2:
            raise ValueError(f"有效数据量不足以形成至少 2 个大小为 {sub} 的子组")
        groups = vals[: k * sub].reshape(k, sub)
        xbars = np.mean(groups, axis=1)
        ranges = np.ptp(groups, axis=1)
        cl_x = float(np.mean(xbars))
        cl_r = float(np.mean(ranges))
        a2, d3, d4 = _A2[sub], _D3[sub], _D4[sub]
        lcl_x = cl_x - a2 * cl_r
        ucl_x = cl_x + a2 * cl_r
        lcl_r = d3 * cl_r
        ucl_r = d4 * cl_r
        points = [[float(x), float(r)] for x, r in zip(xbars, ranges)]
        return {
            "chart": "Xbar-R",
            "subgroup": sub,
            "center": [cl_x, cl_r],
            "limits": [lcl_x, ucl_x, lcl_r, ucl_r],
            "points": points,
        }

    def imr(self, column: int = 1) -> dict:
        vals = self._get_clean(column)
        n = int(vals.size)
        if n < 3:
            raise ValueError(f"I-MR 控制图至少需要 3 个数值（当前 {n} 个）")
        mrs = np.abs(np.diff(vals))
        cl_i = float(np.mean(vals))
        cl_mr = float(np.mean(mrs))
        sigma_i = cl_mr / _D2[2]
        lcl_i = cl_i - 3.0 * sigma_i
        ucl_i = cl_i + 3.0 * sigma_i
        lcl_mr = 0.0
        ucl_mr = _D4[2] * cl_mr
        points: list[list[float | None]] = [[float(vals[0]), None]]
        for idx in range(1, n):
            points.append([float(vals[idx]), float(mrs[idx - 1])])
        return {
            "chart": "I-MR",
            "subgroup": 1,
            "center": [cl_i, cl_mr],
            "limits": [lcl_i, ucl_i, lcl_mr, ucl_mr],
            "points": points,
        }

    def gage_rr(
        self,
        part_col: int = 1,
        oper_col: int = 2,
        meas_col: int = 3,
        *,
        studyvar: float = 6.0,
    ) -> tuple[dict, str]:
        """双因素交叉 ANOVA Gage R&R（α_interaction=0.25 自动合并策略，与 Minitab 一致）。"""
        parts = np.asarray(self._columns[int(part_col)], dtype=int)
        opers = np.asarray(self._columns[int(oper_col)], dtype=int)
        meas = np.asarray(self._columns[int(meas_col)], dtype=float)
        u_parts = np.unique(parts)
        u_opers = np.unique(opers)
        p_cnt = int(u_parts.size)
        o_cnt = int(u_opers.size)
        n_total = int(meas.size)
        r_cnt = n_total // (p_cnt * o_cnt)

        # 构建 3D 平衡数组 [part, oper, rep]
        grid = np.empty((p_cnt, o_cnt, r_cnt), dtype=float)
        p_idx = {val: i for i, val in enumerate(u_parts)}
        o_idx = {val: i for i, val in enumerate(u_opers)}
        fill = np.zeros((p_cnt, o_cnt), dtype=int)
        for p_v, o_v, m_v in zip(parts, opers, meas):
            pi, oi = p_idx[int(p_v)], o_idx[int(o_v)]
            ri = fill[pi, oi]
            grid[pi, oi, ri] = float(m_v)
            fill[pi, oi] = ri + 1

        grand = float(np.mean(grid))
        part_means = np.mean(grid, axis=(1, 2))
        oper_means = np.mean(grid, axis=(0, 2))
        cell_means = np.mean(grid, axis=2)

        ss_part = float(o_cnt * r_cnt * np.sum((part_means - grand) ** 2))
        ss_oper = float(p_cnt * r_cnt * np.sum((oper_means - grand) ** 2))
        ss_inter = float(
            r_cnt
            * np.sum(
                (cell_means - part_means[:, None] - oper_means[None, :] + grand) ** 2
            )
        )
        ss_equip = float(np.sum((grid - cell_means[:, :, None]) ** 2))

        df_part = p_cnt - 1
        df_oper = o_cnt - 1
        df_inter = df_part * df_oper
        df_equip = p_cnt * o_cnt * (r_cnt - 1)

        ms_part = ss_part / df_part
        ms_oper = ss_oper / df_oper
        ms_inter = ss_inter / df_inter
        ms_equip = ss_equip / df_equip

        # Minitab 默认交互项检验 α = 0.25：若不显著则并入重复性误差
        f_inter = (ms_inter / ms_equip) if ms_equip > 0 else float("inf")
        p_inter = float(scipy_stats.f.sf(f_inter, df_inter, df_equip)) if np.isfinite(f_inter) else 0.0

        if p_inter > 0.25:
            ms_repeat = (ss_inter + ss_equip) / (df_inter + df_equip)
            var_repeat = max(0.0, ms_repeat)
            var_inter = 0.0
            var_oper = max(0.0, (ms_oper - ms_repeat) / (p_cnt * r_cnt))
            var_part = max(0.0, (ms_part - ms_repeat) / (o_cnt * r_cnt))
            pooled = True
        else:
            var_repeat = max(0.0, ms_equip)
            var_inter = max(0.0, (ms_inter - ms_equip) / r_cnt)
            var_oper = max(0.0, (ms_oper - ms_inter) / (p_cnt * r_cnt))
            var_part = max(0.0, (ms_part - ms_inter) / (o_cnt * r_cnt))
            pooled = False

        var_repro = var_oper + var_inter
        var_grr = var_repeat + var_repro
        var_total = var_grr + var_part

        def _entry(var_comp: float) -> dict:
            sd_val = math.sqrt(max(0.0, var_comp))
            sv_val = sd_val * float(studyvar)
            pct_contrib = (var_comp / var_total * 100.0) if var_total > 0 else 0.0
            pct_sv = (sd_val / math.sqrt(var_total) * 100.0) if var_total > 0 else 0.0
            return {
                "var_comp": var_comp,
                "pct_contribution": pct_contrib,
                "sd": sd_val,
                "study_var": sv_val,
                "pct_study_var": pct_sv,
            }

        sd_grr = math.sqrt(max(0.0, var_grr))
        sd_part = math.sqrt(max(0.0, var_part))
        ndc = max(1, int(math.floor(1.41 * sd_part / sd_grr))) if sd_grr > 0 else 1

        data = {
            "Total Gage R&R": _entry(var_grr),
            "Repeatability": _entry(var_repeat),
            "Reproducibility": _entry(var_repro),
            "Operator": _entry(var_oper),
            "Operator*Part": _entry(var_inter),
            "Part-to-Part": _entry(var_part),
            "Total Variation": _entry(var_total),
            "distinct_categories": ndc,
        }
        raw = (
            f"Python Fallback Crossed ANOVA Gage R&R "
            f"(parts={p_cnt}, opers={o_cnt}, reps={r_cnt}, interaction_p={p_inter:.4f}, pooled={pooled})"
        )
        return data, raw
