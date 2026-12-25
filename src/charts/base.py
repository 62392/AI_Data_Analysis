# -*- coding: utf-8 -*-
"""图表基础层：Matplotlib 配置、调色板、通用辅助函数与线程安全锁。"""
from __future__ import annotations

import functools
import logging
import threading
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from config.settings import CHART_DPI, FONT_FAMILY  # noqa: E402

log = logging.getLogger(__name__)

plt.rcParams["font.sans-serif"] = [FONT_FAMILY, "SimHei", "Arial Unicode MS"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["figure.facecolor"] = "#ffffff"
plt.rcParams["axes.facecolor"] = "#ffffff"
plt.rcParams["axes.edgecolor"] = "#dbe3ee"
plt.rcParams["axes.linewidth"] = 0.9
plt.rcParams["axes.spines.top"] = False
plt.rcParams["axes.spines.right"] = False
plt.rcParams["axes.titlesize"] = 11.5
plt.rcParams["axes.titleweight"] = "bold"
plt.rcParams["axes.titlepad"] = 10
plt.rcParams["axes.labelsize"] = 9.5
plt.rcParams["axes.labelpad"] = 6
plt.rcParams["text.color"] = "#0f172a"
plt.rcParams["axes.labelcolor"] = "#334155"
plt.rcParams["xtick.color"] = "#64748b"
plt.rcParams["ytick.color"] = "#64748b"
plt.rcParams["xtick.labelsize"] = 8.8
plt.rcParams["ytick.labelsize"] = 8.8
plt.rcParams["axes.grid"] = True
plt.rcParams["grid.color"] = "#e2e8f0"
plt.rcParams["grid.alpha"] = 0.65
plt.rcParams["grid.linestyle"] = "--"
plt.rcParams["grid.linewidth"] = 0.7
plt.rcParams["legend.frameon"] = True
plt.rcParams["legend.facecolor"] = "#ffffff"
plt.rcParams["legend.edgecolor"] = "#e2e8f0"
plt.rcParams["legend.framealpha"] = 0.92
plt.rcParams["legend.fontsize"] = 8.6

COLOR_MAIN = "#6366f1"
COLOR_ACCENT = "#ec4899"
COLOR_FILL = "#c7d2fe"

_PALETTE = [
    "#6366f1",
    "#10b981",
    "#ec4899",
    "#f59e0b",
    "#38bdf8",
    "#8b5cf6",
    "#14b8a6",
    "#64748b",
]

# 串行化 matplotlib pyplot 全局状态访问，确保多线程后台出图（Qt / MCP）安全无竞争
_PLOT_LOCK = threading.RLock()
_LOCK_STATE = threading.local()


def _save(fig, out_path, *, tight_rect=None) -> str:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if tight_rect is not None:
            fig.tight_layout(rect=tight_rect)
        else:
            fig.tight_layout()
        fig.savefig(out_path, dpi=CHART_DPI, bbox_inches="tight")
    finally:
        plt.close(fig)
    return str(out_path)


def _values_array(values) -> np.ndarray:
    return np.asarray([float(v) for v in values], dtype=float)


def _ci_pct(meta: dict) -> str:
    alpha = float(meta.get("alpha", 0.05))
    return f"{(1.0 - alpha) * 100:g}%"


def _subsample_indices(n: int, max_points: int = 3000) -> np.ndarray:
    """对超大规模散点/连线做等步长抽样，避免 matplotlib 渲染卡顿。"""
    if n <= max_points:
        return np.arange(n)
    return np.linspace(0, n - 1, max_points, dtype=int)


def _fmt_p(p) -> str:
    try:
        value = float(p)
    except (TypeError, ValueError):
        return str(p)
    if value < 0.001:
        return "<0.001"
    return f"{value:.4f}"


def _wrap_threadsafe(fn):
    if getattr(fn, "_is_threadsafe_wrapped", False):
        return fn

    @functools.wraps(fn)
    def _locked(*args, **kwargs):
        with _PLOT_LOCK:
            depth = getattr(_LOCK_STATE, "depth", 0)
            _LOCK_STATE.depth = depth + 1
            try:
                return fn(*args, **kwargs)
            finally:
                _LOCK_STATE.depth = depth
                if depth == 0:
                    # 仅在最外层退出时兜底清理可能残留的 figure，防止嵌套调用提前关闭外层画布
                    plt.close("all")

    _locked._is_threadsafe_wrapped = True
    return _locked


def wrap_module_figures(namespace: dict) -> None:
    """为模块内所有 ``*_figure`` / ``*_figures`` 函数套上线程安全锁。"""
    for name, obj in list(namespace.items()):
        if callable(obj) and (name.endswith("_figure") or name.endswith("_figures")):
            namespace[name] = _wrap_threadsafe(obj)
