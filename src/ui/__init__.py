# -*- coding: utf-8 -*-
"""桌面工作台 UI 子包（主题、基础控件、弹窗、子面板与结果渲染器）。"""
from __future__ import annotations

from .classic_panel import ClassicPanelMixin
from .dialogs import (
    ChartViewerDialog,
    DesignDialog,
    ExportDialog,
    HistoryDialog,
    ScopeDialog,
    SettingsDialog,
    open_local_path,
)
from .explore_panel import ExplorePanelMixin
from .result_html import render_analysis_html, render_doe_html
from .result_panel import ResultPanelMixin
from .theme import STYLE
from .widgets import (
    AnalysisSignals,
    AnalysisWorker,
    CallableWorker,
    CancellableWorker,
    CheckableFactorList,
    CheckableItemDelegate,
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
    "ChartViewerDialog",
    "CheckableFactorList",
    "CheckableItemDelegate",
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
    "SettingsDialog",
    "open_local_path",
    "render_analysis_html",
    "render_doe_html",
]
