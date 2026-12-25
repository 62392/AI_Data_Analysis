# -*- coding: utf-8 -*-
"""图表子包：按统计域拆分，统一保持线程安全锁与原有全部导出。

子模块划分：
- ``base``：Matplotlib 样式、调色板、保存/清理与线程安全锁 ``_PLOT_LOCK``
- ``distribution``：描述性统计、正态性、直方图/运行图/Q-Q/区间图/Multi-Vari/筛查排序图
- ``hypothesis``：单/双/配对 t 检验、ANOVA、Mann-Whitney U、Kruskal-Wallis
- ``regression``：相关散点图、一元/多元回归诊断图、相关性热力图、r & P 对照图
- ``quality``：过程能力、Sixpack、Xbar-R/I-MR 控制图、Gage R&R、DOE 效应图
"""
from __future__ import annotations

from .base import (
    COLOR_ACCENT,
    COLOR_FILL,
    COLOR_MAIN,
    _PALETTE,
    _PLOT_LOCK,
    _ci_pct,
    _fmt_p,
    _save,
    _subsample_indices,
    _values_array,
    _wrap_threadsafe,
)
from .distribution import (
    describe_figure,
    describe_figures,
    grouped_histogram_figure,
    histogram_fit_figure,
    interval_plot_figure,
    multi_vari_figure,
    normality_figure,
    normality_figures,
    qq_plot_figure,
    run_chart_figure,
    screening_pareto_figure,
)
from .hypothesis import (
    anova_figure,
    kruskal_figure,
    mann_whitney_figure,
    one_sample_t_figure,
    paired_t_figure,
    paired_t_figures,
    two_sample_t_figure,
)
from .quality import (
    _level_tick,
    capability_figure,
    capability_figures,
    control_chart_figure,
    control_chart_figures,
    doe_interactions_figure,
    doe_main_effects_figure,
    doe_pareto_figure,
    gage_rr_figure,
    gage_rr_figures,
    sixpack_figure,
)
from .regression import (
    corr_r_p_bar_figure,
    correlation_figure,
    correlation_heatmap_figure,
    grouped_scatter_figure,
    multiple_regression_figures,
    regression_figure,
    regression_figures,
)

__all__ = [
    "COLOR_ACCENT",
    "COLOR_FILL",
    "COLOR_MAIN",
    "anova_figure",
    "capability_figure",
    "capability_figures",
    "control_chart_figure",
    "control_chart_figures",
    "corr_r_p_bar_figure",
    "correlation_figure",
    "correlation_heatmap_figure",
    "describe_figure",
    "describe_figures",
    "doe_interactions_figure",
    "doe_main_effects_figure",
    "doe_pareto_figure",
    "gage_rr_figure",
    "gage_rr_figures",
    "grouped_histogram_figure",
    "grouped_scatter_figure",
    "histogram_fit_figure",
    "interval_plot_figure",
    "kruskal_figure",
    "mann_whitney_figure",
    "multi_vari_figure",
    "multiple_regression_figures",
    "normality_figure",
    "normality_figures",
    "one_sample_t_figure",
    "paired_t_figure",
    "paired_t_figures",
    "qq_plot_figure",
    "regression_figure",
    "regression_figures",
    "run_chart_figure",
    "screening_pareto_figure",
    "sixpack_figure",
    "two_sample_t_figure",
]
