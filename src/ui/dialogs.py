# -*- coding: utf-8 -*-
"""工作台功能弹窗：数据筛选、DOE 设计、报告导出、历史回看、图表放大查看与偏好设置。"""
from __future__ import annotations

import json
import os
import shutil
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QStringListModel, QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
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
from ..common import clean_label
from .theme import STYLE
from .widgets import NoWheelComboBox, NoWheelSpinBox


def open_local_path(path: str | Path) -> bool:
    """使用 Qt 原生方式打开本地目录或文件，避免仅限 Windows 的 os.startfile 耦合。"""
    target = Path(path)
    if not target.exists():
        return False
    return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.resolve()))))


class ScopeDialog(QDialog):
    OPS = ("等于", "不等于", "包含", ">", ">=", "<", "<=", "为空", "非空")

    def __init__(self, df: pd.DataFrame, filters: list[dict], parent=None):
        super().__init__(parent)
        self.setStyleSheet(STYLE)
        self.df = df
        self.filters = []
        self.rows = []
        self._unique_cache: dict[int, list[str]] = {}
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(120)
        self._preview_timer.timeout.connect(self.update_preview)
        self.setWindowTitle("筛选本次分析的数据范围")
        self.resize(780, 460)
        layout = QVBoxLayout(self)
        intro = QLabel("多个条件按 AND 合并。应用后，预览、分析和报告都会使用这个范围；分类列支持输入联想。")
        intro.setObjectName("muted")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.rules_scroll = QScrollArea()
        self.rules_scroll.setWidgetResizable(True)
        self.rules_scroll.setFrameShape(QFrame.Shape.NoFrame)
        rules_host = QWidget()
        rules_host.setObjectName("scrollCanvas")
        self.rules_layout = QVBoxLayout(rules_host)
        self.rules_layout.setContentsMargins(2, 2, 6, 2)
        self.rules_layout.setSpacing(6)
        self.rules_layout.addStretch(1)
        self.rules_scroll.setWidget(rules_host)
        layout.addWidget(self.rules_scroll, 1)

        actions = QHBoxLayout()
        add_button = QPushButton("＋ 添加条件")
        add_button.clicked.connect(self.add_row)
        actions.addWidget(add_button)
        self.preview_label = QLabel()
        self.preview_label.setObjectName("muted")
        actions.addWidget(self.preview_label, 1)
        layout.addLayout(actions)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.apply_button = buttons.addButton("应用范围", QDialogButtonBox.ButtonRole.AcceptRole)
        self.clear_button = buttons.addButton("清除条件", QDialogButtonBox.ButtonRole.ResetRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.clear_button.clicked.connect(self.clear_rows)
        layout.addWidget(buttons)

        for rule in filters:
            self.add_row(rule)
        self.update_preview()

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
        column = NoWheelComboBox()
        for index, name in enumerate(self.df.columns):
            disp = clean_label(name) or str(name)
            column.addItem(f"{index + 1} · {disp}", index)
        operator = NoWheelComboBox()
        operator.addItems(self.OPS)
        value = QLineEdit()
        value.setPlaceholderText("输入筛选值")
        remove = QPushButton("移除")
        row.addWidget(column, 3)
        row.addWidget(operator, 1)
        row.addWidget(value, 2)
        row.addWidget(remove)
        entry = {"widget": wrap, "column": column, "operator": operator, "value": value}
        self.rows.append(entry)
        # 插入在底部 stretch 之前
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

    def _on_column_changed(self, entry: dict) -> None:
        self._update_value_completer(entry)
        self._schedule_preview()

    def remove_row(self, row):
        self.rows.remove(row)
        row["widget"].deleteLater()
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
            self.preview_label.setStyleSheet("color: #B54745")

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
        self.setStyleSheet(STYLE)
        self.setWindowTitle("生成 DOE 试验设计")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setVerticalSpacing(12)
        self.factors = NoWheelSpinBox()
        self.factors.setRange(2, 15)
        self.factors.setValue(3)
        form.addRow("因子数", self.factors)
        runs_wrap = QWidget()
        runs_layout = QHBoxLayout(runs_wrap)
        runs_layout.setContentsMargins(0, 0, 0, 0)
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
        layout.addWidget(QLabel("设计生成后会输出可填写响应值的 Excel 运行表。"))
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("生成设计")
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
        self.setStyleSheet(STYLE)
        self.setWindowTitle("导出分析报告")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("选择需要生成的报告格式："))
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
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("开始导出")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected_formats(self):
        return [key for key, checkbox in self.formats.items() if checkbox.isChecked()]


class HistoryDialog(QDialog):
    """最近分析 / DOE 报告历史列表弹窗，支持搜索过滤、直接回看、打开目录与删除记录。"""

    def __init__(self, runs: list[dict], parent=None):
        super().__init__(parent)
        self.setStyleSheet(STYLE)
        self.setWindowTitle("历史报告")
        self.resize(800, 480)
        self.selected_run_dir: str | None = None
        layout = QVBoxLayout(self)

        intro = QLabel("选择一条历史记录即可在主界面加载结果、查看图表或导出 Word / Excel / PDF。")
        intro.setObjectName("muted")
        layout.addWidget(intro)

        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("searchInput")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setPlaceholderText("搜索分析方法、源数据文件名或结论关键词…")
        self.search_edit.textChanged.connect(self.filter_items)
        layout.addWidget(self.search_edit)

        self.list_widget = QListWidget()
        for entry in runs:
            method = entry.get("method") or "未知记录"
            stamp = entry.get("finished_at") or entry.get("name") or ""
            n_val = entry.get("n")
            n_text = f" · n={n_val}" if n_val is not None else ""
            raw_file = str(entry.get("file") or "").strip()
            file_name = Path(raw_file).name if raw_file else ""
            file_text = f" · {file_name}" if file_name else ""
            conclusion = str(entry.get("conclusion") or "").strip().replace("\n", " ")
            if len(conclusion) > 72:
                conclusion = conclusion[:72] + "…"
            summary_line = f"{method}{n_text}{file_text}　[{stamp}]"
            if conclusion:
                summary_line += f"\n{conclusion}"
            item = QListWidgetItem(summary_line)
            item.setData(Qt.ItemDataRole.UserRole, entry.get("run_dir"))
            item.setData(Qt.ItemDataRole.UserRole + 1, f"{method} {file_name} {stamp} {conclusion}".lower())
            self.list_widget.addItem(item)
        if self.list_widget.count():
            self.list_widget.setCurrentRow(0)
        self.list_widget.itemDoubleClicked.connect(lambda _item: self.accept())
        self.list_widget.currentRowChanged.connect(lambda _row: self._refresh_buttons())
        layout.addWidget(self.list_widget, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.load_button = buttons.addButton("查看报告", QDialogButtonBox.ButtonRole.AcceptRole)
        self.open_dir_button = buttons.addButton("打开目录", QDialogButtonBox.ButtonRole.ActionRole)
        self.delete_button = buttons.addButton("删除记录", QDialogButtonBox.ButtonRole.DestructiveRole)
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
    """独立高清图表查看器：支持缩放、适应窗口、一键复制到剪贴板与另存为 PNG。"""

    def __init__(self, chart_path: str | Path, title: str = "", parent=None):
        super().__init__(parent)
        self.setStyleSheet(STYLE)
        self.chart_path = Path(chart_path)
        self._pixmap = QPixmap(str(self.chart_path))
        self._zoom: float = 1.0
        self._fit_mode: bool = True
        self.setWindowTitle(title or f"图表查看 — {self.chart_path.name}")
        self.resize(960, 680)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self.zoom_out_btn = QPushButton("缩小 (−)")
        self.zoom_out_btn.setObjectName("miniButton")
        self.zoom_out_btn.clicked.connect(lambda: self.set_zoom(self._zoom / 1.2))
        self.zoom_in_btn = QPushButton("放大 (+)")
        self.zoom_in_btn.setObjectName("miniButton")
        self.zoom_in_btn.clicked.connect(lambda: self.set_zoom(self._zoom * 1.2))
        self.fit_btn = QPushButton("适应窗口")
        self.fit_btn.setObjectName("miniButton")
        self.fit_btn.clicked.connect(self.fit_to_window)
        self.actual_btn = QPushButton("100%")
        self.actual_btn.setObjectName("miniButton")
        self.actual_btn.clicked.connect(lambda: self.set_zoom(1.0))
        self.zoom_label = QLabel("适应窗口")
        self.zoom_label.setObjectName("muted")

        self.copy_btn = QPushButton("复制到剪贴板")
        self.copy_btn.setObjectName("miniAccentButton")
        self.copy_btn.clicked.connect(self.copy_to_clipboard)
        self.save_btn = QPushButton("另存为 PNG")
        self.save_btn.setObjectName("miniButton")
        self.save_btn.clicked.connect(self.save_image_as)

        for btn in (self.zoom_out_btn, self.zoom_in_btn, self.fit_btn, self.actual_btn):
            toolbar.addWidget(btn)
        toolbar.addWidget(self.zoom_label)
        toolbar.addStretch(1)
        toolbar.addWidget(self.copy_btn)
        toolbar.addWidget(self.save_btn)
        layout.addLayout(toolbar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(False)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setWidget(self.image_label)
        layout.addWidget(self.scroll, 1)

        self.status_hint = QLabel("提示：按住 Ctrl + 滚轮可自由缩放，点击「复制到剪贴板」可直接粘贴到 PPT / 文档。")
        self.status_hint.setObjectName("muted")
        layout.addWidget(self.status_hint)

        self._render_pixmap()

    def _render_pixmap(self) -> None:
        if self._pixmap.isNull():
            self.image_label.setText(f"无法加载图表：{self.chart_path}")
            return
        if self._fit_mode:
            vp = self.scroll.viewport().size()
            avail_w = max(240, vp.width() - 20)
            avail_h = max(200, vp.height() - 20)
            scaled = self._pixmap.scaled(
                avail_w,
                avail_h,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._zoom = scaled.width() / max(1, self._pixmap.width())
            self.image_label.setPixmap(scaled)
            self.image_label.resize(scaled.size())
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
            self.image_label.resize(scaled.size())
            self.zoom_label.setText(f"{int(round(self._zoom * 100))}%")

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
            return True
        return False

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
        self.setStyleSheet(STYLE)
        self.setWindowTitle("工作台设置 — 分析引擎与 AI 解读")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setVerticalSpacing(10)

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
        key_row.setSpacing(6)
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

        layout.addLayout(form)

        test_row = QHBoxLayout()
        self.test_conn_btn = QPushButton("测试 LLM 连通性")
        self.test_conn_btn.setObjectName("miniButton")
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
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("保存设置")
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
            "llm_enabled": self.llm_enabled.isChecked(),
            "llm_base_url": self.llm_base_url.text().strip().rstrip("/"),
            "llm_model": self.llm_model.text().strip(),
            "llm_api_key": self.llm_api_key.text().strip(),
            "llm_timeout": int(self.llm_timeout.value()),
        }

    def apply_to_env(self) -> dict:
        cfg = self.values()
        os.environ["WORKBENCH_ENGINE_MODE"] = cfg["engine_mode"]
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
            self.test_status_label.setStyleSheet("color: #B42318;")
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
                self.test_status_label.setStyleSheet("color: #0F766E; font-weight: 600;")
                return True
        except urllib.error.HTTPError as exc:
            self.test_status_label.setText(f"接口返回 HTTP {exc.code}：{exc.reason}")
            self.test_status_label.setStyleSheet("color: #B42318;")
            return False
        except Exception as exc:  # noqa: BLE001
            self.test_status_label.setText(f"连接失败：{exc}")
            self.test_status_label.setStyleSheet("color: #B42318;")
            return False
