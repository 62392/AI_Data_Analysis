# -*- coding: utf-8 -*-
"""桌面工作台 UI 子包（主题、基础控件、弹窗、子面板与结果渲染器）。"""
from __future__ import annotations

from .classic_panel import ClassicPanelMixin
from .dialogs import DesignDialog, ExportDialog, HistoryDialog, ScopeDialog
from .explore_panel import ExplorePanelMixin
from .result_html import render_analysis_html, render_doe_html
from .result_panel import ResultPanelMixin
from .theme import STYLE
from .widgets import (
    AnalysisSignals,
    AnalysisWorker,
    CallableWorker,
    CancellableWorker,
    DataFramePreviewModel,
    DesignWorker,
    ElidedLabel,
    NoWheelComboBox,
    NoWheelSpinBox,
)

__all__ = [
    "AnalysisSignals",
    "AnalysisWorker",
    "CallableWorker",
    "CancellableWorker",
    "ClassicPanelMixin",
    "DataFramePreviewModel",
    "DesignDialog",
    "DesignWorker",
    "ElidedLabel",
    "ExplorePanelMixin",
    "ExportDialog",
    "HistoryDialog",
    "NoWheelComboBox",
    "NoWheelSpinBox",
    "ResultPanelMixin",
    "STYLE",
    "ScopeDialog",
    "render_analysis_html",
    "render_doe_html",
]
