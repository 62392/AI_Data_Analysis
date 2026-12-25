# -*- coding: utf-8 -*-
"""右侧数据预览与「分析结果与解读」面板：全屏模式、结果渲染、历史回看与报告导出。"""
from __future__ import annotations

import logging
import os
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QImageReader
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableView,
    QTextBrowser,
    QVBoxLayout,
)

from .. import report as report_module
from ..common import clean_label, log_progress
from ..export import export_report
from .dialogs import DesignDialog, ExportDialog, HistoryDialog
from .result_html import render_analysis_html, render_doe_html
from .widgets import CallableWorker, DataFramePreviewModel, DesignWorker, ElidedLabel

log = logging.getLogger("workbench.ui")


class ResultPanelMixin:
    """挂接在 ``QtWorkbench`` 上的数据预览区与分析结果/全屏/导出/历史回看逻辑。"""

    def _build_right_panels(self) -> QSplitter:
        """构建右侧垂直分栏：上半区数据预览与体检 + 下半区分析结果与全屏工具栏。"""
        right = QSplitter(Qt.Orientation.Vertical)
        right.setChildrenCollapsible(False)
        self.right_splitter = right

        preview_box = QGroupBox("当前范围预览与数据体检")
        self.preview_box = preview_box
        preview_layout = QVBoxLayout(preview_box)
        preview_layout.setContentsMargins(12, 14, 12, 10)
        preview_layout.setSpacing(6)
        self.preview_label = QLabel("选择文件后显示数据预览")
        self.preview_label.setObjectName("muted")
        self.preview_label.setWordWrap(True)
        preview_layout.addWidget(self.preview_label)
        self.profile_summary_label = QLabel("")
        self.profile_summary_label.setObjectName("sideInfo")
        self.profile_summary_label.setWordWrap(True)
        self.profile_summary_label.setVisible(False)
        preview_layout.addWidget(self.profile_summary_label)

        self.summary_row_banner = QFrame()
        self.summary_row_banner.setObjectName("warningBanner")
        self.summary_row_banner.setVisible(False)
        banner_row = QHBoxLayout(self.summary_row_banner)
        banner_row.setContentsMargins(9, 6, 9, 6)
        banner_row.setSpacing(8)
        self.summary_row_label = QLabel("")
        self.summary_row_label.setObjectName("warningText")
        self.summary_row_label.setWordWrap(True)
        banner_row.addWidget(self.summary_row_label, 1)
        self.exclude_summary_row_btn = QPushButton("一键排除汇总行")
        self.exclude_summary_row_btn.setObjectName("miniButton")
        self.exclude_summary_row_btn.clicked.connect(self.exclude_detected_summary_row)
        banner_row.addWidget(self.exclude_summary_row_btn, 0)
        preview_layout.addWidget(self.summary_row_banner)

        self.table = QTableView()
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(False)
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table_model = DataFramePreviewModel(self)
        self.table.setModel(self.table_model)
        preview_layout.addWidget(self.table, 1)
        right.addWidget(preview_box)

        result_box = QGroupBox("分析结果与解读")
        self.result_box = result_box
        result_layout = QVBoxLayout(result_box)
        result_layout.setContentsMargins(12, 14, 12, 10)
        result_layout.setSpacing(8)

        result_toolbar = QHBoxLayout()
        result_toolbar.setContentsMargins(0, 0, 0, 0)
        result_toolbar.setSpacing(6)
        self.result_meta_label = ElidedLabel("尚未生成分析结果", elide_mode=Qt.TextElideMode.ElideRight)
        self.result_meta_label.setObjectName("muted")
        result_toolbar.addWidget(self.result_meta_label, 1)

        self.fs_open_report_btn = QPushButton("打开目录")
        self.fs_open_report_btn.setObjectName("miniButton")
        self.fs_open_report_btn.setVisible(False)
        self.fs_open_report_btn.setEnabled(False)
        self.fs_open_report_btn.clicked.connect(self.open_report_dir)
        result_toolbar.addWidget(self.fs_open_report_btn)

        self.fs_export_btn = QPushButton("导出报告")
        self.fs_export_btn.setObjectName("miniButton")
        self.fs_export_btn.setVisible(False)
        self.fs_export_btn.setEnabled(False)
        self.fs_export_btn.clicked.connect(self.export_all)
        result_toolbar.addWidget(self.fs_export_btn)

        self.result_fullscreen_btn = QPushButton("⛶ 全屏查看")
        self.result_fullscreen_btn.setObjectName("miniButton")
        self.result_fullscreen_btn.setToolTip("全屏查看「分析结果与解读」与高清图表（快捷键 F11，按 Esc 退出）")
        self.result_fullscreen_btn.clicked.connect(lambda: self.toggle_result_fullscreen())
        result_toolbar.addWidget(self.result_fullscreen_btn)
        result_layout.addLayout(result_toolbar)

        self.result_view = QTextBrowser()
        self.result_view.setOpenExternalLinks(True)
        self.result_view.setPlaceholderText("运行分析后，统计结果、结论和 AI 解读会显示在这里。可点击右上角「全屏查看」放大浏览。")
        result_layout.addWidget(self.result_view, 1)
        right.addWidget(result_box)
        return right

    def toggle_result_fullscreen(self, enabled: bool | None = None) -> bool:
        """切换「分析结果与解读」面板全屏化视图，方便清晰浏览大图表与明细表。"""
        target_state = (not self.is_result_fullscreen) if enabled is None else bool(enabled)
        if target_state == self.is_result_fullscreen:
            return self.is_result_fullscreen

        if target_state:
            self._pre_fs_was_maximized = self.isMaximized()
            self._pre_fs_geometry = self.normalGeometry() if self.isMaximized() else self.geometry()
            self._pre_fs_main_sizes = list(self.main_splitter.sizes())
            self._pre_fs_right_sizes = list(self.right_splitter.sizes())

            for widget in (
                self.header_frame,
                self.source_box,
                self.sidebar_frame,
                self.plan_box,
                self.preview_box,
            ):
                widget.setVisible(False)
            self.page_layout.setContentsMargins(10, 10, 10, 10)
            self.fs_open_report_btn.setVisible(True)
            self.fs_export_btn.setVisible(True)
            self.fs_open_report_btn.setEnabled(self.open_report_button.isEnabled())
            self.fs_export_btn.setEnabled(self.export_button.isEnabled())
            self.result_fullscreen_btn.setText("✕ 退出全屏 (Esc)")
            self.result_fullscreen_btn.setObjectName("miniAccentButton")
            self.result_fullscreen_btn.style().unpolish(self.result_fullscreen_btn)
            self.result_fullscreen_btn.style().polish(self.result_fullscreen_btn)
            self.is_result_fullscreen = True
            self.showFullScreen()
            log_progress(log, "界面", "已进入「分析结果与解读」全屏模式（按 Esc 或 F11 退出）")
        else:
            for widget in (
                self.header_frame,
                self.source_box,
                self.sidebar_frame,
                self.plan_box,
                self.preview_box,
            ):
                widget.setVisible(True)
            self.page_layout.setContentsMargins(14, 12, 14, 12)
            self.fs_open_report_btn.setVisible(False)
            self.fs_export_btn.setVisible(False)
            self.result_fullscreen_btn.setText("⛶ 全屏查看")
            self.result_fullscreen_btn.setObjectName("miniButton")
            self.result_fullscreen_btn.style().unpolish(self.result_fullscreen_btn)
            self.result_fullscreen_btn.style().polish(self.result_fullscreen_btn)
            self.is_result_fullscreen = False
            if self._pre_fs_was_maximized:
                self.showMaximized()
            else:
                self.showNormal()
                if self._pre_fs_geometry is not None and self._pre_fs_geometry.isValid():
                    self.setGeometry(self._pre_fs_geometry)
            if self._pre_fs_main_sizes:
                self.main_splitter.setSizes(self._pre_fs_main_sizes)
            if self._pre_fs_right_sizes:
                self.right_splitter.setSizes(self._pre_fs_right_sizes)
            log_progress(log, "界面", "已退出全屏模式，恢复工作台布局")

        QTimer.singleShot(0, self._rerender_current_result)
        return self.is_result_fullscreen

    def exit_result_fullscreen(self) -> None:
        if self.is_result_fullscreen:
            self.toggle_result_fullscreen(False)

    def _rerender_current_result(self) -> None:
        """在窗口缩放或全屏切换后，按当前视口宽度重排结果页中的图表尺寸。"""
        if self.last_result is None:
            return
        scroll_bar = self.result_view.verticalScrollBar()
        prev_ratio = (
            scroll_bar.value() / scroll_bar.maximum()
            if scroll_bar is not None and scroll_bar.maximum() > 0
            else 0.0
        )
        if self.last_result_kind in ("analysis", "history") and isinstance(self.last_result.get("metrics"), dict):
            self.result_view.setHtml(self._render_result_html(self.last_result))
        elif self.last_result_kind == "doe":
            self.result_view.setHtml(self._render_doe_html(self.last_result))
        if scroll_bar is not None and scroll_bar.maximum() > 0:
            scroll_bar.setValue(int(round(prev_ratio * scroll_bar.maximum())))

    def _clear_current_result(self):
        self.last_result = None
        self.last_result_kind = None
        self.result_view.clear()
        self.result_meta_label.setText("尚未生成分析结果")
        self.open_report_button.setEnabled(False)
        self.export_button.setEnabled(False)
        self.fs_open_report_btn.setEnabled(False)
        self.fs_export_btn.setEnabled(False)

    def _invalidate_analysis_result(self):
        self._clear_current_result()
        self.status_label.setText("分析设置已更改，请重新运行分析")
        self.task_state_label.setText("当前结果已清除 · 请重新运行分析")
        self._update_stepper(3 if self.current_step == 4 else self.current_step)

    def _cached_image_size(self, path: Path) -> tuple[int, int] | None:
        key = str(path)
        cached = self._image_size_cache.get(key)
        if cached is not None:
            return cached
        img_size = QImageReader(key).size()
        if img_size.isValid() and img_size.width() > 0 and img_size.height() > 0:
            dims = (int(img_size.width()), int(img_size.height()))
            self._image_size_cache[key] = dims
            return dims
        return None

    def _render_result_html(self, result: dict) -> str:
        """委托独立 HTML 渲染模块输出统计报告页面。"""
        return render_analysis_html(
            result,
            viewport_width=self.result_view.viewport().width(),
            is_fullscreen=self.is_result_fullscreen,
            image_size_lookup=self._cached_image_size,
        )

    def _render_doe_html(self, result: dict) -> str:
        return render_doe_html(result)

    def _update_result_meta_label(self, result: dict) -> None:
        method = clean_label(result.get("method") or "分析结果")
        n_val = result.get("input", {}).get("n")
        n_charts = len(result.get("charts") or [])
        parts = [method]
        if n_val is not None:
            parts.append(f"n={n_val}")
        if n_charts:
            parts.append(f"{n_charts} 张图表")
        meta_text = " · ".join(parts)
        self.result_meta_label.setText(meta_text)
        self.result_meta_label.setToolTip(meta_text)

    def analysis_finished(self, result):
        self.last_result = result
        self.last_result_kind = "analysis"
        self.run_button.setEnabled(True)
        self._set_idle(f"分析完成 · n={result.get('input', {}).get('n', '—')}")
        self._update_result_meta_label(result)
        self.result_view.setHtml(self._render_result_html(result))
        self.open_report_button.setEnabled(True)
        self.export_button.setEnabled(True)
        self.fs_open_report_btn.setEnabled(True)
        self.fs_export_btn.setEnabled(True)
        self._update_stepper(4)

    def analysis_failed(self, error):
        log_progress(log, "错误", f"分析失败：{error}", level=logging.ERROR)
        self.run_button.setEnabled(True)
        self._set_idle("分析失败，可修改方案后重试")
        self.status_label.setText("分析失败")
        QMessageBox.critical(self, "分析失败", error)

    def open_report_dir(self):
        if self.last_result and self.last_result.get("run_dir"):
            os.startfile(self.last_result["run_dir"])

    def export_all(self):
        if not self.last_result:
            return
        dialog = ExportDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        formats = dialog.selected_formats()
        if not formats:
            QMessageBox.warning(self, "未选择格式", "至少选择一种导出格式。")
            return
        self._set_busy("正在生成报告文件…")
        worker = CallableWorker(export_report, self.last_result, formats=formats)
        worker.signals.finished.connect(self.export_finished)
        worker.signals.failed.connect(self.export_failed)
        self.active_worker = worker
        self.thread_pool.start(worker)

    def open_design_dialog(self):
        dialog = DesignDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            kwargs = dialog.values()
        except ValueError as exc:
            QMessageBox.warning(self, "参数有误", str(exc))
            return
        kwargs["out_root"] = str(self.output_root)
        self._set_busy("正在生成 DOE 设计…")
        worker = DesignWorker(kwargs)
        worker.signals.finished.connect(self.design_finished)
        worker.signals.failed.connect(self.operation_failed)
        self.active_worker = worker
        self.thread_pool.start(worker)

    def design_finished(self, result):
        self.last_result = result
        self.last_result_kind = "doe"
        self._set_idle("DOE 设计已生成")
        self.result_meta_label.setText("DOE 试验设计")
        self.result_view.setHtml(self._render_doe_html(result))
        self.open_report_button.setEnabled(True)
        self.export_button.setEnabled(True)
        self.fs_open_report_btn.setEnabled(True)
        self.fs_export_btn.setEnabled(True)
        self._update_stepper(4)
        log_progress(log, "完成", f"DOE 设计已生成 → {result.get('run_dir', '')}")

    def open_history_dialog(self, reports_root=None):
        target_root = reports_root if reports_root is not None else self.output_root
        runs = report_module.list_recent_runs(root=target_root, limit=30)
        if not runs:
            QMessageBox.information(self, "暂无历史报告", f"目录 {target_root} 中还没有已保存的分析或 DOE 记录。")
            return
        dialog = HistoryDialog(runs, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selected_run_dir:
            self.load_historical_result(dialog.selected_run_dir)

    def load_historical_result(self, run_dir: str | Path):
        """从历史报告目录加载 result.json 并在结果区展示。"""
        try:
            result = report_module.load_run_result(run_dir)
        except Exception as exc:  # noqa: BLE001
            log_progress(log, "错误", f"加载历史报告失败：{exc}", level=logging.ERROR)
            QMessageBox.critical(self, "加载历史报告失败", str(exc))
            return
        self.last_result = result
        if isinstance(result.get("metrics"), dict):
            self.last_result_kind = "history"
            self._update_result_meta_label(result)
            self.result_view.setHtml(self._render_result_html(result))
        else:
            self.last_result_kind = "doe"
            self.result_meta_label.setText("历史 DOE 设计")
            self.result_view.setHtml(self._render_doe_html(result))
        self.open_report_button.setEnabled(True)
        self.export_button.setEnabled(True)
        self.fs_open_report_btn.setEnabled(True)
        self.fs_export_btn.setEnabled(True)
        label = result.get("method") or Path(run_dir).name
        self.status_label.setText(f"已加载历史报告 · {label}")
        self.task_state_label.setText(f"历史记录：{Path(run_dir).name}")
        self._update_stepper(4)
        log_progress(log, "历史", f"已加载历史报告：{label}（{Path(run_dir).name}）")

    def operation_failed(self, error):
        log_progress(log, "错误", f"任务失败：{error}", level=logging.ERROR)
        self._set_idle("任务失败，可调整参数后重试")
        QMessageBox.critical(self, "操作失败", error)

    def export_finished(self, paths):
        self._set_idle("报告导出完成")
        QMessageBox.information(self, "导出完成", "\n".join(paths.values()))

    def export_failed(self, error):
        log_progress(log, "错误", f"报告导出失败：{error}", level=logging.ERROR)
        self._set_idle("报告导出失败")
        QMessageBox.critical(self, "导出失败", error)
