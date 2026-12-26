# -*- coding: utf-8 -*-
"""右侧数据预览与「分析结果与解读」面板：表头/表尾预览、展开与全屏模式、图表放大、历史回看与报告导出。"""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSize, QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFontMetrics, QImageReader
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTableView,
    QTextBrowser,
    QVBoxLayout,
)

from .. import report as report_module
from ..common import clean_label, format_metric_value, log_progress
from ..export import _chart_label, export_report
from ..interpret import format_interpretation_text
from .animations import animate_banner_visible, fade_in_widget, pulse_status_pill
from .dialogs import (
    ChartViewerDialog,
    ColumnProfileDialog,
    DesignDialog,
    ExportDialog,
    HistoryDialog,
    open_local_path,
)
from .icons import vector_icon
from .result_html import render_analysis_html, render_doe_html
from .theme import is_dark_theme
from .widgets import (
    CallableWorker,
    CopyableTableView,
    DataFramePreviewModel,
    DesignWorker,
    ElidedLabel,
    EmptyStateCard,
    SoftCard,
    build_card_header,
    wrap_soft_card,
)

log = logging.getLogger("workbench.ui")


class _ViewportResizeRelay(QObject):
    """监听表格视口尺寸变化，触发防抖后的列宽均衡重排。"""

    def __init__(self, callback, parent=None):
        super().__init__(parent)
        self._callback = callback

    def eventFilter(self, obj, event):  # noqa: N802
        if event.type() == QEvent.Type.Resize:
            self._callback()
        return super().eventFilter(obj, event)


class ResultPanelMixin:
    """挂接在 ``QtWorkbench`` 上的数据预览区与分析结果/展开/全屏/导出/历史回看逻辑。"""

    def _build_right_panels(self) -> QSplitter:
        """构建右侧垂直分栏：上半区数据预览与体检 + 下半区分析结果与工具栏。"""
        right = QSplitter(Qt.Orientation.Vertical)
        right.setChildrenCollapsible(False)
        self.right_splitter = right

        preview_card = QFrame()
        preview_card.setObjectName("workspacePane")
        self.preview_box = preview_card
        preview_layout = QVBoxLayout(preview_card)
        preview_layout.setContentsMargins(16, 12, 16, 10)
        preview_layout.setSpacing(8)

        preview_head, _, _ = build_card_header("数据预览与全表体检", glyph="table", variant="mint", chip_size=26)
        self.preview_head_btn = QPushButton("前 200 行")
        self.preview_head_btn.setObjectName("miniButton")
        self.preview_head_btn.setCheckable(True)
        self.preview_head_btn.setChecked(True)
        self.preview_head_btn.setEnabled(False)
        self.preview_head_btn.clicked.connect(lambda: self.set_preview_mode("head"))
        self.preview_tail_btn = QPushButton("后 100 行")
        self.preview_tail_btn.setObjectName("miniButton")
        self.preview_tail_btn.setCheckable(True)
        self.preview_tail_btn.setChecked(False)
        self.preview_tail_btn.setEnabled(False)
        self.preview_tail_btn.clicked.connect(lambda: self.set_preview_mode("tail"))
        preview_head.addWidget(self.preview_head_btn, 0)
        preview_head.addWidget(self.preview_tail_btn, 0)
        preview_layout.addLayout(preview_head)

        self.preview_label = QLabel("选择或拖入数据文件后显示数据预览")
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
        banner_row.setContentsMargins(12, 8, 12, 8)
        banner_row.setSpacing(8)
        self.summary_row_label = QLabel("")
        self.summary_row_label.setObjectName("warningText")
        self.summary_row_label.setWordWrap(True)
        banner_row.addWidget(self.summary_row_label, 1)
        self.locate_summary_row_btn = QPushButton("查看末尾行")
        self.locate_summary_row_btn.setObjectName("miniButton")
        self.locate_summary_row_btn.setToolTip("切换到后 100 行预览并高亮疑似汇总行")
        self.locate_summary_row_btn.clicked.connect(self.locate_detected_summary_row)
        banner_row.addWidget(self.locate_summary_row_btn, 0)
        self.exclude_summary_row_btn = QPushButton("一键排除汇总行")
        self.exclude_summary_row_btn.setObjectName("miniButton")
        self.exclude_summary_row_btn.clicked.connect(self.exclude_detected_summary_row)
        banner_row.addWidget(self.exclude_summary_row_btn, 0)
        preview_layout.addWidget(self.summary_row_banner)

        self.table = CopyableTableView()
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(False)
        self.table.setShowGrid(True)
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.horizontalHeader().setToolTip("双击任意列头可查看该列的完整分布与统计体检卡片")
        self.table.horizontalHeader().sectionDoubleClicked.connect(self.open_column_profile)
        self.table.copied.connect(self._on_table_copied)
        self.table.inspect_column_requested.connect(self.open_column_profile)
        self.table_model = DataFramePreviewModel(self)
        self.table.setModel(self.table_model)
        self._table_reflow_timer = QTimer(self)
        self._table_reflow_timer.setSingleShot(True)
        self._table_reflow_timer.setInterval(40)
        self._table_reflow_timer.timeout.connect(self._resize_preview_columns)
        self._table_viewport_relay = _ViewportResizeRelay(self._schedule_preview_column_reflow, self.table)
        self.table.viewport().installEventFilter(self._table_viewport_relay)

        self.preview_empty_card = EmptyStateCard(
            icon_name="upload",
            variant="mint",
            title="拖入数据文件，或点击下方按钮导入",
            description="自动完成全表列体检、偏态离群检测与汇总行防呆校验",
            badges=(".xlsx", ".xlsm", ".csv"),
            action_text="选择数据文件",
            action_callback=self.choose_file,
            field_surface="pale",
            field_pattern="data",
        )
        self.preview_stack = QStackedWidget()
        self.preview_stack.addWidget(self.preview_empty_card)
        self.preview_stack.addWidget(self.table)
        self.preview_stack.setCurrentIndex(0)
        preview_layout.addWidget(self.preview_stack, 1)
        right.addWidget(self.preview_box)

        result_card = QFrame()
        result_card.setObjectName("workspacePane")
        self.result_box = result_card
        result_layout = QVBoxLayout(result_card)
        result_layout.setContentsMargins(16, 12, 16, 14)
        result_layout.setSpacing(8)

        result_head, _, _ = build_card_header("分析结果与 AI 解读", glyph="sparkles", variant="indigo", chip_size=26)
        result_head.setSpacing(6)

        self.copy_summary_btn = QPushButton("复制")
        self.copy_summary_btn.setObjectName("miniButton")
        self.copy_summary_btn.setIcon(vector_icon("copy", "#202220", active_color="#267dff", size=13))
        self.copy_summary_btn.setIconSize(QSize(13, 13))
        self.copy_summary_btn.setToolTip("一键复制核心指标、结论与 AI 解读摘要到剪贴板")
        self.copy_summary_btn.setEnabled(False)
        self.copy_summary_btn.clicked.connect(self.copy_result_summary)
        result_head.addWidget(self.copy_summary_btn)

        self.fs_open_report_btn = QPushButton("打开目录")
        self.fs_open_report_btn.setObjectName("miniButton")
        self.fs_open_report_btn.setIcon(vector_icon("folder", "#202220", active_color="#267dff", size=13))
        self.fs_open_report_btn.setIconSize(QSize(13, 13))
        self.fs_open_report_btn.setVisible(False)
        self.fs_open_report_btn.setEnabled(False)
        self.fs_open_report_btn.clicked.connect(self.open_report_dir)
        result_head.addWidget(self.fs_open_report_btn)

        self.fs_export_btn = QPushButton("导出报告")
        self.fs_export_btn.setObjectName("miniButton")
        self.fs_export_btn.setIcon(vector_icon("export", "#202220", active_color="#267dff", size=13))
        self.fs_export_btn.setIconSize(QSize(13, 13))
        self.fs_export_btn.setVisible(False)
        self.fs_export_btn.setEnabled(False)
        self.fs_export_btn.clicked.connect(self.export_all)
        result_head.addWidget(self.fs_export_btn)

        self.result_expand_btn = QPushButton("展开")
        self.result_expand_btn.setObjectName("miniButton")
        self.result_expand_btn.setIcon(vector_icon("expand", "#202220", active_color="#267dff", size=13))
        self.result_expand_btn.setIconSize(QSize(13, 13))
        self.result_expand_btn.setToolTip("在当前窗口内最大化结果区，不切换系统全屏（按 Esc 恢复）")
        self.result_expand_btn.clicked.connect(lambda: self.toggle_result_expanded())
        result_head.addWidget(self.result_expand_btn)

        self.result_fullscreen_btn = QPushButton("全屏查看")
        self.result_fullscreen_btn.setObjectName("miniButton")
        self.result_fullscreen_btn.setIcon(vector_icon("maximize", "#202220", active_color="#267dff", size=13))
        self.result_fullscreen_btn.setIconSize(QSize(13, 13))
        self.result_fullscreen_btn.setToolTip("系统全屏查看「分析结果与解读」与高清图表（快捷键 F11，按 Esc 退出）")
        self.result_fullscreen_btn.clicked.connect(lambda: self.toggle_result_fullscreen())
        result_head.addWidget(self.result_fullscreen_btn)
        result_layout.addLayout(result_head)

        self.result_meta_label = ElidedLabel("尚未生成分析结果", elide_mode=Qt.TextElideMode.ElideRight)
        self.result_meta_label.setObjectName("muted")
        result_layout.addWidget(self.result_meta_label)

        self.result_stale_banner = QFrame()
        self.result_stale_banner.setObjectName("staleBanner")
        self.result_stale_banner.setVisible(False)
        stale_row = QHBoxLayout(self.result_stale_banner)
        stale_row.setContentsMargins(12, 8, 12, 8)
        stale_row.setSpacing(8)
        self.result_stale_label = QLabel("配置已变更，当前保留展示上一轮结果；重新运行即可更新。")
        self.result_stale_label.setObjectName("staleText")
        self.result_stale_label.setWordWrap(True)
        stale_row.addWidget(self.result_stale_label, 1)
        self.rerun_stale_btn = QPushButton("立即重跑")
        self.rerun_stale_btn.setObjectName("miniAccentButton")
        self.rerun_stale_btn.setIcon(vector_icon("play", "#ffffff", size=12))
        self.rerun_stale_btn.setIconSize(QSize(12, 12))
        self.rerun_stale_btn.setToolTip("按最新配置立即重新运行分析 (Ctrl+Enter)")
        self.rerun_stale_btn.clicked.connect(self.rerun_current_mode)
        stale_row.addWidget(self.rerun_stale_btn, 0)
        self.dismiss_stale_btn = QPushButton("知道了")
        self.dismiss_stale_btn.setObjectName("miniButton")
        self.dismiss_stale_btn.clicked.connect(lambda: animate_banner_visible(self.result_stale_banner, False))
        stale_row.addWidget(self.dismiss_stale_btn, 0)
        result_layout.addWidget(self.result_stale_banner)

        self.result_view = QTextBrowser()
        self.result_view.setOpenLinks(False)
        self.result_view.anchorClicked.connect(self._on_result_anchor_clicked)
        self.result_view.setPlaceholderText(
            "运行分析后，统计结果、结论和 AI 解读会显示在这里。"
        )
        self.result_empty_card = EmptyStateCard(
            icon_name="sparkles",
            variant="indigo",
            title="准备就绪，等待生成分析报告",
            description="在左侧配置目标变量与因子（或输入意图）后运行，即可查看指标、图表与 AI 解读",
            badges=("点击图表可放大复制", "支持 Word / Excel / PDF 导出"),
            subtle=True,
            field_surface="night",
            field_pattern="analysis",
        )
        self.result_stack = QStackedWidget()
        self.result_stack.addWidget(self.result_empty_card)
        self.result_stack.addWidget(self.result_view)
        self.result_stack.setCurrentIndex(0)
        self.result_view.textChanged.connect(self._sync_result_stack)
        result_layout.addWidget(self.result_stack, 1)
        right.addWidget(self.result_box)
        return right

    def _sync_result_stack(self) -> None:
        if hasattr(self, "result_stack"):
            has_content = not self.result_view.document().isEmpty()
            self.result_stack.setCurrentIndex(1 if has_content else 0)

    def set_preview_mode(self, mode: str) -> None:
        """在「前 200 行」与「后 100 行」数据预览切片之间切换。"""
        target = "tail" if mode == "tail" else "head"
        changed = target != self.preview_mode
        self.preview_mode = target
        self.preview_head_btn.setChecked(target == "head")
        self.preview_tail_btn.setChecked(target == "tail")
        self._refresh_preview_table()
        if changed and self.isVisible():
            fade_in_widget(self.table, duration=200)

    def _refresh_preview_table(self) -> None:
        if self.scope_df is None or self.df is None:
            self.table_model.clear()
            self.preview_head_btn.setEnabled(False)
            self.preview_tail_btn.setEnabled(False)
            if hasattr(self, "preview_stack"):
                self.preview_stack.setCurrentIndex(0)
            return
        total_scope = len(self.scope_df)
        self.preview_head_btn.setEnabled(total_scope > 0)
        self.preview_tail_btn.setEnabled(total_scope > 0)
        highlight_rows: set[int] = set()
        if self._summary_row_alert:
            for row_num in self._summary_row_alert.get("rows") or ():
                if int(row_num) >= 1:
                    highlight_rows.add(int(row_num) - 1)

        if self.preview_mode == "tail" and total_scope > 100:
            offset = total_scope - 100
            frame = self.scope_df.iloc[offset:]
            slice_desc = f"预览后 {len(frame):,} 行（第 {offset + 1:,}–{total_scope:,} 行）"
        elif self.preview_mode == "tail":
            offset = 0
            frame = self.scope_df
            slice_desc = f"预览后 {len(frame):,} 行（共 {total_scope:,} 行）"
        else:
            offset = 0
            frame = self.scope_df.head(200)
            slice_desc = f"预览前 {len(frame):,} 行"

        self.table_model.set_dataframe(
            frame,
            row_offset=offset,
            column_profiles=self.column_profiles if len(self.column_profiles) == len(frame.columns) else None,
            highlight_rows=highlight_rows,
        )
        if hasattr(self, "preview_stack"):
            self.preview_stack.setCurrentIndex(1 if total_scope > 0 else 0)
        self._resize_preview_columns()
        self.preview_label.setText(
            f"{slice_desc} · 当前范围 {total_scope:,} / {len(self.df):,} 行 · {len(frame.columns)} 列"
        )

    def _schedule_preview_column_reflow(self) -> None:
        if hasattr(self, "_table_reflow_timer") and self.table_model.columnCount() > 0:
            self._table_reflow_timer.start()

    def _resize_preview_columns(self) -> None:
        """基于表头与前 32 行抽样的 QFontMetrics 快速计算列宽（免全量 delegate sizeHint 扫描，50k 表 <3ms）。"""
        col_count = self.table_model.columnCount()
        row_count = self.table_model.rowCount()
        if col_count <= 0 or row_count <= 0:
            return
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        hdr_fm = QFontMetrics(header.font())
        cell_fm = QFontMetrics(self.table.font())
        sample_rows = min(32, row_count)
        measure_cols = min(col_count, 60)

        widths: list[int] = []
        for c in range(measure_cols):
            hdr_text = str(self.table_model.headerData(c, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole) or "")
            w = hdr_fm.horizontalAdvance(hdr_text) + 28
            for r in range(sample_rows):
                cell_text = self.table_model.data(self.table_model.index(r, c), Qt.ItemDataRole.DisplayRole)
                if cell_text:
                    cw = cell_fm.horizontalAdvance(str(cell_text)) + 26
                    if cw > w:
                        w = cw
                        if w >= 220:
                            break
            widths.append(max(72, min(220, w)))
        if col_count > measure_cols:
            widths.extend([120] * (col_count - measure_cols))

        avail_w = max(240, self.table.viewport().width() - 2)
        total_w = sum(widths)
        fits_viewport = total_w < avail_w
        if fits_viewport:
            extra_total = avail_w - total_w
            per_col = extra_total // col_count
            rem = extra_total % col_count
            widths = [w + per_col + (rem if i == col_count - 1 else 0) for i, w in enumerate(widths)]
        for col_i, w in enumerate(widths):
            header.resizeSection(col_i, w)
        header.setStretchLastSection(fits_viewport)

    def _on_table_copied(self, rows: int, cols: int) -> None:
        self.status_label.setText(f"已复制 {rows} 行 × {cols} 列到剪贴板（可直接粘贴进 Excel）")
        if self.isVisible():
            pulse_status_pill(self.status_label)

    def open_column_profile(self, col_index: int, *, exec_dialog: bool = True) -> ColumnProfileDialog | None:
        """双击预览表列头或右键菜单打开单列完整体检卡片弹窗。"""
        frame = self.scope_df if (self.scope_df is not None and not self.scope_df.empty) else self.df
        if frame is None or not (0 <= col_index < len(frame.columns)):
            return None
        profile = (
            self.column_profiles[col_index]
            if 0 <= col_index < len(self.column_profiles)
            else None
        )
        dialog = ColumnProfileDialog(
            frame,
            col_index,
            profile=profile,
            on_assign_role=self._assign_column_role,
            parent=self,
        )
        if exec_dialog:
            dialog.exec()
        return dialog

    def _assign_column_role(self, role: str, col_index: int) -> None:
        """从单列体检弹窗一键将某列设为目标 Y / 候选因子 X / 分组列。"""
        if self.scope_df is None or not (0 <= col_index < len(self.scope_df.columns)):
            return
        col_name = clean_label(self.scope_df.columns[col_index]) or str(self.scope_df.columns[col_index])
        self.mode_tabs.setCurrentIndex(0)
        if role == "target":
            pos = self.explore_target_combo.findData(col_index)
            if pos >= 0:
                self.explore_target_combo.setCurrentIndex(pos)
                self.status_label.setText(f"已将「{col_name}」设为目标变量 Y")
        elif role == "factor":
            for i in range(self.explore_factors_list.count()):
                item = self.explore_factors_list.item(i)
                if item.data(Qt.ItemDataRole.UserRole) == col_index:
                    item.setSelected(True)
                    break
            self.status_label.setText(f"已将「{col_name}」加入候选因子 X")
        elif role == "group":
            pos = self.explore_group_combo.findData(col_index)
            if pos >= 0:
                self.explore_group_combo.setCurrentIndex(pos)
                self.status_label.setText(f"已将「{col_name}」设为分组列")

    def locate_detected_summary_row(self) -> None:
        """切换到表尾预览并自动滚动选中疑似合计/汇总行。"""
        if self.scope_df is None or not self._summary_row_alert:
            return
        self.set_preview_mode("tail")
        rows = self._summary_row_alert.get("rows") or []
        if rows:
            row_idx = int(rows[0]) - 1
            local_row = row_idx - self.table_model._row_offset
            if 0 <= local_row < self.table_model.rowCount():
                model_index = self.table_model.index(local_row, 0)
                self.table.scrollTo(model_index)
                self.table.selectRow(local_row)

    def _set_result_chrome_hidden(self, hidden: bool) -> None:
        chrome = [
            self.header_frame,
            self.source_box,
            self.sidebar_frame,
            self.plan_box,
            self.preview_box,
        ]
        if hasattr(self, "annotation_footer"):
            chrome.append(self.annotation_footer)
        for widget in chrome:
            widget.setVisible(not hidden)
        self.page_layout.setContentsMargins(10, 10, 10, 10) if hidden else self.page_layout.setContentsMargins(14, 12, 14, 12)
        self.fs_open_report_btn.setVisible(hidden)
        self.fs_export_btn.setVisible(hidden)
        if hidden:
            self.fs_open_report_btn.setEnabled(self.open_report_button.isEnabled())
            self.fs_export_btn.setEnabled(self.export_button.isEnabled())

    def toggle_result_expanded(self, enabled: bool | None = None) -> bool:
        """在当前窗口内展开/恢复结果面板（不切换操作系统全屏）。"""
        if self.is_result_fullscreen:
            self.toggle_result_fullscreen(False)
            return False
        target_state = (not self.is_result_expanded) if enabled is None else bool(enabled)
        if target_state == self.is_result_expanded:
            return self.is_result_expanded

        if target_state:
            self._pre_fs_main_sizes = list(self.main_splitter.sizes())
            self._pre_fs_right_sizes = list(self.right_splitter.sizes())
            self._set_result_chrome_hidden(True)
            self.result_expand_btn.setText("恢复布局 (Esc)")
            self.result_expand_btn.setIcon(vector_icon("compress", "#ffffff", size=13))
            self.result_expand_btn.setObjectName("miniAccentButton")
            self.result_expand_btn.style().unpolish(self.result_expand_btn)
            self.result_expand_btn.style().polish(self.result_expand_btn)
            self.is_result_expanded = True
            self._fs_exit_shortcut.setEnabled(True)
            log_progress(log, "界面", "已展开「分析结果与解读」窗口内视图（按 Esc 恢复）")
        else:
            fg = "#d2d4ce" if is_dark_theme() else "#202220"
            act = "#267dff"
            self._set_result_chrome_hidden(False)
            self.result_expand_btn.setText("展开")
            self.result_expand_btn.setIcon(vector_icon("expand", fg, active_color=act, size=13))
            self.result_expand_btn.setObjectName("miniButton")
            self.result_expand_btn.style().unpolish(self.result_expand_btn)
            self.result_expand_btn.style().polish(self.result_expand_btn)
            self.is_result_expanded = False
            self._fs_exit_shortcut.setEnabled(False)
            if self._pre_fs_main_sizes:
                self.main_splitter.setSizes(self._pre_fs_main_sizes)
            if self._pre_fs_right_sizes:
                self.right_splitter.setSizes(self._pre_fs_right_sizes)
            log_progress(log, "界面", "已恢复标准工作台布局")

        QTimer.singleShot(0, self._rerender_current_result)
        if self.isVisible():
            fade_in_widget(self.result_box, duration=220)
        return self.is_result_expanded

    def toggle_result_fullscreen(self, enabled: bool | None = None) -> bool:
        """切换「分析结果与解读」面板系统全屏化视图，方便清晰浏览大图表与明细表。"""
        target_state = (not self.is_result_fullscreen) if enabled is None else bool(enabled)
        if target_state == self.is_result_fullscreen:
            return self.is_result_fullscreen

        if target_state:
            if not self.is_result_expanded:
                self._pre_fs_main_sizes = list(self.main_splitter.sizes())
                self._pre_fs_right_sizes = list(self.right_splitter.sizes())
            else:
                self.is_result_expanded = False
                self.result_expand_btn.setText("展开")
                self.result_expand_btn.setIcon(vector_icon("expand", "#202220", active_color="#267dff", size=13))
                self.result_expand_btn.setObjectName("miniButton")
                self.result_expand_btn.style().unpolish(self.result_expand_btn)
                self.result_expand_btn.style().polish(self.result_expand_btn)
            self._pre_fs_was_maximized = self.isMaximized()
            self._pre_fs_geometry = self.normalGeometry() if self.isMaximized() else self.geometry()
            self._set_result_chrome_hidden(True)
            self.result_expand_btn.setVisible(False)
            self.result_fullscreen_btn.setText("退出全屏 (Esc)")
            self.result_fullscreen_btn.setIcon(vector_icon("close", "#fafaf8", size=13))
            self.result_fullscreen_btn.setObjectName("miniAccentButton")
            self.result_fullscreen_btn.style().unpolish(self.result_fullscreen_btn)
            self.result_fullscreen_btn.style().polish(self.result_fullscreen_btn)
            self.is_result_fullscreen = True
            self._fs_exit_shortcut.setEnabled(True)
            self.showFullScreen()
            log_progress(log, "界面", "已进入「分析结果与解读」全屏模式（按 Esc 或 F11 退出）")
        else:
            fg = "#d2d4ce" if is_dark_theme() else "#202220"
            act = "#267dff"
            self._set_result_chrome_hidden(False)
            self.result_expand_btn.setVisible(True)
            self.result_fullscreen_btn.setText("全屏查看")
            self.result_fullscreen_btn.setIcon(vector_icon("maximize", fg, active_color=act, size=13))
            self.result_fullscreen_btn.setObjectName("miniButton")
            self.result_fullscreen_btn.style().unpolish(self.result_fullscreen_btn)
            self.result_fullscreen_btn.style().polish(self.result_fullscreen_btn)
            self.is_result_fullscreen = False
            self._fs_exit_shortcut.setEnabled(False)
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
        elif self.is_result_expanded:
            self.toggle_result_expanded(False)

    def _on_result_anchor_clicked(self, url: QUrl) -> None:
        """拦截结果区链接：处理图表放大弹窗（chart://）、页内章节跳转（#sec-...）与外部链接。"""
        if url.scheme() == "chart":
            raw_idx = url.path().strip("/") or url.host()
            try:
                idx = int(raw_idx)
            except ValueError:
                return
            charts = (self.last_result or {}).get("charts") or []
            if 0 <= idx < len(charts):
                chart_path = Path(charts[idx])
                if chart_path.is_file():
                    self.open_chart_viewer(chart_path)
            return
        if url.hasFragment() and not url.scheme():
            self.result_view.scrollToAnchor(url.fragment())
            return
        if url.isValid():
            QDesktopServices.openUrl(url)

    def open_chart_viewer(self, chart_path: str | Path) -> ChartViewerDialog:
        path = Path(chart_path)
        all_charts = [
            Path(p) for p in ((self.last_result or {}).get("charts") or []) if Path(p).is_file()
        ]
        cur_idx = 0
        if all_charts:
            resolved = path.resolve()
            for i, p in enumerate(all_charts):
                if p.resolve() == resolved:
                    cur_idx = i
                    break
        else:
            all_charts = [path]
        title = _chart_label(path)
        dialog = ChartViewerDialog(
            path,
            title=f"图表查看 — {title}",
            chart_paths=all_charts,
            current_index=cur_idx,
            parent=self,
        )
        dialog.exec()
        return dialog

    def copy_result_summary(self) -> bool:
        """将当前分析方法、核心指标、结论与 AI 解读整理为清晰摘要并复制到剪贴板。"""
        if not self.last_result:
            return False
        res = self.last_result
        lines: list[str] = []
        if self.last_result_kind == "doe":
            lines.append("【DOE 试验设计】")
            for k, v in (res.get("summary") or {}).items():
                lines.append(f"- {k}：{v}")
            if res.get("factor_names"):
                lines.append(f"- 因子：{'、'.join(res['factor_names'])}")
        else:
            method = res.get("method") or "分析结果"
            n_val = res.get("input", {}).get("n", "—")
            lines.append(f"【{method}】（n={n_val}）")
            metrics = res.get("metrics") or {}
            if metrics:
                lines.append("核心指标：")
                for k, v in list(metrics.items())[:8]:
                    lines.append(f"- {k}：{format_metric_value(v)}")
            conclusion = str(res.get("conclusion") or "").strip()
            if conclusion:
                lines.append(f"\n结论：\n{conclusion}")
            interp = format_interpretation_text(res.get("interpretation") or "").strip()
            if interp:
                lines.append(f"\nAI 解读与建议：\n{interp}")
        clipboard = QApplication.clipboard()
        if clipboard is None:
            return False
        clipboard.setText("\n".join(lines))
        self.status_label.setText("已复制分析结论到剪贴板")
        if self.isVisible():
            pulse_status_pill(self.status_label)
        if hasattr(self, "copy_summary_btn"):
            self.copy_summary_btn.setText("已复制")
            self.copy_summary_btn.setIcon(vector_icon("check", "#fafaf8", size=13))
            self.copy_summary_btn.setStyleSheet(
                "background-color: #2152e7; color: #fafaf8; border: 1px solid #2152e7; "
                "border-radius: 999px; font-weight: 600; padding: 3px 10px; min-height: 19px; font-size: 8.4pt;"
            )
            QTimer.singleShot(1400, self._reset_copy_summary_button)
        return True

    def _reset_copy_summary_button(self) -> None:
        if hasattr(self, "copy_summary_btn"):
            fg = "#d2d4ce" if is_dark_theme() else "#202220"
            act = "#267dff"
            self.copy_summary_btn.setText("复制")
            self.copy_summary_btn.setIcon(vector_icon("copy", fg, active_color=act, size=13))
            self.copy_summary_btn.setStyleSheet("")

    def _rerender_current_result(self) -> None:
        """在窗口缩放或全屏/展开切换后，按当前视口宽度重排结果页中的图表尺寸。"""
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
        self.result_stale_banner.setVisible(False)
        self.result_meta_label.setText("尚未生成分析结果")
        self.open_report_button.setEnabled(False)
        self.export_button.setEnabled(False)
        self.fs_open_report_btn.setEnabled(False)
        self.fs_export_btn.setEnabled(False)
        if hasattr(self, "copy_summary_btn"):
            self.copy_summary_btn.setEnabled(False)

    def _invalidate_analysis_result(self):
        """参数变更时保留上一轮报告内容并平滑展开温和的过期提示，避免误操作丢失结果。"""
        if self.last_result is None:
            return
        if not self.result_stale_banner.isVisible():
            if self.isVisible():
                animate_banner_visible(self.result_stale_banner, True)
            else:
                self.result_stale_banner.setVisible(True)
        self.task_state_label.setText("参数已更改 · 当前保留上一轮结果，可重新运行更新")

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
            is_fullscreen=self.is_result_fullscreen or self.is_result_expanded,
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
        self.result_stale_banner.setVisible(False)
        self.run_button.setEnabled(True)
        self._set_idle(f"分析完成 · n={result.get('input', {}).get('n', '—')}")
        self._update_result_meta_label(result)
        self.result_view.setHtml(self._render_result_html(result))
        if self.isVisible():
            fade_in_widget(self.result_view, duration=300)
            pulse_status_pill(self.status_label)
        self.open_report_button.setEnabled(True)
        self.export_button.setEnabled(True)
        self.fs_open_report_btn.setEnabled(True)
        self.fs_export_btn.setEnabled(True)
        if hasattr(self, "copy_summary_btn"):
            self.copy_summary_btn.setEnabled(True)
        self._update_stepper(4)

    def analysis_failed(self, error):
        log_progress(log, "错误", f"分析失败：{error}", level=logging.ERROR)
        self.run_button.setEnabled(True)
        self._set_idle("分析失败，可修改方案后重试")
        self.status_label.setText("分析失败")
        if self.isVisible():
            pulse_status_pill(self.status_label, peak_bg="#fdebec", peak_fg="#ec353e")
        QMessageBox.critical(self, "分析失败", error)

    def open_report_dir(self):
        if self.last_result and self.last_result.get("run_dir"):
            open_local_path(self.last_result["run_dir"])

    def export_all(self):
        if not self.last_result:
            return
        dialog = ExportDialog(self, default_formats=self._preferred_export_formats)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        formats = dialog.selected_formats()
        if not formats:
            QMessageBox.warning(self, "未选择格式", "至少选择一种导出格式。")
            return
        self._preferred_export_formats = list(formats)
        task_id = self._next_task_id()
        self._set_busy("正在生成报告文件…")
        worker = CallableWorker(export_report, self.last_result, formats=formats)
        worker.signals.finished.connect(lambda res, tid=task_id: self._guarded(tid, self.export_finished, res))
        worker.signals.failed.connect(lambda err, tid=task_id: self._guarded(tid, self.export_failed, err))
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
        task_id = self._next_task_id()
        self._set_busy("正在生成 DOE 设计…")
        worker = DesignWorker(kwargs)
        worker.signals.finished.connect(lambda res, tid=task_id: self._guarded(tid, self.design_finished, res))
        worker.signals.failed.connect(lambda err, tid=task_id: self._guarded(tid, self.operation_failed, err))
        self.active_worker = worker
        self.thread_pool.start(worker)

    def design_finished(self, result):
        self.last_result = result
        self.last_result_kind = "doe"
        self.result_stale_banner.setVisible(False)
        self._set_idle("DOE 设计已生成")
        self.result_meta_label.setText("DOE 试验设计")
        self.result_view.setHtml(self._render_doe_html(result))
        if self.isVisible():
            fade_in_widget(self.result_view, duration=300)
            pulse_status_pill(self.status_label)
        self.open_report_button.setEnabled(True)
        self.export_button.setEnabled(True)
        self.fs_open_report_btn.setEnabled(True)
        self.fs_export_btn.setEnabled(True)
        if hasattr(self, "copy_summary_btn"):
            self.copy_summary_btn.setEnabled(True)
        self._update_stepper(4)
        log_progress(log, "完成", f"DOE 设计已生成 → {result.get('run_dir', '')}")

    def open_history_dialog(self, reports_root=None):
        target_root = reports_root if reports_root is not None else self.output_root
        runs = report_module.list_recent_runs(root=target_root, limit=50)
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
        self.result_stale_banner.setVisible(False)
        if isinstance(result.get("metrics"), dict):
            self.last_result_kind = "history"
            self._update_result_meta_label(result)
            self.result_view.setHtml(self._render_result_html(result))
        else:
            self.last_result_kind = "doe"
            self.result_meta_label.setText("历史 DOE 设计")
            self.result_view.setHtml(self._render_doe_html(result))
        if self.isVisible():
            fade_in_widget(self.result_view, duration=280)
            pulse_status_pill(self.status_label)
        self.open_report_button.setEnabled(True)
        self.export_button.setEnabled(True)
        self.fs_open_report_btn.setEnabled(True)
        self.fs_export_btn.setEnabled(True)
        if hasattr(self, "copy_summary_btn"):
            self.copy_summary_btn.setEnabled(True)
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
        if self.isVisible():
            pulse_status_pill(self.status_label)
        box = QMessageBox(self)
        box.setWindowTitle("导出完成")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(f"已成功导出 {len(paths)} 份报告文件：")
        box.setInformativeText("\n".join(str(p) for p in paths.values()))
        open_btn = box.addButton("打开报告目录", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is open_btn:
            first_path = next(iter(paths.values()), None)
            if first_path and Path(first_path).parent.is_dir():
                open_local_path(Path(first_path).parent)
            else:
                self.open_report_dir()

    def export_failed(self, error):
        log_progress(log, "错误", f"报告导出失败：{error}", level=logging.ERROR)
        self._set_idle("报告导出失败")
        QMessageBox.critical(self, "导出失败", error)
