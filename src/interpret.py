# -*- coding: utf-8 -*-
"""AI 解读层：把分析结果 dict 转成中文解读与建议。

两级机制
--------
1. **本地规则引擎（默认）**：按分析方法解释关键指标、指出风险、给出建议。
   离线、确定、毫秒级，任何环境都可用。
2. **可选 LLM 增强**：配置环境变量后调用 OpenAI 兼容接口，生成更自然的解读；
   调用失败或未配置时自动回退到规则引擎，不影响分析主流程。

配置见 ``config/settings.py`` 的 LLM_* 项（WORKBENCH_LLM_* 环境变量）。
"""
from __future__ import annotations

import json
import logging
import re
from urllib import request

from config.settings import (
    LLM_API_KEY,
    LLM_BASE_URL,
    LLM_ENABLED,
    LLM_MODEL,
    LLM_TIMEOUT,
    get_llm_config,
)

log = logging.getLogger(__name__)

_CI_RE = re.compile(r"\[\s*(-?[\d.]+(?:[eE][-+]?\d+)?)\s*,\s*(-?[\d.]+(?:[eE][-+]?\d+)?)\s*\]")


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _num(metrics: dict, key: str):
    value = metrics.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _fmt(value, digits: int = 6) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        return f"{float(value):.{digits}g}"
    return str(value)


def _parse_ci(text):
    match = _CI_RE.search(str(text or ""))
    if not match:
        return None
    return float(match.group(1)), float(match.group(2))


def _is_significant(p_value, alpha: float) -> bool:
    if p_value is None:
        return False
    return float(p_value) <= alpha


def _capability_grade(cpk) -> str:
    if cpk is None:
        return "能力指数缺失，无法判定"
    if cpk >= 1.67:
        return "过程能力优秀（Cpk ≥ 1.67）"
    if cpk >= 1.33:
        return "过程能力充足（Cpk ≥ 1.33）"
    if cpk >= 1.0:
        return "过程能力勉强（1.00 ≤ Cpk < 1.33）"
    return "过程能力不足（Cpk < 1.00）"


def _strength(r) -> str:
    if r is None:
        return "无法判断"
    abs_r = abs(float(r))
    level = "弱" if abs_r < 0.3 else ("中等" if abs_r < 0.6 else "强")
    direction = "正" if r > 0 else ("负" if r < 0 else "")
    return f"{level}{direction}相关"


def _r2_level(r2) -> str:
    if r2 is None:
        return "无法判断"
    if r2 < 0.3:
        return "解释力较弱"
    if r2 < 0.6:
        return "解释力中等"
    if r2 < 0.9:
        return "解释力较强"
    return "解释力很强"


# ---------------------------------------------------------------------------
# 各方法的规则解读
# ---------------------------------------------------------------------------
def _describe_rule(result, metrics):
    n = _num(metrics, "N") or result.get("input", {}).get("n")
    mean = _num(metrics, "Mean")
    median = _num(metrics, "Median")
    sd = _num(metrics, "StDev")
    minimum = _num(metrics, "Minimum")
    maximum = _num(metrics, "Maximum")
    q1 = _num(metrics, "Q1")
    q3 = _num(metrics, "Q3")

    highlights = [f"有效样本量 n = {int(n) if n else '—'}"]
    cv = None
    if mean not in (None, 0) and sd is not None:
        cv = sd / abs(mean) * 100
        level = "较小" if cv < 15 else ("中等" if cv < 30 else "较大")
        highlights.append(f"变异系数 CV = {cv:.1f}%，数据相对变异{level}")
    if mean is not None and median is not None and sd not in (None, 0):
        if abs(mean - median) > 0.2 * sd:
            highlights.append(
                f"均值（{_fmt(mean)}）与中位数（{_fmt(median)}）差距较大，分布可能偏斜"
            )
    if None not in (q1, q3, minimum, maximum):
        highlights.append(
            f"数据范围 {_fmt(minimum)} ~ {_fmt(maximum)}，四分位距 IQR = {_fmt(q3 - q1)}"
        )

    summary = (
        f"共 {int(n) if n else '?'} 个有效观测，均值 {_fmt(mean)}，"
        f"中位数 {_fmt(median)}，标准差 {_fmt(sd)}。"
    )
    if cv is not None:
        summary += f"整体变异{'较小' if cv < 15 else ('中等' if cv < 30 else '较大')}。"

    advice = [
        "结合直方图 / 箱线图 / 运行图检查异常值、偏态和随时间的漂移。",
        "若要继续做 t 检验、方差分析或过程能力分析，建议先做正态性检验。",
    ]
    return {"summary": summary, "highlights": highlights, "advice": advice}


def _normality_rule(result, metrics):
    p_text = metrics.get("P 值")
    alpha = float(result.get("alpha") or 0.05)
    n = metrics.get("样本量 N")
    conclusion = result.get("conclusion", "")
    rejected = "拒绝正态性假设" in conclusion and "不能拒绝" not in conclusion

    summary = (
        f"Anderson-Darling 检验 P 值 = {p_text}（α = {alpha}）："
        f"{'拒绝' if rejected else '不能拒绝'}正态性假设。"
    )
    highlights = [f"P 值 {p_text}，显著性水平 α = {alpha}"]
    if n is not None:
        highlights.append(f"样本量 n = {n}")
    if rejected:
        highlights.append("数据显著偏离正态分布，后续参数方法（t 检验/Cpk/控制图）的假设可能不成立")
    else:
        highlights.append("未发现显著偏离正态的证据，可继续使用基于正态假设的方法")

    advice = [
        "结合直方图与 Q-Q 图确认偏离的形态（偏态 / 厚尾 / 离群点）。",
    ]
    if rejected:
        advice.append(
            "可尝试 Box-Cox / Johnson 变换后再分析，或改用非参数方法（Mann-Whitney、Kruskal-Wallis 等）。"
        )
    if n is not None and n < 20:
        advice.append("样本量较小，正态性检验功效有限；结论仅供参考，建议增加样本量。")
    return {"summary": summary, "highlights": highlights, "advice": advice}


def _correlation_rule(result, metrics):
    columns = result.get("input", {}).get("columns") or ["X", "Y"]
    x_name, y_name = (columns + ["X", "Y"])[:2]
    r = _num(metrics, "Pearson 相关系数 r")
    p_value = _num(metrics, "Pearson P 值")
    rho = _num(metrics, "Spearman 相关系数 ρ")
    rho_p = _num(metrics, "Spearman P 值")
    alpha = float(result.get("alpha") or 0.05)

    significant = _is_significant(p_value, alpha)
    summary = (
        f"{x_name} 与 {y_name} 的 Pearson 相关系数 r = {_fmt(r)}（P = {_fmt(p_value)}，"
        f"{'达到显著水平' if significant else '未达到显著水平'}），"
        f"Spearman ρ = {_fmt(rho)}。总体表现为{_strength(r)}。"
    )
    highlights = [f"相关系数 r = {_fmt(r)}，{_strength(r)}"]
    if p_value is not None:
        highlights.append(
            f"P = {_fmt(p_value)}，在 α = {alpha} 下{'显著' if significant else '不显著'}"
        )
    if r is not None and rho is not None and abs(r - rho) > 0.1:
        highlights.append(
            f"Pearson 与 Spearman 差异较大（|r - ρ| = {abs(r - rho):.2f}），提示可能存在非线性关系或异常值影响"
        )
    advice = [
        "相关不等于因果，解释时避免直接下因果结论。",
        "结合散点图确认线性趋势、异常值和分组结构。",
    ]
    if r is not None and rho is not None and abs(r - rho) > 0.1:
        advice.append("若关系明显非线性，可尝试 Spearman 相关或对变量做变换后再回归。")
    return {"summary": summary, "highlights": highlights, "advice": advice}


def _regression_rule(result, metrics):
    equation = metrics.get("回归方程", "")
    r2 = _num(metrics, "R²")
    slope_p = _num(metrics, "斜率 P 值")
    model_p = _num(metrics, "模型 P 值")
    residual_se = _num(metrics, "残差标准误")
    alpha = float(result.get("alpha") or 0.05)

    summary = f"{equation}。R² = {_fmt(r2)}（{_r2_level(r2)}），模型 P = {_fmt(model_p)}。"
    highlights = []
    if r2 is not None:
        highlights.append(f"R² = {_fmt(r2)}，模型可解释约 {r2 * 100:.1f}% 的变异")
    if slope_p is not None:
        highlights.append(
            f"斜率 P = {_fmt(slope_p)}，在 α = {alpha} 下"
            f"{'显著' if _is_significant(slope_p, alpha) else '不显著'}"
        )
    if residual_se is not None:
        highlights.append(f"残差标准误 = {_fmt(residual_se)}，反映预测误差的典型大小")
    highlights.append(_r2_level(r2))

    advice = [
        "检查残差图（残差 vs 拟合值、残差 Q-Q 图）：若出现弯曲/漏斗状/明显离群点，说明线性模型假设可能不成立。",
        "R² 高不代表因果关系，解释时保持谨慎。",
        "避免在自变量取值范围之外外推预测。",
    ]
    return {"summary": summary, "highlights": highlights, "advice": advice}


def _find_ci(metrics: dict, *prefixes: str):
    """兼容不同置信水平（如 95% / 99% 置信区间）的指标查找。"""
    for key, value in metrics.items():
        text = str(key)
        if "置信区间" in text and (not prefixes or any(prefix in text for prefix in prefixes)):
            parsed = _parse_ci(value)
            if parsed is not None:
                return text, parsed
    return None, None


def _one_sample_t_rule(result, metrics):
    alpha = float(result.get("alpha") or 0.05)
    p_value = _num(metrics, "P 值")
    mean = _num(metrics, "样本均值")
    mu0 = _num(metrics, "原假设均值 μ0")
    ci_label, ci = _find_ci(metrics)
    rejected = "拒绝原假设" in result.get("conclusion", "") and "不能拒绝" not in result.get(
        "conclusion", ""
    )

    summary = (
        f"样本均值 {_fmt(mean)} 与 μ0 = {_fmt(mu0)} 比较，t 检验 P = {_fmt(p_value)}，"
        f"在 α = {alpha} 下{'拒绝' if rejected else '不能拒绝'}原假设。"
    )
    highlights = [f"P 值 = {_fmt(p_value)}"]
    if ci:
        highlights.append(f"均值 {ci_label} = [{ci[0]:.6g}, {ci[1]:.6g}]")
        if mu0 is not None:
            contains = ci[0] <= mu0 <= ci[1]
            highlights.append(
                "置信区间" + ("包含" if contains else "不包含") + " μ0"
            )
    advice = [
        "统计显著不等于实际重要，结合置信区间和业务容差判断差异是否有意义。",
        "若样本量较小，检验功效有限；若样本量很大，微小差异也可能显著。",
    ]
    return {"summary": summary, "highlights": highlights, "advice": advice}


def _two_sample_t_rule(result, metrics):
    alpha = float(result.get("alpha") or 0.05)
    p_value = _num(metrics, "P 值")
    diff = _num(metrics, "均值差")
    ci_label, ci = _find_ci(metrics)
    columns = result.get("input", {}).get("columns") or ["组 A", "组 B"]
    name_a, name_b = (columns + ["组 A", "组 B"])[:2]
    rejected = "拒绝原假设" in result.get("conclusion", "") and "不能拒绝" not in result.get(
        "conclusion", ""
    )

    summary = (
        f"{name_a} 与 {name_b} 的均值差为 {_fmt(diff)}，Welch t 检验 P = {_fmt(p_value)}，"
        f"在 α = {alpha} 下{'存在显著差异' if rejected else '未发现显著差异'}。"
    )
    highlights = [f"均值差 = {_fmt(diff)}，P = {_fmt(p_value)}"]
    if ci:
        highlights.append(f"{ci_label} = [{ci[0]:.6g}, {ci[1]:.6g}]")
        highlights.append("区间" + ("包含" if ci[0] <= 0 <= ci[1] else "不包含") + " 0（无差异）")
    advice = [
        "Welch 检验不假设方差齐，通常比合并方差 t 检验更稳健。",
        "关注效应大小与业务意义；若数据明显非正态或样本很小，可考虑 Mann-Whitney 检验。",
        "结合箱线图检查分布形状、异常值和两组离散程度差异。",
    ]
    return {"summary": summary, "highlights": highlights, "advice": advice}


def _paired_t_rule(result, metrics):
    alpha = float(result.get("alpha") or 0.05)
    p_value = _num(metrics, "P 值")
    mean_diff = _num(metrics, "差值均值（后 - 前）")
    ci_label, ci = _find_ci(metrics)
    rejected = "拒绝原假设" in result.get("conclusion", "") and "不能拒绝" not in result.get(
        "conclusion", ""
    )

    summary = (
        f"前后差值的均值为 {_fmt(mean_diff)}，配对 t 检验 P = {_fmt(p_value)}，"
        f"在 α = {alpha} 下{'差异显著' if rejected else '未发现显著差异'}。"
    )
    highlights = [f"平均变化 = {_fmt(mean_diff)}，P = {_fmt(p_value)}"]
    if ci:
        highlights.append(f"{ci_label} = [{ci[0]:.6g}, {ci[1]:.6g}]")
    advice = [
        "配对设计可消除个体间差异，结论比独立样本比较更灵敏。",
        "注意是否存在顺序效应、学习效应或时间趋势，必要时设置对照。",
        "差值样本较小时，差值正态性假设值得用残差/直方图检查。",
    ]
    return {"summary": summary, "highlights": highlights, "advice": advice}


def _anova_rule(result, metrics):
    alpha = float(result.get("alpha") or 0.05)
    f_value = _num(metrics, "F 值")
    p_value = _num(metrics, "P 值")
    eta2 = _num(metrics, "效应量 η²")
    levene_p = _num(metrics, "Levene 方差齐性 P 值")
    tukey_pairs = metrics.get("Tukey HSD 显著组对") or []
    if isinstance(tukey_pairs, str):
        tukey_pairs = [tukey_pairs]
    tukey_pairs = [item for item in tukey_pairs if item and item != "无"]
    groups = metrics.get("分组统计")
    rejected = "拒绝原假设" in result.get("conclusion", "") and "不能拒绝" not in result.get(
        "conclusion", ""
    )

    summary = (
        f"{int(metrics.get('分组数', 0))} 组比较：F = {_fmt(f_value)}，P = {_fmt(p_value)}，"
        f"η² = {_fmt(eta2)}，在 α = {alpha} 下{'组间差异显著' if rejected else '未发现显著组间差异'}。"
    )
    highlights = [f"F = {_fmt(f_value)}，P = {_fmt(p_value)}"]
    if groups:
        highlights.append(f"各组情况：{groups}")
    if eta2 is not None:
        level = "很小" if eta2 < 0.01 else ("小" if eta2 < 0.06 else ("中等" if eta2 < 0.14 else "大"))
        highlights.append(f"效应量 η² = {_fmt(eta2)}（{level}效应）")
    if levene_p is not None:
        highlights.append(
            f"Levene 方差齐性检验 P = {_fmt(levene_p)}（{'方差可能不齐' if levene_p <= alpha else '未见显著方差不齐'}）"
        )
    if tukey_pairs:
        highlights.append(f"Tukey HSD 显著差异组对：{'、'.join(tukey_pairs)}")

    advice = []
    if rejected and tukey_pairs:
        advice.append("结合 Tukey HSD 事后多重比较表与置信区间，聚焦差异显著且具有业务意义的组对。")
    elif rejected:
        advice.append("若组间差异显著，建议做事后多重比较（如 Tukey HSD）确定具体哪些组不同。")
    if levene_p is not None and levene_p <= alpha:
        advice.append("Levene 检验提示各组方差可能不齐，建议结合 Kruskal-Wallis 非参数检验复核结论。")
    else:
        advice.append("检查方差齐性（Levene 检验）和残差诊断；方差不齐或非正态时可用 Kruskal-Wallis 检验。")
    advice.append("不显著不等于没有差异，可能受样本量/检验功效限制。")
    return {"summary": summary, "highlights": highlights, "advice": advice}


def _mann_whitney_rule(result, metrics):
    alpha = float(result.get("alpha") or 0.05)
    u_stat = _num(metrics, "U 统计量")
    p_value = _num(metrics, "P 值")
    effect_r = _num(metrics, "效应量（秩双列相关 r）")
    med_diff = _num(metrics, "中位数差")
    columns = result.get("input", {}).get("columns") or ["组 A", "组 B"]
    name_a, name_b = (columns + ["组 A", "组 B"])[:2]
    rejected = "拒绝原假设" in result.get("conclusion", "") and "不能拒绝" not in result.get(
        "conclusion", ""
    )

    summary = (
        f"{name_a} 与 {name_b} 的 Mann-Whitney U 检验：U = {_fmt(u_stat)}，P = {_fmt(p_value)}，"
        f"在 α = {alpha} 下{'分布位置存在显著差异' if rejected else '未发现显著差异'}。"
    )
    highlights = [f"U = {_fmt(u_stat)}，P = {_fmt(p_value)}"]
    if med_diff is not None:
        highlights.append(f"中位数差（{name_a} - {name_b}）= {_fmt(med_diff)}")
    if effect_r is not None:
        abs_r = abs(effect_r)
        level = "小" if abs_r < 0.3 else ("中等" if abs_r < 0.5 else "大")
        highlights.append(f"秩双列相关 r = {_fmt(effect_r)}（{level}效应）")
    advice = [
        "Mann-Whitney U 检验不依赖正态性假设，适合偏态数据或存在离群点的两组比较。",
        "结合箱线图检查两组分布形状是否相近；若形状差异很大，P 值反映的是整体随机占优而非单纯中位数差。",
    ]
    return {"summary": summary, "highlights": highlights, "advice": advice}


def _kruskal_rule(result, metrics):
    alpha = float(result.get("alpha") or 0.05)
    h_stat = _num(metrics, "H 统计量")
    p_value = _num(metrics, "P 值")
    eps2 = _num(metrics, "效应量 ε²")
    groups = metrics.get("分组统计")
    rejected = "拒绝原假设" in result.get("conclusion", "") and "不能拒绝" not in result.get(
        "conclusion", ""
    )

    summary = (
        f"{int(metrics.get('分组数', 0))} 组 Kruskal-Wallis 非参数比较：H = {_fmt(h_stat)}，"
        f"P = {_fmt(p_value)}，ε² = {_fmt(eps2)}，在 α = {alpha} 下"
        f"{'组间分布差异显著' if rejected else '未发现显著组间差异'}。"
    )
    highlights = [f"H = {_fmt(h_stat)}，P = {_fmt(p_value)}"]
    if groups:
        highlights.append(f"各组中位数：{groups}")
    if eps2 is not None:
        level = "很小" if eps2 < 0.01 else ("小" if eps2 < 0.06 else ("中等" if eps2 < 0.14 else "大"))
        highlights.append(f"效应量 ε² = {_fmt(eps2)}（{level}效应）")
    advice = [
        "Kruskal-Wallis 是单因素方差分析的非参数替代方法，对偏态和异常值更稳健。",
        "若整体差异显著，可对关键组对做 Mann-Whitney U 两两比较并结合 Bonferroni 校正控制多重比较误差。",
    ]
    return {"summary": summary, "highlights": highlights, "advice": advice}


def _capability_rule(result, metrics):
    cp = _num(metrics, "Cp")
    cpk = _num(metrics, "Cpk")
    pp = _num(metrics, "Pp")
    ppk = _num(metrics, "Ppk")
    cpm = _num(metrics, "Cpm")
    ppm = _num(metrics, "PPM 合计（预期）")
    lsl = metrics.get("规格下限 LSL")
    usl = metrics.get("规格上限 USL")
    subgroup = metrics.get("子组大小")
    n = _num(metrics, "样本量 N")

    summary = (
        f"过程能力：Cp = {_fmt(cp)}，Cpk = {_fmt(cpk)}，Pp = {_fmt(pp)}，Ppk = {_fmt(ppk)}。"
        f"{_capability_grade(cpk)}。"
    )
    highlights = [f"能力等级：{_capability_grade(cpk)}"]
    if lsl is not None or usl is not None:
        highlights.append(f"规格限：LSL = {lsl if lsl is not None else '未设置'}，USL = {usl if usl is not None else '未设置'}")
    if cp is not None and cpk is not None and cp - cpk > 0.2:
        highlights.append(
            f"Cp（{_fmt(cp)}）明显高于 Cpk（{_fmt(cpk)}），说明过程中心偏离规格中心，优先调整中心"
        )
    if cpk is not None and ppk is not None and cpk - ppk > 0.1:
        highlights.append(
            f"Ppk（{_fmt(ppk)}）低于 Cpk（{_fmt(cpk)}），说明整体波动大于组内波动，过程可能存在漂移或异常波动"
        )
    if ppm is not None:
        highlights.append(f"预期不良率约 {int(round(ppm))} PPM（约 {ppm / 10000:.2f}%）")
    if cpm is not None:
        highlights.append(f"Cpm = {_fmt(cpm)}（考虑与目标值偏离）")
    if n is not None:
        highlights.append(
            f"样本量 n = {int(round(n))}，子组大小 = {subgroup if subgroup is not None else '—'}"
        )

    advice = [
        "能力不足时先查特殊原因（用控制图确认过程是否受控），再降低普通原因变异。",
        "若 Cp 与 Cpk 差距大，优先把过程均值调整到规格中心；若 Cp 本身偏低，需要降低变异。",
        "确认规格限来自真实客户要求，并注意样本量、子组划分和正态性假设对结果的影响。",
    ]
    return {"summary": summary, "highlights": highlights, "advice": advice}


def _control_chart_rule(result, metrics):
    chart = "Xbar-R" if "Xbar 图判异规则" in metrics or "Xbar 图超限点数" in metrics else "I-MR"
    top_lines = metrics.get("Xbar 图判异规则") or metrics.get("I 图判异规则") or []
    bottom_lines = metrics.get("R 图判异规则") or metrics.get("MR 图判异规则") or []
    triggered = metrics.get("触发判异规则") or []
    rule_numbers = set()
    for item in triggered:
        match = re.search(r"\d+", str(item))
        if match:
            rule_numbers.add(int(match.group()))

    if not top_lines and not bottom_lines:
        summary = f"{chart} 控制图未触发 8 条判异规则，过程可视为统计受控。"
        highlights = ["所有描点均未命中判异规则", "控制限基于当前数据估计"]
        advice = [
            "过程受控不代表满足规格要求，建议结合过程能力分析（Cpk/Ppk）评估。",
            "持续监控；当过程发生变更或数据积累足够后，可重新估计控制限。",
        ]
        return {"summary": summary, "highlights": highlights, "advice": advice}

    summary = (
        f"{chart} 控制图触发 {len(rule_numbers) if rule_numbers else len(triggered)} 类"
        f"判异规则（{'、'.join(f'规则{n}' for n in sorted(rule_numbers)) or '详见要点'}），"
        "提示存在特殊原因变异。"
    )
    highlights = []
    if top_lines:
        highlights.extend(f"上图：{line}" for line in top_lines[:4])
    if bottom_lines:
        highlights.extend(f"下图：{line}" for line in bottom_lines[:4])

    advice = []
    if rule_numbers & {1, 5, 6}:
        advice.append(
            "规则 1/5/6 命中：点的波动接近或超出控制限，优先排查变异增大、测量误差或混入不同批次。"
        )
    if 2 in rule_numbers:
        advice.append("规则 2 命中：连续多点偏在一侧，通常对应过程均值漂移，检查批次、设备参数或人员操作变化。")
    if rule_numbers & {3, 4}:
        advice.append("规则 3/4 命中：出现趋势或周期模式，常见原因包括刀具磨损、温度周期、耗材衰减。")
    if 7 in rule_numbers:
        advice.append("规则 7 命中：连续 15 点落在 1σ 内过于'整齐'，检查数据是否分层、控制限是否过宽或数据真实性。")
    if 8 in rule_numbers:
        advice.append("规则 8 命中：连续 8 点在 1σ 外，提示变异偏大，建议先降低普通原因变异。")
    advice.append("按时间点回溯人、机、料、法、环、测（5M1E），定位并消除特殊原因后再重新计算控制限。")
    return {"summary": summary, "highlights": highlights, "advice": advice}


def _generic_rule(result, metrics):
    conclusion = result.get("conclusion") or "分析完成。"
    highlights = [
        f"{key}：{_fmt(value)}" if isinstance(value, (int, float)) else f"{key}：{value}"
        for key, value in list(metrics.items())[:5]
    ]
    advice = [
        "结合图表与业务背景理解统计结果，必要时补充样本或换用更合适的分析方法。",
    ]
    return {"summary": conclusion, "highlights": highlights, "advice": advice}


def _gage_rr_rule(result, metrics):
    pct_grr = _num(metrics, "%研究变异（GRR）")
    pct_contrib = _num(metrics, "%贡献（GRR）")
    ndc = metrics.get("可区分类别数 NDC")
    repeatability = _num(metrics, "%贡献（重复性）")
    reproducibility = _num(metrics, "%贡献（再现性）")
    part_to_part = _num(metrics, "%贡献（部件间）")
    parts = metrics.get("部件数")
    operators = metrics.get("操作员数")
    trials = metrics.get("重复测量次数")

    if pct_grr is None:
        level = "无法判定测量系统能力"
    elif pct_grr < 10:
        level = "测量系统良好（%GRR < 10%）"
    elif pct_grr <= 30:
        level = "测量系统可接受（10% ≤ %GRR ≤ 30%），视应用与成本决定是否改进"
    else:
        level = "测量系统不可接受（%GRR > 30%），需要改进"

    summary = f"Gage R&R：%GRR = {_fmt(pct_grr)}%，NDC = {ndc if ndc is not None else '—'}。{level}。"
    highlights = []
    if pct_contrib is not None:
        highlights.append(f"量具 R&R 占总变异的 {pct_contrib:.2f}%（方差分量贡献率）")
    if None not in (repeatability, reproducibility):
        highlights.append(
            f"重复性 {repeatability:.2f}% vs 再现性 {reproducibility:.2f}%"
        )
    if part_to_part is not None:
        highlights.append(f"部件间变异占 {part_to_part:.2f}%")
    if ndc is not None and ndc < 5:
        highlights.append(f"可区分类别数 NDC = {ndc} < 5，测量系统难以可靠区分部件")
    if None not in (parts, operators, trials):
        highlights.append(f"研究设计：{parts} 部件 × {operators} 操作员 × {trials} 次重复")

    advice = []
    if pct_grr is not None and pct_grr > 30:
        advice.append("先降低量具 R&R 再谈过程改进：%GRR > 30% 时测量误差会掩盖真实过程变异。")
    elif pct_grr is not None and pct_grr > 10:
        advice.append("结合测量精度要求和改进成本，评估是否值得进一步降低 %GRR。")
    if None not in (repeatability, reproducibility):
        if repeatability > reproducibility * 1.5:
            advice.append("重复性占比更大：检查量具分辨力、夹具稳定性、读数方法和测量环境。")
        elif reproducibility > repeatability * 1.5:
            advice.append("再现性占比更大：统一操作规范、加强培训，并检查不同操作员之间的量具使用差异。")
    advice.append("确保测量顺序随机化、盲测，并让部件覆盖实际过程范围，否则结论可能失真。")
    return {"summary": summary, "highlights": highlights, "advice": advice}


def _doe_rule(result, metrics):
    r2 = _num(metrics, "R²")
    adj_r2 = _num(metrics, "调整 R²")
    significant = metrics.get("显著项") or []
    if isinstance(significant, str):
        significant = [significant] if significant else []
    significant = [item for item in significant if item and item != "无"]
    top_effects = metrics.get("效应排序（前 3）") or []
    curvature = str(metrics.get("曲率检验") or "")
    lack_of_fit = str(metrics.get("失拟检验") or "")
    alpha = result.get("alpha", 0.05)

    if r2 is None:
        fit_text = "模型拟合度无法计算"
    elif r2 >= 0.9:
        fit_text = f"模型解释了约 {r2 * 100:.1f}% 的响应变异"
    elif r2 >= 0.7:
        fit_text = f"模型解释了约 {r2 * 100:.1f}% 的响应变异，拟合程度中等"
    else:
        fit_text = f"模型只解释了约 {r2 * 100:.1f}% 的响应变异，拟合程度偏低"

    if significant:
        summary = (
            f"DOE 分析：{fit_text}；在 α={alpha} 下显著项为"
            f" {'、'.join(significant)}。"
        )
    else:
        summary = f"DOE 分析：{fit_text}；在 α={alpha} 下没有显著项。"

    highlights = [str(item) for item in top_effects[:3]]
    if r2 is not None:
        highlights.append(f"R² = {_fmt(r2)}，调整 R² = {_fmt(adj_r2)}")
    if "曲率显著" in curvature:
        highlights.append("中心点曲率检验显著，响应在试验中心附近可能存在弯曲")
    elif "无中心点" in curvature:
        highlights.append("未设置中心点，无法检验曲率")
    if "失拟检验 P" in lack_of_fit and "≤" in lack_of_fit:
        highlights.append("失拟检验显著，模型可能遗漏了重要项")
    elif "无重复运行" in lack_of_fit:
        highlights.append("没有仿行，无法估计纯误差与失拟")

    advice = []
    if significant:
        advice.append(
            f"优先针对显著项 {'、'.join(significant)} 做参数优化；"
            "不显著项可在后续试验中固定到低成本水平以减少运行。"
        )
    else:
        advice.append(
            "没有显著效应：先确认响应测量精度和试验范围是否足够，"
            "必要时增大因子水平差或降低噪声后再做试验。"
        )
    if "曲率显著" in curvature:
        advice.append(
            "曲率显著说明线性模型不足，建议加入中心点扩展为响应面设计（RSM），"
            "拟合二阶模型寻找最优区域。"
        )
    if "失拟检验 P" in lack_of_fit and "≤" in lack_of_fit:
        advice.append(
            "失拟显著：检查是否遗漏交互项或存在异常点，必要时增加仿行/中心点，"
            "或缩小结论的适用范围。"
        )
    advice.append("结论只在试验覆盖的因子范围内有效，外推到范围外需要额外验证。")
    return {"summary": summary, "highlights": highlights, "advice": advice}


def _multiple_regression_rule(result, metrics):
    alpha = float(result.get("alpha", 0.05))
    n = _num(metrics, "样本量 N") or result.get("input", {}).get("n")
    p = _num(metrics, "自变量数")
    r2 = _num(metrics, "R²")
    adj_r2 = _num(metrics, "调整 R²")
    f_p = _num(metrics, "模型 P 值")
    max_vif = _num(metrics, "最大 VIF")
    sig_factors = metrics.get("显著因子") or []
    if sig_factors == ["无"]:
        sig_factors = []
    baselines = metrics.get("分类基准水平") or []
    p_terms = _num(metrics, "回归项数（含虚拟变量）")

    sig = _is_significant(f_p, alpha)
    terms_note = f"（编码后 {int(p_terms)} 项）" if (baselines and p_terms) else ""
    summary = (
        f"多元线性回归（N={int(n) if n else '—'}，自变量 {int(p) if p else '—'} 个{terms_note}）："
        f"R²={_fmt(r2, 4)}，调整 R²={_fmt(adj_r2, 4)}（{_r2_level(r2)}），"
        f"模型整体{'显著' if sig else '不显著'}（P={_fmt(f_p, 4)}）。"
    )
    highlights = []
    if baselines:
        highlights.append(
            f"分类自变量已按虚拟变量（Dummy）纳入联合建模（基准水平：{'、'.join(str(b) for b in baselines)}），偏回归系数代表相对基准水平的独立偏移量"
        )
    if sig_factors:
        highlights.append(f"控制其余因子后真正独立显著的驱动因子：{'、'.join(str(s) for s in sig_factors)}")
    elif sig:
        highlights.append("模型整体显著但无单一因子显著，通常由自变量之间强共线性互相稀释所致")
    if r2 is not None and adj_r2 is not None and (r2 - adj_r2) > 0.08:
        highlights.append(f"调整 R²（{_fmt(adj_r2, 4)}）明显低于 R²（{_fmt(r2, 4)}），模型中存在冗余不显著自变量")
    if max_vif is not None:
        if max_vif >= 10.0:
            highlights.append(f"最大方差膨胀因子 VIF = {_fmt(max_vif, 3)} ≥ 10，自变量间存在严重多重共线性")
        elif max_vif >= 5.0:
            highlights.append(f"最大方差膨胀因子 VIF = {_fmt(max_vif, 3)} ≥ 5，自变量间存在中度多重共线性")
        else:
            highlights.append(f"最大 VIF = {_fmt(max_vif, 3)} < 5，自变量间共线性风险可控")

    advice = [
        "对比单因子相关筛查与多元回归结果：单因子显著但在多元回归中不显著的因子，往往只是与核心因子联动的伴随变量。",
    ]
    if max_vif is not None and max_vif >= 5.0:
        advice.append("建议剔除高 VIF 且业务上从属的冗余变量后重新拟合精简回归模型，使偏回归系数更稳健。")
    else:
        advice.append("可围绕独立显著因子安排受控试验（DOE）或制定工艺窗口控制限。")
    return {"summary": summary, "highlights": highlights, "advice": advice}


_RULES = {
    "描述性统计": _describe_rule,
    "正态性检验": _normality_rule,
    "相关性分析": _correlation_rule,
    "回归分析": _regression_rule,
    "多元线性回归": _multiple_regression_rule,
    "单样本 t 检验": _one_sample_t_rule,
    "双样本 t 检验": _two_sample_t_rule,
    "配对 t 检验": _paired_t_rule,
    "单因素方差分析": _anova_rule,
    "Mann-Whitney U 检验": _mann_whitney_rule,
    "Kruskal-Wallis 检验": _kruskal_rule,
    "过程能力分析": _capability_rule,
    "控制图（Xbar-R）": _control_chart_rule,
    "控制图（I-MR）": _control_chart_rule,
    "测量系统分析（Gage R&R）": _gage_rr_rule,
    "DOE 试验分析": _doe_rule,
}


def _rule_interpretation(result: dict) -> dict:
    method = result.get("method", "")
    metrics = result.get("metrics") or {}
    handler = _RULES.get(method, _generic_rule)
    try:
        return handler(result, metrics)
    except Exception as exc:  # noqa: BLE001 - 解读失败不应影响分析
        log.warning("规则解读失败（%s）：%s", method, exc)
        return _generic_rule(result, metrics)


# ---------------------------------------------------------------------------
# 可选 LLM 增强
# ---------------------------------------------------------------------------
def _effective_llm_config() -> dict:
    """合并模块级配置（兼容测试 mock）与当前环境变量。"""
    dynamic = get_llm_config()
    return {
        "enabled": bool(LLM_ENABLED) or dynamic["enabled"],
        "api_key": LLM_API_KEY or dynamic["api_key"],
        "base_url": (LLM_BASE_URL or dynamic["base_url"]).rstrip("/"),
        "model": LLM_MODEL or dynamic["model"],
        "timeout": float(LLM_TIMEOUT or dynamic["timeout"]),
    }


def _should_use_llm(use_llm) -> bool:
    if use_llm is False:
        return False
    cfg = _effective_llm_config()
    if not cfg["api_key"]:
        return False
    if use_llm is True:
        return True
    return bool(cfg["enabled"])


def build_llm_prompt(result: dict) -> list[dict]:
    """构造发给 LLM 的 messages（独立出来便于测试）。"""
    payload = {
        "分析方法": result.get("method"),
        "分析对象": result.get("input"),
        "方法参数": result.get("params"),
        "统计结果": result.get("metrics"),
        "系统结论": result.get("conclusion"),
    }
    tables = result.get("tables")
    if tables:
        payload["详细结果表"] = tables
    system = (
        "你是资深质量统计与六西格玛顾问。请基于给定的统计结果写中文解读：\n"
        "1) 一段总体结论；\n"
        "2) 3-5 条关键要点，解释指标含义与潜在风险；\n"
        "3) 2-3 条可执行建议。\n"
        "只能使用给定数据，绝对不要编造数值或显著性；语言简洁专业，控制在 400 字以内。"
    )
    user = "以下是本次分析结果 JSON：\n" + json.dumps(payload, ensure_ascii=False, indent=2)
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def _llm_interpretation(result: dict) -> str:
    cfg = _effective_llm_config()
    body = {
        "model": cfg["model"],
        "messages": build_llm_prompt(result),
        "temperature": 0.3,
    }
    req = request.Request(
        f"{cfg['base_url']}/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {cfg['api_key']}",
        },
        method="POST",
    )
    with request.urlopen(req, timeout=cfg["timeout"]) as response:  # noqa: S310 - 用户自行配置的接口
        payload = json.loads(response.read().decode("utf-8"))
    content = payload["choices"][0]["message"]["content"]
    return str(content).strip()


def build_interpretation(result: dict, use_llm=None) -> dict:
    """生成解读结果。

    返回 ``{"provider", "summary", "highlights", "advice", "llm_text"}``；
    LLM 调用失败或未配置时，``provider`` 为 ``"rules"``。
    """
    rules = _rule_interpretation(result)
    interpretation = {
        "provider": "rules",
        "summary": rules["summary"],
        "highlights": rules["highlights"],
        "advice": rules["advice"],
        "llm_text": None,
    }
    if _should_use_llm(use_llm):
        try:
            text = _llm_interpretation(result)
        except Exception as exc:  # noqa: BLE001 - 回退到规则解读
            log.warning("LLM 解读失败，已回退到本地规则：%s", exc)
        else:
            interpretation["provider"] = "llm"
            interpretation["llm_text"] = text
    return interpretation


def format_interpretation_text(interpretation: dict) -> str:
    """把解读格式化成适合 CLI / GUI 展示的文本。"""
    if not interpretation:
        return ""
    if interpretation.get("llm_text"):
        return interpretation["llm_text"]
    lines = [str(interpretation.get("summary") or "")]
    highlights = interpretation.get("highlights") or []
    if highlights:
        lines.append("")
        lines.append("关键要点：")
        lines.extend(f"· {item}" for item in highlights)
    advice = interpretation.get("advice") or []
    if advice:
        lines.append("")
        lines.append("建议：")
        lines.extend(f"· {item}" for item in advice)
    return "\n".join(lines)
