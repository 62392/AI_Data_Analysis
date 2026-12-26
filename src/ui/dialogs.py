# -*- coding: utf-8 -*-
"""工作台功能弹窗（Quantized Line Field 量化线场风格）：数据筛选、DOE 设计、报告导出、历史回看、图表放大与偏好设置。"""
from __future__ import annotations

import json
import os
import shutil
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, QStringListModel, QTimer, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from config.settings import get_engine_mode, get_llm_config
from .. import analysis_core as core
from ..common import clean_label, fmt_num
from ..export import _chart_label
from .animations import SoftDialogEntrance, SoftInputFocusAnimator, is_reduced_motion
from .icons import SoftUIStyle, quantized_app_icon, vector_icon
from .theme import build_stylesheet, get_theme_mode, is_dark_theme, set_theme_mode, theme_tokens
from .widgets import (
    EmptyStateCard,
    HistoryItemDelegate,
    NoWheelComboBox,
    NoWheelSpinBox,
    SoftCard,
    build_card_header,
    wrap_soft_card,
)


def open_local_path(path: str | Path) -> bool:
    """使用 Qt 原生方式打开本地目录或文件，避免仅限 Windows 的 os.startfile 耦合。"""
    target = Path(path)
    if not target.exists():
        return False
    return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.resolve()))))


def _setup_soft_dialog_card(
    dialog: QDialog,
    title: str,
    *,
    glyph: str,
    variant: str = "indigo",
    subtitle: str | None = None,
) -> QVBoxLayout:
    """在雾灰弹窗画布中创建 22px 圆角云白 SoftCard 主容器并返回内部布局。"""
    app = QApplication.instance()
    if app is not None and not isinstance(app.style(), SoftUIStyle):
        app.setStyle(SoftUIStyle("Fusion"))
    app_icon = quantized_app_icon()
    if app is not None and app.windowIcon().isNull():
        app.setWindowIcon(app_icon)
    dialog.setWindowIcon(app_icon)
    outer = QVBoxLayout(dialog)
    outer.setContentsMargins(10, 10, 10, 10)
    outer.setSpacing(0)
    card = SoftCard(hover_glow=False)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(24, 20, 24, 20)
    layout.setSpacing(14)
    head, _, title_lbl = build_card_header(title, glyph=glyph, variant=variant, subtitle=subtitle, chip_size=36)
    layout.addLayout(head)
    dialog._card_title_label = title_lbl
    outer.addWidget(wrap_soft_card(card, pad_left=4, pad_top=4, pad_right=4, pad_bottom=6))
    dialog._entrance_anim = SoftDialogEntrance(dialog)
    return layout


class ScopeDialog(QDialog):
    OPS = ("等于", "不等于", "包含", ">", ">=", "<", "<=", "为空", "非空")

    def __init__(self, df: pd.DataFrame, filters: list[dict], parent=None):
        super().__init__(parent)
        self.setStyleSheet(build_stylesheet())
        self.df = df
        self.filters = []
        self.rows = []
        self._unique_cache: dict[int, list[str]] = {}
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(120)
        self._preview_timer.timeout.connect(self.update_preview)
        self.setWindowTitle("筛选本次分析的数据范围")
        self.resize(820, 500)
        layout = _setup_soft_dialog_card(
            self,
            "筛选分析数据范围",
            glyph="⏷",
            variant="indigo",
            subtitle="多个条件按 AND 合并；应用后预览、分析与报告将同步使用该范围（分类列支持输入联想）",
        )

        self.rules_scroll = QScrollArea()
        self.rules_scroll.setWidgetResizable(True)
        self.rules_scroll.setFrameShape(QFrame.Shape.NoFrame)
        rules_host = QWidget()
        rules_host.setObjectName("scrollCanvas")
        self.rules_layout = QVBoxLayout(rules_host)
        self.rules_layout.setContentsMargins(2, 2, 6, 2)
        self.rules_layout.setSpacing(8)
        self.empty_rules_card = EmptyStateCard(
            icon_name="filter",
            variant="indigo",
            title="当前未设置筛选条件",
            description="将对全部数据行执行分析；点击左下角「添加条件」按列过滤数据。",
            subtle=True,
        )
        self.rules_layout.addWidget(self.empty_rules_card, 1)
        self.rules_layout.addStretch(1)
        self.rules_scroll.setWidget(rules_host)
        layout.addWidget(self.rules_scroll, 1)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        add_button = QPushButton("＋ 添加条件")
        add_button.setObjectName("secondaryButton")
        add_button.clicked.connect(self.add_row)
        actions.addWidget(add_button)
        self.preview_label = QLabel()
        self.preview_label.setObjectName("muted")
        actions.addWidget(self.preview_label, 1)
        layout.addLayout(actions)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self.apply_button = buttons.addButton("应用范围", QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply_button.setObjectName("primaryButton")
        self.clear_button = buttons.addButton("清除条件", QDialogButtonBox.ButtonRole.ResetRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.clear_button.clicked.connect(self.clear_rows)
        layout.addWidget(buttons)

        for rule in filters:
            self.add_row(rule)
        self._sync_empty_rules_state()
        self.update_preview()

    def _sync_empty_rules_state(self) -> None:
        if hasattr(self, "empty_rules_card"):
            self.empty_rules_card.setVisible(len(self.rows) == 0)

    def _column_unique_values(self, col_index: int) -> list[str]:
        if col_index not in self._unique_cache:
            if 0 <= col_index < len(self.df.columns):
                series = self.df.iloc[:, col_index].dropna()
                uniques = series.astype(str).unique().tolist()
                self._unique_cache[col_index] = uniques[:50] if len(uniques) <= 50 else []
            else:
                self._unique_cache[col_index] = []
        return self._unique_cache[col_index]

    def _update_value_completer(self, entry: dict) -> None:
        col_index = entry["column"].currentData()
        field: QLineEdit = entry["value"]
        candidates = self._column_unique_values(int(col_index)) if col_index is not None else []
        if candidates:
            completer = QCompleter(QStringListModel(candidates, field), field)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            field.setCompleter(completer)
            sample = "、".join(candidates[:3])
            field.setPlaceholderText(f"输入筛选值（如 {sample}）")
        else:
            field.setCompleter(None)
            field.setPlaceholderText("输入筛选值")

    def add_row(self, rule=None):
        wrap = QWidget()
        row = QHBoxLayout(wrap)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        column = NoWheelComboBox()
        for index, name in enumerate(self.df.columns):
            disp = clean_label(name) or str(name)
            column.addItem(f"{index + 1} · {disp}", index)
        operator = NoWheelComboBox()
        operator.addItems(self.OPS)
        value = QLineEdit()
        value.setPlaceholderText("输入筛选值")
        remove = QPushButton("移除")
        remove.setObjectName("miniButton")
        row.addWidget(column, 3)
        row.addWidget(operator, 1)
        row.addWidget(value, 2)
        row.addWidget(remove)
        entry = {"widget": wrap, "column": column, "operator": operator, "value": value}
        self.rows.append(entry)
        insert_pos = max(0, self.rules_layout.count() - 1)
        self.rules_layout.insertWidget(insert_pos, wrap)
        if rule:
            target_idx = int(rule.get("column", 0))
            pos = column.findData(target_idx)
            if pos < 0:
                pos = max(0, min(target_idx, column.count() - 1))
            column.setCurrentIndex(pos)
            operator.setCurrentText(rule.get("operator", "等于"))
            value.setText(str(rule.get("value", "")))
        self._update_value_completer(entry)
        operator.currentTextChanged.connect(lambda op, field=value: field.setDisabled(op in ("为空", "非空")))
        remove.clicked.connect(lambda _checked=False, current=entry: self.remove_row(current))
        value.textChanged.connect(self._schedule_preview)
        operator.currentTextChanged.connect(self._schedule_preview)
        column.currentIndexChanged.connect(lambda _idx, current=entry: self._on_column_changed(current))
        value.setDisabled(operator.currentText() in ("为空", "非空"))
        self._sync_empty_rules_state()

    def _on_column_changed(self, entry: dict) -> None:
        self._update_value_completer(entry)
        self._schedule_preview()

    def remove_row(self, row):
        self.rows.remove(row)
        row["widget"].deleteLater()
        self._sync_empty_rules_state()
        self.update_preview()

    def clear_rows(self):
        for row in list(self.rows):
            self.remove_row(row)
        self.update_preview()

    def read_filters(self):
        filters = []
        for row in self.rows:
            index = row["column"].currentData()
            filters.append(
                {
                    "column": index,
                    "column_name": str(self.df.columns[index]),
                    "operator": row["operator"].currentText(),
                    "value": row["value"].text().strip(),
                }
            )
        return filters

    def _schedule_preview(self, *_args):
        self._preview_timer.start()

    def update_preview(self, *_args):
        try:
            df = core.apply_row_filters(self.df, self.read_filters())
            self.preview_label.setText(f"匹配 {len(df):,} / {len(self.df):,} 行")
            self.preview_label.setStyleSheet("")
        except core.AnalysisError as exc:
            self.preview_label.setText(str(exc))
            self.preview_label.setStyleSheet("color: #ec353e; font-weight: 600;")

    def accept(self):
        try:
            scoped = core.apply_row_filters(self.df, self.read_filters())
            if scoped.empty:
                raise core.AnalysisError("筛选结果为空，请调整条件。")
            self.filters = self.read_filters()
        except core.AnalysisError as exc:
            QMessageBox.warning(self, "筛选条件有误", str(exc))
            return
        super().accept()


class DesignDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(build_stylesheet())
        self.setWindowTitle("生成 DOE 试验设计")
        self.setMinimumWidth(480)
        layout = _setup_soft_dialog_card(
            self,
            "生成 DOE 试验设计",
            glyph="❖",
            variant="indigo",
            subtitle="设计生成后会输出可直接填写响应值的 Excel 运行表与说明文档",
        )
        form = QFormLayout()
        form.setVerticalSpacing(12)
        self.factors = NoWheelSpinBox()
        self.factors.setRange(2, 15)
        self.factors.setValue(3)
        form.addRow("因子数", self.factors)
        runs_wrap = QWidget()
        runs_layout = QHBoxLayout(runs_wrap)
        runs_layout.setContentsMargins(0, 0, 0, 0)
        runs_layout.setSpacing(8)
        self.use_runs = QCheckBox("指定运行次数")
        self.runs = NoWheelSpinBox()
        self.runs.setRange(2, 4096)
        self.runs.setValue(8)
        self.runs.setEnabled(False)
        self.use_runs.toggled.connect(self.runs.setEnabled)
        runs_layout.addWidget(self.use_runs)
        runs_layout.addWidget(self.runs)
        form.addRow("设计大小", runs_wrap)
        self.replicates = NoWheelSpinBox()
        self.replicates.setRange(1, 50)
        self.replicates.setValue(1)
        form.addRow("仿行数", self.replicates)
        self.center_points = NoWheelSpinBox()
        self.center_points.setRange(0, 50)
        self.center_points.setValue(0)
        form.addRow("中心点数", self.center_points)
        fraction_wrap = QWidget()
        fraction_layout = QHBoxLayout(fraction_wrap)
        fraction_layout.setContentsMargins(0, 0, 0, 0)
        fraction_layout.setSpacing(8)
        self.use_fraction = QCheckBox("使用部分因子")
        self.fraction = NoWheelSpinBox()
        self.fraction.setRange(1, 15)
        self.fraction.setValue(1)
        self.fraction.setEnabled(False)
        self.use_fraction.toggled.connect(self.fraction.setEnabled)
        fraction_layout.addWidget(self.use_fraction)
        fraction_layout.addWidget(self.fraction)
        form.addRow("部分因子", fraction_wrap)
        self.randomize = QCheckBox("随机化运行顺序")
        self.randomize.setChecked(True)
        form.addRow("运行顺序", self.randomize)
        self.seed = QLineEdit()
        self.seed.setPlaceholderText("留空则使用随机种子")
        form.addRow("随机种子", self.seed)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok_btn.setText("生成设计")
        ok_btn.setObjectName("primaryButton")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        seed_text = self.seed.text().strip()
        return {
            "factors": self.factors.value(),
            "runs": self.runs.value() if self.use_runs.isChecked() else None,
            "replicates": self.replicates.value(),
            "center_points": self.center_points.value(),
            "fraction": self.fraction.value() if self.use_fraction.isChecked() else None,
            "randomize": self.randomize.isChecked(),
            "randomize_base": int(seed_text) if seed_text else None,
        }


class ExportDialog(QDialog):
    def __init__(self, parent=None, default_formats: list[str] | None = None):
        super().__init__(parent)
        self.setStyleSheet(build_stylesheet())
        self.setWindowTitle("导出分析报告")
        self.setMinimumWidth(380)
        layout = _setup_soft_dialog_card(
            self,
            "导出分析报告",
            glyph="↗",
            variant="mint",
            subtitle="勾选需要生成的报告格式，文件将保存在本次报告目录中",
        )
        selected = set(default_formats) if default_formats else {"docx", "xlsx", "pdf"}
        self.formats = {}
        for key, label in (
            ("docx", "Word 文档 (.docx)"),
            ("xlsx", "Excel 工作簿 (.xlsx)"),
            ("pdf", "PDF 文档 (.pdf)"),
        ):
            box = QCheckBox(label)
            box.setChecked(key in selected)
            self.formats[key] = box
            layout.addWidget(box)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok_btn.setText("开始导出")
        ok_btn.setObjectName("primaryButton")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected_formats(self):
        return [key for key, checkbox in self.formats.items() if checkbox.isChecked()]


class HistoryDialog(QDialog):
    """最近分析 / DOE 报告历史列表弹窗，支持搜索过滤、直接回看、打开目录与删除记录。"""

    def __init__(self, runs: list[dict], parent=None):
        super().__init__(parent)
        self.setStyleSheet(build_stylesheet())
        self.setWindowTitle("历史报告")
        self.resize(840, 520)
        self.selected_run_dir: str | None = None
        layout = _setup_soft_dialog_card(
            self,
            "历史报告记录",
            glyph="◷",
            variant="indigo",
            subtitle="双击或选择任意记录即可回看图表、结论并支持二次导出",
        )

        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("searchInput")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setPlaceholderText("搜索分析方法、源数据文件名或结论关键词…")
        self.search_edit.textChanged.connect(self.filter_items)
        self._search_anim = SoftInputFocusAnimator(self.search_edit, radius=14, padding="3px 13px")
        layout.addWidget(self.search_edit)

        self.list_widget = QListWidget()
        self.list_widget.setItemDelegate(HistoryItemDelegate(self.list_widget))
        self.list_widget.setMouseTracking(True)
        self.list_widget.setSpacing(4)
        for entry in runs:
            method = entry.get("method") or "未知记录"
            stamp = entry.get("finished_at") or entry.get("name") or ""
            n_val = entry.get("n")
            n_text = f" · n={n_val}" if n_val is not None else ""
            raw_file = str(entry.get("file") or "").strip()
            file_name = Path(raw_file).name if raw_file else ""
            file_text = f" · {file_name}" if file_name else ""
            conclusion = str(entry.get("conclusion") or "").strip().replace("\n", " ")
            if len(conclusion) > 84:
                conclusion = conclusion[:84] + "…"
            summary_line = f"{method}{n_text}{file_text}　[{stamp}]"
            if conclusion:
                summary_line += f"\n{conclusion}"
            item = QListWidgetItem(summary_line)
            item.setData(Qt.ItemDataRole.UserRole, entry.get("run_dir"))
            item.setData(Qt.ItemDataRole.UserRole + 1, f"{method} {file_name} {stamp} {conclusion}".lower())
            item.setData(
                Qt.ItemDataRole.UserRole + 2,
                {
                    "method": method,
                    "n_text": f"n={n_val}" if n_val is not None else "",
                    "file_name": file_name,
                    "stamp": stamp,
                    "conclusion": conclusion,
                },
            )
            self.list_widget.addItem(item)
        if self.list_widget.count():
            self.list_widget.setCurrentRow(0)
        self.list_widget.itemDoubleClicked.connect(lambda _item: self.accept())
        self.list_widget.currentRowChanged.connect(lambda _row: self._refresh_buttons())
        layout.addWidget(self.list_widget, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("关闭")
        self.load_button = buttons.addButton("查看报告", QDialogButtonBox.ButtonRole.AcceptRole)
        self.load_button.setObjectName("primaryButton")
        self.open_dir_button = buttons.addButton("打开目录", QDialogButtonBox.ButtonRole.ActionRole)
        self.delete_button = buttons.addButton("删除记录", QDialogButtonBox.ButtonRole.DestructiveRole)
        self.delete_button.setObjectName("cancelTaskButton")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.open_dir_button.clicked.connect(self._open_selected_dir)
        self.delete_button.clicked.connect(self._delete_selected_run)
        layout.addWidget(buttons)
        self._refresh_buttons()

    def filter_items(self, keyword: str) -> int:
        needle = (keyword or "").strip().lower()
        visible_rows: list[int] = []
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            haystack = str(item.data(Qt.ItemDataRole.UserRole + 1) or item.text().lower())
            matched = (not needle) or (needle in haystack)
            item.setHidden(not matched)
            if matched:
                visible_rows.append(i)
        current = self.list_widget.currentItem()
        if current is None or current.isHidden():
            if visible_rows:
                self.list_widget.setCurrentRow(visible_rows[0])
            else:
                self.list_widget.setCurrentRow(-1)
        self._refresh_buttons()
        return len(visible_rows)

    def _current_run_dir(self) -> str | None:
        item = self.list_widget.currentItem()
        if item is None or item.isHidden():
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _refresh_buttons(self) -> None:
        has_sel = self._current_run_dir() is not None
        self.load_button.setEnabled(has_sel)
        self.open_dir_button.setEnabled(has_sel)
        self.delete_button.setEnabled(has_sel)

    def _open_selected_dir(self):
        run_dir = self._current_run_dir()
        if run_dir and Path(run_dir).is_dir():
            open_local_path(run_dir)

    def delete_selected_run(self, *, confirm: bool = True) -> bool:
        run_dir = self._current_run_dir()
        if not run_dir:
            return False
        target = Path(run_dir)
        if confirm:
            answer = QMessageBox.question(
                self,
                "删除历史报告",
                f"确定永久删除报告目录「{target.name}」及其所有图表与导出文件吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        try:
            if target.exists():
                shutil.rmtree(target)
        except OSError as exc:
            QMessageBox.critical(self, "删除失败", f"无法删除目录：{exc}")
            return False
        row = self.list_widget.currentRow()
        if row >= 0:
            self.list_widget.takeItem(row)
        self._refresh_buttons()
        return True

    def _delete_selected_run(self):
        self.delete_selected_run(confirm=True)

    def accept(self):
        run_dir = self._current_run_dir()
        if not run_dir:
            return
        self.selected_run_dir = run_dir
        super().accept()


class ChartViewerDialog(QDialog):
    """独立高清图表查看器：支持多图左右翻页、缩放、拖拽平移、适应窗口、一键复制与另存为 PNG。"""

    def __init__(
        self,
        chart_path: str | Path,
        title: str = "",
        *,
        chart_paths: list[str | Path] | None = None,
        current_index: int = 0,
        parent=None,
    ):
        super().__init__(parent)
        self.setStyleSheet(build_stylesheet())
        raw_paths = [Path(p) for p in (chart_paths or [chart_path])]
        self._chart_paths: list[Path] = raw_paths or [Path(chart_path)]
        self._current_index: int = max(0, min(int(current_index), len(self._chart_paths) - 1))
        self.chart_path = self._chart_paths[self._current_index]
        self._pixmap = QPixmap(str(self.chart_path))
        self._zoom: float = 1.0
        self._fit_mode: bool = True
        self._pan_origin: QPoint | None = None
        self._pan_h_start: int = 0
        self._pan_v_start: int = 0
        initial_title = title or f"图表查看 — {_chart_label(self.chart_path)}"
        self.setWindowTitle(initial_title)
        self.resize(1000, 720)

        subtitle_hint = (
            "支持 ← / → 切换图表、Ctrl + 滚轮缩放与放大后拖拽平移，可一键复制高清图粘贴至 PPT / 文档"
            if len(self._chart_paths) > 1
            else "按住 Ctrl + 滚轮自由缩放、放大后支持鼠标拖拽平移，可一键复制高清图粘贴至 PPT / 文档"
        )
        layout = _setup_soft_dialog_card(
            self,
            initial_title,
            glyph="chart",
            variant="indigo",
            subtitle=subtitle_hint,
        )

        toolbar = QHBoxLayout()
        toolbar.setSpacing(7)

        fg = "#d2d4ce" if is_dark_theme() else "#202220"
        det = "#267dff"
        self.prev_btn = QPushButton("上一张")
        self.prev_btn.setObjectName("miniButton")
        self.prev_btn.setIcon(vector_icon("chevron_left", fg, active_color=det, size=13))
        self.prev_btn.setIconSize(QSize(13, 13))
        self.prev_btn.setToolTip("切换到上一张图表 (←)")
        self.prev_btn.clicked.connect(self.show_prev_chart)

        self.page_label = QLabel("")
        self.page_label.setObjectName("engineBadge")

        self.next_btn = QPushButton("下一张")
        self.next_btn.setObjectName("miniButton")
        self.next_btn.setIcon(vector_icon("chevron_right", fg, active_color=det, size=13))
        self.next_btn.setIconSize(QSize(13, 13))
        self.next_btn.setToolTip("切换到下一张图表 (→)")
        self.next_btn.clicked.connect(self.show_next_chart)

        multi = len(self._chart_paths) > 1
        for w in (self.prev_btn, self.page_label, self.next_btn):
            w.setVisible(multi)
            toolbar.addWidget(w)
        if multi:
            toolbar.addSpacing(6)

        self.zoom_out_btn = QPushButton("缩小")
        self.zoom_out_btn.setObjectName("miniButton")
        self.zoom_out_btn.setIcon(vector_icon("zoom_out", fg, active_color=det, size=13))
        self.zoom_out_btn.setIconSize(QSize(13, 13))
        self.zoom_out_btn.clicked.connect(lambda: self.set_zoom(self._zoom / 1.2))
        self.zoom_in_btn = QPushButton("放大")
        self.zoom_in_btn.setObjectName("miniButton")
        self.zoom_in_btn.setIcon(vector_icon("zoom_in", fg, active_color=det, size=13))
        self.zoom_in_btn.setIconSize(QSize(13, 13))
        self.zoom_in_btn.clicked.connect(lambda: self.set_zoom(self._zoom * 1.2))
        self.fit_btn = QPushButton("适应窗口")
        self.fit_btn.setObjectName("miniButton")
        self.fit_btn.setIcon(vector_icon("maximize", fg, active_color=det, size=13))
        self.fit_btn.setIconSize(QSize(13, 13))
        self.fit_btn.clicked.connect(self.fit_to_window)
        self.actual_btn = QPushButton("100%")
        self.actual_btn.setObjectName("miniButton")
        self.actual_btn.clicked.connect(lambda: self.set_zoom(1.0))
        self.zoom_label = QLabel("适应窗口")
        self.zoom_label.setObjectName("muted")

        self.copy_btn = QPushButton("复制到剪贴板")
        self.copy_btn.setObjectName("miniAccentButton")
        self.copy_btn.setIcon(vector_icon("copy", "#fafaf8", size=13))
        self.copy_btn.setIconSize(QSize(13, 13))
        self.copy_btn.clicked.connect(self.copy_to_clipboard)
        self.save_btn = QPushButton("另存为 PNG")
        self.save_btn.setObjectName("miniButton")
        self.save_btn.setIcon(vector_icon("save", fg, active_color=det, size=13))
        self.save_btn.setIconSize(QSize(13, 13))
        self.save_btn.clicked.connect(self.save_image_as)

        for btn in (self.zoom_out_btn, self.zoom_in_btn, self.fit_btn, self.actual_btn):
            toolbar.addWidget(btn)
        toolbar.addWidget(self.zoom_label)
        toolbar.addStretch(1)
        toolbar.addWidget(self.copy_btn)
        toolbar.addWidget(self.save_btn)
        layout.addLayout(toolbar)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("chartCanvas")
        self.scroll.setWidgetResizable(False)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.viewport().installEventFilter(self)
        self.image_label = QLabel()
        self.image_label.setObjectName("chartImageMount")
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setWidget(self.image_label)
        layout.addWidget(self.scroll, 1)

        self.status_hint = QLabel("就绪")
        self.status_hint.setObjectName("muted")
        layout.addWidget(self.status_hint)

        self._sync_gallery_nav()
        self._render_pixmap()

    def _sync_gallery_nav(self) -> None:
        total = len(self._chart_paths)
        self.page_label.setText(f"{self._current_index + 1} / {total}")
        self.prev_btn.setEnabled(self._current_index > 0)
        self.next_btn.setEnabled(self._current_index < total - 1)

    def show_chart_at(self, index: int) -> bool:
        if not (0 <= index < len(self._chart_paths)):
            return False
        self._current_index = index
        self.chart_path = self._chart_paths[index]
        self._pixmap = QPixmap(str(self.chart_path))
        self._fit_mode = True
        label = _chart_label(self.chart_path)
        full_title = f"图表查看 — {label}"
        self.setWindowTitle(full_title)
        if hasattr(self, "_card_title_label"):
            self._card_title_label.setText(full_title)
        self._sync_gallery_nav()
        self._render_pixmap()
        self.status_hint.setText(f"第 {index + 1} / {len(self._chart_paths)} 张 · {self.chart_path.name}")
        return True

    def show_prev_chart(self) -> bool:
        return self.show_chart_at(self._current_index - 1)

    def show_next_chart(self) -> bool:
        return self.show_chart_at(self._current_index + 1)

    def keyPressEvent(self, event):  # noqa: N802
        if len(self._chart_paths) > 1:
            if event.key() == Qt.Key.Key_Left:
                self.show_prev_chart()
                event.accept()
                return
            if event.key() == Qt.Key.Key_Right:
                self.show_next_chart()
                event.accept()
                return
        super().keyPressEvent(event)

    def _can_pan(self) -> bool:
        return (
            self.scroll.horizontalScrollBar().maximum() > 0
            or self.scroll.verticalScrollBar().maximum() > 0
        )

    def eventFilter(self, obj, event):  # noqa: N802
        if hasattr(self, "scroll") and obj is self.scroll.viewport():
            etype = event.type()
            if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton and self._can_pan():
                self._pan_origin = event.position().toPoint()
                self._pan_h_start = self.scroll.horizontalScrollBar().value()
                self._pan_v_start = self.scroll.verticalScrollBar().value()
                self.scroll.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
                return True
            if etype == QEvent.Type.MouseMove and self._pan_origin is not None:
                delta = event.position().toPoint() - self._pan_origin
                self.scroll.horizontalScrollBar().setValue(self._pan_h_start - delta.x())
                self.scroll.verticalScrollBar().setValue(self._pan_v_start - delta.y())
                return True
            if etype == QEvent.Type.MouseButtonRelease and self._pan_origin is not None:
                self._pan_origin = None
                self.scroll.viewport().setCursor(
                    Qt.CursorShape.OpenHandCursor if self._can_pan() else Qt.CursorShape.ArrowCursor
                )
                return True
        return super().eventFilter(obj, event)

    def _render_pixmap(self) -> None:
        if self._pixmap.isNull():
            self.image_label.setText(f"无法加载图表：{self.chart_path}")
            return
        if self._fit_mode:
            vp = self.scroll.viewport().size()
            avail_w = max(240, vp.width() - 34)
            avail_h = max(200, vp.height() - 34)
            scaled = self._pixmap.scaled(
                avail_w,
                avail_h,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._zoom = scaled.width() / max(1, self._pixmap.width())
            self.image_label.setPixmap(scaled)
            self.image_label.resize(scaled.width() + 14, scaled.height() + 14)
            self.zoom_label.setText(f"适应 ({int(round(self._zoom * 100))}%)")
        else:
            target_w = max(60, int(round(self._pixmap.width() * self._zoom)))
            target_h = max(60, int(round(self._pixmap.height() * self._zoom)))
            scaled = self._pixmap.scaled(
                target_w,
                target_h,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.image_label.setPixmap(scaled)
            self.image_label.resize(scaled.width() + 14, scaled.height() + 14)
            self.zoom_label.setText(f"{int(round(self._zoom * 100))}%")
        self.scroll.viewport().setCursor(
            Qt.CursorShape.OpenHandCursor if self._can_pan() else Qt.CursorShape.ArrowCursor
        )

    def set_zoom(self, factor: float) -> None:
        self._fit_mode = False
        self._zoom = max(0.2, min(4.0, float(factor)))
        self._render_pixmap()

    def fit_to_window(self) -> None:
        self._fit_mode = True
        self._render_pixmap()

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        if self._fit_mode:
            self._render_pixmap()

    def wheelEvent(self, event):  # noqa: N802
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.set_zoom(self._zoom * 1.15)
            elif delta < 0:
                self.set_zoom(self._zoom / 1.15)
            event.accept()
            return
        super().wheelEvent(event)

    def copy_to_clipboard(self) -> bool:
        if self._pixmap.isNull():
            return False
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setPixmap(self._pixmap)
            self.status_hint.setText("已将高清图表复制到剪贴板，可直接 Ctrl+V 粘贴。")
            self.copy_btn.setText("✓ 已复制")
            self.copy_btn.setStyleSheet(
                "background-color: #2152e7; color: #fafaf8; border: 1px solid #2152e7; "
                "border-radius: 999px; font-weight: 600; padding: 4px 13px; min-height: 20px; font-size: 8.6pt;"
            )
            QTimer.singleShot(1400, self._reset_copy_button)
            return True
        return False

    def _reset_copy_button(self) -> None:
        self.copy_btn.setText("复制到剪贴板")
        self.copy_btn.setStyleSheet("")

    def save_image_as(self) -> str | None:
        if self._pixmap.isNull():
            return None
        target, _ = QFileDialog.getSaveFileName(
            self,
            "另存为 PNG 图表",
            self.chart_path.name,
            "PNG 图像 (*.png)",
        )
        if not target:
            return None
        if self.chart_path.is_file():
            shutil.copy2(self.chart_path, target)
        else:
            self._pixmap.save(target, "PNG")
        self.status_hint.setText(f"图表已保存至：{target}")
        return target


class SettingsDialog(QDialog):
    """引擎策略（auto / minitab / python）与 LLM AI 增强解读可视化配置弹窗。"""

    ENGINE_OPTIONS = (
        ("auto", "自动模式（优先 Minitab，不可用时自动降级纯 Python）"),
        ("minitab", "严格 Minitab 模式（能力/控制图/MSA 必须使用 Minitab）"),
        ("python", "纯 Python 极速模式（完全不启动 Minitab COM）"),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(build_stylesheet())
        self.setWindowTitle("工作台设置 — 分析引擎与 AI 解读")
        self.setMinimumWidth(620)

        layout = _setup_soft_dialog_card(
            self,
            "引擎策略与 AI 深度解读",
            glyph="⚙",
            variant="indigo",
            subtitle="未启用 LLM 时，所有统计分析与规则解读均 100% 本地离线运行",
        )

        form = QFormLayout()
        form.setVerticalSpacing(12)

        self.engine_combo = NoWheelComboBox()
        for value, label in self.ENGINE_OPTIONS:
            self.engine_combo.addItem(label, value)
        current_engine = get_engine_mode()
        pos = self.engine_combo.findData(current_engine)
        if pos >= 0:
            self.engine_combo.setCurrentIndex(pos)
        form.addRow("统计引擎策略", self.engine_combo)

        llm = get_llm_config()
        self.llm_enabled = QCheckBox("启用 LLM 深度解读（失败时自动回退本地规则引擎）")
        self.llm_enabled.setChecked(bool(llm.get("enabled")))
        form.addRow("AI 解读增强", self.llm_enabled)

        self.llm_base_url = QLineEdit(str(llm.get("base_url") or "https://api.deepseek.com/v1"))
        self.llm_base_url.setPlaceholderText("例如：https://api.deepseek.com/v1")
        form.addRow("API Base URL", self.llm_base_url)

        self.llm_model = QLineEdit(str(llm.get("model") or "deepseek-chat"))
        self.llm_model.setPlaceholderText("例如：deepseek-chat / gpt-4o-mini")
        form.addRow("模型名称", self.llm_model)

        key_row = QHBoxLayout()
        key_row.setContentsMargins(0, 0, 0, 0)
        key_row.setSpacing(8)
        self.llm_api_key = QLineEdit(str(llm.get("api_key") or ""))
        self.llm_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.llm_api_key.setPlaceholderText("sk-...")
        self.toggle_key_btn = QPushButton("显示")
        self.toggle_key_btn.setObjectName("miniButton")
        self.toggle_key_btn.setCheckable(True)
        self.toggle_key_btn.toggled.connect(self._toggle_api_key_visibility)
        key_row.addWidget(self.llm_api_key, 1)
        key_row.addWidget(self.toggle_key_btn)
        key_wrap = QWidget()
        key_wrap.setLayout(key_row)
        form.addRow("API Key", key_wrap)

        self.llm_timeout = NoWheelSpinBox()
        self.llm_timeout.setRange(5, 300)
        self.llm_timeout.setSuffix(" 秒")
        self.llm_timeout.setValue(int(round(float(llm.get("timeout") or 60))))
        form.addRow("请求超时", self.llm_timeout)

        self.reduced_motion = QCheckBox("减弱界面动效（关闭过渡与流光动画，适合低功耗或偏好静态界面）")
        self.reduced_motion.setChecked(is_reduced_motion())
        form.addRow("动态效果", self.reduced_motion)

        self.theme_combo = NoWheelComboBox()
        self.theme_combo.addItem("纸面线场（Paper Light）", "light")
        self.theme_combo.addItem("暗夜线场（Night Field）", "dark")
        t_pos = self.theme_combo.findData(get_theme_mode())
        if t_pos >= 0:
            self.theme_combo.setCurrentIndex(t_pos)
        form.addRow("界面主题", self.theme_combo)

        self._focus_animators = [
            SoftInputFocusAnimator(w)
            for w in (
                self.engine_combo,
                self.llm_base_url,
                self.llm_model,
                self.llm_api_key,
                self.llm_timeout,
                self.theme_combo,
            )
        ]

        layout.addLayout(form)

        test_row = QHBoxLayout()
        test_row.setSpacing(10)
        self.test_conn_btn = QPushButton("测试 LLM 连通性")
        self.test_conn_btn.setObjectName("secondaryButton")
        self.test_conn_btn.clicked.connect(self.test_llm_connection)
        self.test_status_label = QLabel("未启用 LLM 时，所有分析 100% 离线运行本地规则解读。")
        self.test_status_label.setObjectName("muted")
        self.test_status_label.setWordWrap(True)
        test_row.addWidget(self.test_conn_btn)
        test_row.addWidget(self.test_status_label, 1)
        layout.addLayout(test_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok_btn.setText("保存设置")
        ok_btn.setObjectName("primaryButton")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.llm_enabled.toggled.connect(self._sync_llm_fields)
        self._sync_llm_fields(self.llm_enabled.isChecked())

    def _toggle_api_key_visibility(self, visible: bool) -> None:
        self.llm_api_key.setEchoMode(
            QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        )
        self.toggle_key_btn.setText("隐藏" if visible else "显示")

    def _sync_llm_fields(self, enabled: bool) -> None:
        for widget in (self.llm_base_url, self.llm_model, self.llm_api_key, self.toggle_key_btn, self.llm_timeout, self.test_conn_btn):
            widget.setEnabled(enabled)

    def values(self) -> dict:
        return {
            "engine_mode": str(self.engine_combo.currentData() or "auto"),
            "theme": str(self.theme_combo.currentData() or "light"),
            "reduced_motion": self.reduced_motion.isChecked(),
            "llm_enabled": self.llm_enabled.isChecked(),
            "llm_base_url": self.llm_base_url.text().strip().rstrip("/"),
            "llm_model": self.llm_model.text().strip(),
            "llm_api_key": self.llm_api_key.text().strip(),
            "llm_timeout": int(self.llm_timeout.value()),
        }

    def apply_to_env(self) -> dict:
        cfg = self.values()
        os.environ["WORKBENCH_ENGINE_MODE"] = cfg["engine_mode"]
        set_theme_mode(cfg["theme"])
        os.environ["WORKBENCH_REDUCED_MOTION"] = "1" if cfg["reduced_motion"] else "0"
        os.environ["WORKBENCH_LLM_ENABLED"] = "1" if cfg["llm_enabled"] else "0"
        if cfg["llm_base_url"]:
            os.environ["WORKBENCH_LLM_BASE_URL"] = cfg["llm_base_url"]
        if cfg["llm_model"]:
            os.environ["WORKBENCH_LLM_MODEL"] = cfg["llm_model"]
        os.environ["WORKBENCH_LLM_API_KEY"] = cfg["llm_api_key"]
        os.environ["WORKBENCH_LLM_TIMEOUT"] = str(cfg["llm_timeout"])
        return cfg

    def test_llm_connection(self) -> bool:
        cfg = self.values()
        if not cfg["llm_base_url"] or not cfg["llm_api_key"]:
            self.test_status_label.setText("请先填写 API Base URL 与 API Key。")
            self.test_status_label.setStyleSheet("color: #ec353e;")
            return False
        url = f"{cfg['llm_base_url']}/models"
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {cfg['llm_api_key']}",
                "Accept": "application/json",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=min(8, cfg["llm_timeout"])) as resp:
                status = getattr(resp, "status", 200)
                body = resp.read(2048).decode("utf-8", errors="ignore")
                try:
                    data = json.loads(body)
                    count = len(data.get("data") or [])
                    extra = f"（返回 {count} 个可用模型）" if count else ""
                except Exception:  # noqa: BLE001
                    extra = ""
                self.test_status_label.setText(f"连通成功（HTTP {status}）{extra}")
                self.test_status_label.setStyleSheet("color: #2152e7; font-weight: 600;")
                return True
        except urllib.error.HTTPError as exc:
            self.test_status_label.setText(f"接口返回 HTTP {exc.code}：{exc.reason}")
            self.test_status_label.setStyleSheet("color: #ec353e;")
            return False
        except Exception as exc:  # noqa: BLE001
            self.test_status_label.setText(f"连接失败：{exc}")
            self.test_status_label.setStyleSheet("color: #ec353e;")
            return False


class _MiniHistogramWidget(QWidget):
    """原生 QPainter 轻量直方图微件：零 Matplotlib 启动延迟，自动适配浅色/深色主题。"""

    def __init__(self, values: np.ndarray, *, mean_val: float, median_val: float, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(148)
        finite_vals = np.asarray(values, dtype=float)
        finite_vals = finite_vals[np.isfinite(finite_vals)]
        self._values = finite_vals
        self._mean = float(mean_val)
        self._median = float(median_val)
        n = len(finite_vals)
        bins = max(6, min(16, int(round(np.sqrt(max(n, 1))))))
        if n > 0 and float(np.max(finite_vals)) > float(np.min(finite_vals)):
            counts, edges = np.histogram(finite_vals, bins=bins)
        elif n > 0:
            v = float(finite_vals[0])
            counts, edges = np.array([n]), np.array([v - 0.5, v + 0.5])
        else:
            counts, edges = np.array([]), np.array([])
        self._counts = counts
        self._edges = edges

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        dark = is_dark_theme()
        tok = theme_tokens()
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor(tok["hairline"]), 1.0))
        painter.setBrush(QColor(tok["surface_subtle"]))
        painter.drawRoundedRect(rect, 12.0, 12.0)

        if len(self._counts) == 0:
            painter.setPen(QColor(tok["muted"]))
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), "无有效数值可绘制分布")
            return

        pad_l, pad_r, pad_t, pad_b = 14.0, 14.0, 20.0, 26.0
        plot = rect.adjusted(pad_l, pad_t, -pad_r, -pad_b)
        if plot.width() <= 20 or plot.height() <= 20:
            return

        grid_pen = QPen(QColor(tok["hairline"]), 0.8, Qt.PenStyle.DashLine)
        painter.setPen(grid_pen)
        for frac in (0.33, 0.66, 1.0):
            y = plot.bottom() - plot.height() * frac
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))

        max_c = max(1, int(np.max(self._counts)))
        n_bars = len(self._counts)
        step_w = plot.width() / n_bars
        gap = min(4.0, max(1.5, step_w * 0.16))
        bar_w = max(3.0, step_w - gap)

        for i, cnt in enumerate(self._counts):
            if cnt <= 0:
                continue
            bh = (cnt / max_c) * plot.height()
            bx = plot.left() + i * step_w + gap / 2.0
            by = plot.bottom() - bh
            brect = QRectF(bx, by, bar_w, bh)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#2152e7"))
            painter.drawRoundedRect(brect, min(3.0, bar_w / 3.0), min(3.0, bar_w / 3.0))

        lo, hi = float(self._edges[0]), float(self._edges[-1])
        span = max(1e-12, hi - lo)
        mean_x = plot.left() + ((self._mean - lo) / span) * plot.width()
        mean_x = max(plot.left() + 2.0, min(plot.right() - 2.0, mean_x))
        mean_pen = QPen(QColor("#ec353e"), 1.6, Qt.PenStyle.DashLine)
        painter.setPen(mean_pen)
        painter.drawLine(QPointF(mean_x, plot.top() - 4.0), QPointF(mean_x, plot.bottom()))

        lbl_font = QFont("Consolas", 8)
        lbl_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(lbl_font)
        painter.setPen(QColor("#ec353e"))
        mean_txt = f"MEAN {_compact_stat(self._mean)}"
        fm = QFontMetrics(lbl_font)
        tw = fm.horizontalAdvance(mean_txt)
        tx = max(plot.left(), min(plot.right() - tw, mean_x - tw / 2.0))
        painter.drawText(QRectF(tx, rect.top() + 3.0, tw + 6.0, 15.0), int(Qt.AlignmentFlag.AlignLeft), mean_txt)

        axis_font = QFont("Consolas", 8)
        painter.setFont(axis_font)
        painter.setPen(QColor(tok["muted"]))
        y_lbl = plot.bottom() + 4.0
        painter.drawText(QRectF(plot.left(), y_lbl, plot.width() * 0.35, 18.0), int(Qt.AlignmentFlag.AlignLeft), _compact_stat(lo))
        painter.drawText(
            QRectF(plot.left() + plot.width() * 0.3, y_lbl, plot.width() * 0.4, 18.0),
            int(Qt.AlignmentFlag.AlignCenter),
            f"MED {_compact_stat(self._median)}",
        )
        painter.drawText(
            QRectF(plot.left() + plot.width() * 0.65, y_lbl, plot.width() * 0.35, 18.0),
            int(Qt.AlignmentFlag.AlignRight),
            _compact_stat(hi),
        )


class _MiniCategoryBarsWidget(QWidget):
    """原生 QPainter Top-N 分类频数水平条形图微件，自动适配浅色/深色主题。"""

    def __init__(self, counts: list[tuple[str, int]], total_valid: int, parent=None):
        super().__init__(parent)
        self._counts = counts[:8]
        self._total = max(1, int(total_valid))
        self.setMinimumHeight(max(120, 26 * max(len(self._counts), 1) + 22))

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        dark = is_dark_theme()
        tok = theme_tokens()
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor(tok["hairline"]), 1.0))
        painter.setBrush(QColor(tok["surface_subtle"]))
        painter.drawRoundedRect(rect, 12.0, 12.0)

        if not self._counts:
            painter.setPen(QColor(tok["muted"]))
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), "无有效类别可展示")
            return

        max_cnt = max(1, max(c for _, c in self._counts))
        row_h = 25.0
        top_y = rect.top() + 12.0
        label_w = min(130.0, rect.width() * 0.28)
        val_w = 88.0
        bar_area_x = rect.left() + 12.0 + label_w + 8.0
        bar_area_w = max(40.0, rect.right() - 12.0 - val_w - 8.0 - bar_area_x)

        lbl_font = QFont(self.font())
        lbl_font.setPointSizeF(8.3)
        fm = QFontMetrics(lbl_font)

        for idx, (label, cnt) in enumerate(self._counts):
            y = top_y + idx * row_h
            painter.setFont(lbl_font)
            painter.setPen(QColor(tok["text_secondary"]))
            elided = fm.elidedText(str(label), Qt.TextElideMode.ElideRight, int(label_w))
            painter.drawText(
                QRectF(rect.left() + 12.0, y, label_w, row_h - 4.0),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                elided,
            )

            track = QRectF(bar_area_x, y + 6.0, bar_area_w, 9.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(tok["hairline_soft"]))
            painter.drawRoundedRect(track, 4.5, 4.5)

            fill_w = max(8.0, (cnt / max_cnt) * bar_area_w)
            fill_rect = QRectF(bar_area_x, y + 6.0, fill_w, 9.0)
            painter.setBrush(QColor("#2152e7"))
            painter.drawRoundedRect(fill_rect, 4.5, 4.5)

            pct = cnt / self._total * 100.0
            mono_font = QFont("Consolas", 8)
            painter.setFont(mono_font)
            painter.setPen(QColor(tok["muted"]))
            painter.drawText(
                QRectF(rect.right() - 12.0 - val_w, y, val_w, row_h - 4.0),
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                f"{cnt:,} ({pct:.1f}%)",
            )


def _compact_stat(val: float) -> str:
    if not np.isfinite(val):
        return "—"
    if val == 0:
        return "0"
    av = abs(val)
    if av >= 1e6 or av < 1e-3:
        return f"{val:.2e}"
    return f"{val:.5g}"


class ColumnProfileDialog(QDialog):
    """双击数据预览列头弹出的单列深度体检卡片：含分布微图、完整分位数/频数统计与快捷角色指定。"""

    def __init__(
        self,
        df: pd.DataFrame,
        col_index: int,
        *,
        profile: dict | None = None,
        on_assign_role=None,
        parent=None,
    ):
        super().__init__(parent)
        self.setStyleSheet(build_stylesheet())
        self.col_index = int(col_index)
        self._on_assign_role = on_assign_role
        raw_name = df.columns[self.col_index]
        self.col_name = clean_label(raw_name) or str(raw_name)
        series = df.iloc[:, self.col_index]
        prof = profile or {}

        n_total = len(series)
        n_valid = int(series.notna().sum())
        n_miss = n_total - n_valid
        miss_pct = (n_miss / max(1, n_total)) * 100.0
        n_unique = int(series.dropna().nunique())

        raw_num = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
        inf_count = int(np.isinf(raw_num).sum())
        finite_vals = raw_num[np.isfinite(raw_num)]
        num_series = pd.Series(finite_vals, dtype=float)
        is_numeric = bool(prof.get("is_numeric")) if "is_numeric" in prof else (
            len(finite_vals) > 0 and (n_valid == 0 or len(finite_vals) >= n_valid * 0.5)
        )
        kind = str(prof.get("kind") or ("numeric" if is_numeric else "category"))
        kind_label = {"numeric": "数值列", "category": "分类列", "id": "序号 / ID 列", "constant": "常量列"}.get(
            kind, "数据列"
        )
        variant = "indigo" if kind == "numeric" else ("mint" if kind == "category" else "slate")

        self.setWindowTitle(f"列体检 — {self.col_name}")
        if is_numeric and len(num_series) > 0:
            self.resize(590, 510)
        else:
            est_rows = min(8, max(1, n_unique))
            self.resize(560, min(500, 260 + est_rows * 26))

        layout = _setup_soft_dialog_card(
            self,
            f"列 #{self.col_index + 1} · {self.col_name}",
            glyph="inspect",
            variant=variant,
            subtitle=f"{kind_label} · 有效 {n_valid:,} / {n_total:,} 行 · 缺失 {n_miss:,} ({miss_pct:.1f}%) · 唯一值 {n_unique:,}",
        )

        badge_row = QHBoxLayout()
        badge_row.setSpacing(6)
        badge_texts = [
            kind_label,
            f"有效 {n_valid:,}",
            f"缺失 {miss_pct:.1f}%",
            f"唯一值 {n_unique:,}",
        ]
        if inf_count > 0:
            badge_texts.append(f"无穷值 {inf_count:,}")
        for text in badge_texts:
            pill = QLabel(text)
            pill.setObjectName("formatPill")
            badge_row.addWidget(pill)
        badge_row.addStretch(1)
        layout.addLayout(badge_row)

        self._summary_lines = [
            f"【列体检】列 #{self.col_index + 1}：{self.col_name}（{kind_label}）",
            f"有效 {n_valid:,} / {n_total:,} · 缺失 {n_miss:,} ({miss_pct:.1f}%) · 唯一值 {n_unique:,}",
        ]

        if is_numeric and len(num_series) > 0:
            vals = num_series.to_numpy(dtype=float)
            mean_v = float(np.mean(vals))
            std_v = float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0
            med_v = float(np.median(vals))
            min_v, max_v = float(np.min(vals)), float(np.max(vals))
            q1, q3 = float(np.percentile(vals, 25)), float(np.percentile(vals, 75))
            iqr = q3 - q1
            outliers = int(np.sum((vals < q1 - 1.5 * iqr) | (vals > q3 + 1.5 * iqr))) if iqr > 0 else 0
            skew_v = float(num_series.skew()) if len(vals) >= 3 else float("nan")
            kurt_v = float(num_series.kurt()) if len(vals) >= 4 else float("nan")

            kpi_row = QHBoxLayout()
            kpi_row.setSpacing(8)
            for k_lbl, k_val in (
                ("均值 Mean", _compact_stat(mean_v)),
                ("标准差 SD", _compact_stat(std_v)),
                ("中位数 Median", _compact_stat(med_v)),
                ("范围 Min ~ Max", f"{_compact_stat(min_v)} ~ {_compact_stat(max_v)}"),
            ):
                tile = QFrame()
                tile.setObjectName("profileKpiTile")
                t_lay = QVBoxLayout(tile)
                t_lay.setContentsMargins(10, 8, 10, 8)
                t_lay.setSpacing(2)
                l1 = QLabel(k_lbl)
                l1.setObjectName("profileKpiLabel")
                l2 = QLabel(k_val)
                l2.setObjectName("profileKpiValue")
                t_lay.addWidget(l1)
                t_lay.addWidget(l2)
                kpi_row.addWidget(tile, 1)
            layout.addLayout(kpi_row)

            self.mini_chart = _MiniHistogramWidget(vals, mean_val=mean_v, median_val=med_v, parent=self)
            layout.addWidget(self.mini_chart)

            detail_grid = QGridLayout()
            detail_grid.setHorizontalSpacing(16)
            detail_grid.setVerticalSpacing(6)
            norm_str = (
                "近似正态"
                if prof.get("looks_normal") is True
                else ("偏态 / 非正态" if prof.get("looks_normal") is False else "未检验")
            )
            details = [
                ("Q1 (25%)", _compact_stat(q1)),
                ("Q3 (75%)", _compact_stat(q3)),
                ("四分位距 IQR", _compact_stat(iqr)),
                ("偏度 Skewness", _compact_stat(skew_v)),
                ("峰度 Kurtosis", _compact_stat(kurt_v)),
                ("正态性判定", norm_str),
                ("IQR 潜在离群点", f"{outliers} 处"),
                ("体检标签", str(prof.get("summary_tag") or "—")),
            ]
            for idx, (k, v) in enumerate(details):
                r, c = divmod(idx, 2)
                kl = QLabel(k)
                kl.setObjectName("muted")
                vl = QLabel(v)
                vl.setObjectName("fieldLabel")
                detail_grid.addWidget(kl, r, c * 2)
                detail_grid.addWidget(vl, r, c * 2 + 1)
                self._summary_lines.append(f"- {k}：{v}")
            layout.addLayout(detail_grid)
        else:
            vc = series.dropna().astype(str).value_counts()
            top_items = [(str(k), int(v)) for k, v in vc.head(8).items()]
            self.mini_chart = _MiniCategoryBarsWidget(top_items, n_valid, parent=self)
            layout.addWidget(self.mini_chart, 1)
            for k, v in top_items[:5]:
                self._summary_lines.append(f"- {k}：{v:,} ({v / max(1, n_valid) * 100:.1f}%)")

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        if callable(self._on_assign_role):
            if is_numeric:
                self.set_target_btn = QPushButton("设为目标 Y")
                self.set_target_btn.setObjectName("secondaryButton")
                self.set_target_btn.clicked.connect(lambda: self._assign("target"))
                action_row.addWidget(self.set_target_btn)
            self.add_factor_btn = QPushButton("加入因子 X")
            self.add_factor_btn.setObjectName("miniButton")
            self.add_factor_btn.clicked.connect(lambda: self._assign("factor"))
            action_row.addWidget(self.add_factor_btn)
            if kind == "category":
                self.set_group_btn = QPushButton("设为分组列")
                self.set_group_btn.setObjectName("miniButton")
                self.set_group_btn.clicked.connect(lambda: self._assign("group"))
                action_row.addWidget(self.set_group_btn)

        action_row.addStretch(1)
        self.copy_profile_btn = QPushButton("复制统计摘要")
        self.copy_profile_btn.setObjectName("miniButton")
        self.copy_profile_btn.setIcon(vector_icon("copy", "#92968e" if is_dark_theme() else "#202220", active_color="#267dff", size=13))
        self.copy_profile_btn.setIconSize(QSize(13, 13))
        self.copy_profile_btn.clicked.connect(self.copy_summary)
        action_row.addWidget(self.copy_profile_btn)

        close_btn = QPushButton("关闭")
        close_btn.setObjectName("miniAccentButton")
        close_btn.setMinimumHeight(30)
        close_btn.clicked.connect(self.accept)
        action_row.addWidget(close_btn)
        layout.addLayout(action_row)

    def _assign(self, role: str) -> None:
        if callable(self._on_assign_role):
            self._on_assign_role(role, self.col_index)
        self.accept()

    def copy_summary(self) -> bool:
        clipboard = QApplication.clipboard()
        if clipboard is None:
            return False
        clipboard.setText("\n".join(self._summary_lines))
        self.copy_profile_btn.setText("已复制")
        return True
