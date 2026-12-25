# -*- coding: utf-8 -*-
"""分析方法注册表子包（按统计域拆分，顶层保持原有全部导出不变）。

子模块划分：
- ``spec``：``MethodSpec`` 定义
- ``descriptive``：描述性统计、正态性检验
- ``regression``：相关性分析、一元线性回归、多元线性回归
- ``hypothesis``：单/双/配对 t 检验、单因素 ANOVA、Mann-Whitney U、Kruskal-Wallis
- ``quality``：过程能力分析、Xbar-R / I-MR 控制图、测量系统分析（Gage R&R）
"""
from __future__ import annotations

from ..doe_analysis import run_doe_analysis
from .descriptive import (
    _normality_conclusion,
    _small_sample_note,
    run_describe,
    run_normality,
)
from .hypothesis import (
    _ci_label,
    _t_ci,
    run_anova,
    run_kruskal_wallis,
    run_mann_whitney,
    run_one_sample_t,
    run_paired_t,
    run_two_sample_t,
)
from .quality import (
    _capability_level,
    _clean_label,
    _control_chart_result,
    _encode_categories,
    _gage_level,
    _round_or_none,
    run_capability,
    run_gage_rr,
    run_imr,
    run_xbar_r,
)
from .regression import (
    _compute_vif_values,
    _correlation_strength,
    run_correlation,
    run_linear_regression,
    run_multiple_regression,
)
from .spec import MethodSpec

# ---------------------------------------------------------------------------
# 方法注册表：GUI / CLI / Agent 共用（严格保持原有方法顺序）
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
        column_kinds=("auto*", "numeric"),
        column_roles=("自变量 X（多选 2–15 列，支持数值与分类）", "因变量 Y"),
        description="Python（statsmodels OLS / GLM）多因素线性回归：支持数值与分类自变量混合建模（分类列自动 Dummy 虚拟变量编码），"
        "输出偏回归系数、标准化系数 Beta、Type II 因子整体偏 F 检验与 VIF 共线性诊断。",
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


__all__ = [
    "METHODS",
    "MethodSpec",
    "get_method",
    "method_infos",
    "method_labels",
    "run_anova",
    "run_capability",
    "run_correlation",
    "run_describe",
    "run_doe_analysis",
    "run_gage_rr",
    "run_imr",
    "run_kruskal_wallis",
    "run_linear_regression",
    "run_mann_whitney",
    "run_multiple_regression",
    "run_normality",
    "run_one_sample_t",
    "run_paired_t",
    "run_two_sample_t",
    "run_xbar_r",
]
