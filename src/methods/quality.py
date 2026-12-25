# -*- coding: utf-8 -*-
"""质量工程方法：过程能力分析、Xbar-R/I-MR 控制图、测量系统分析（Gage R&R）。"""
from __future__ import annotations

from pathlib import Path
from typing import Mapping

import numpy as np

from .. import charts
from .. import spc
from ..common import fmt_num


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
