# -*- coding: utf-8 -*-
"""桌面工作台 UI 子包（主题、基础控件、弹窗与结果渲染器）。"""
from __future__ import annotations

from .dialogs import DesignDialog, ExportDialog, HistoryDialog, ScopeDialog
from .result_html import render_analysis_html, render_doe_html
from .theme import STYLE
from .widgets import (
    AnalysisSignals,
    AnalysisWorker,
    CallableWorker,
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
    "DataFramePreviewModel",
    "DesignDialog",
    "DesignWorker",
    "ElidedLabel",
    "ExportDialog",
    "HistoryDialog",
    "NoWheelComboBox",
    "NoWheelSpinBox",
    "STYLE",
    "ScopeDialog",
    "render_analysis_html",
    "render_doe_html",
]
