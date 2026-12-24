# -*- coding: utf-8 -*-
"""工作台功能弹窗：数据筛选、DOE 设计参数、报告格式导出、历史报告回看。"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import analysis_core as core
from ..common import clean_label
from .theme import STYLE
from .widgets import NoWheelComboBox, NoWheelSpinBox


class ScopeDialog(QDialog):
    OPS = ("等于", "不等于", "包含", ">", ">=", "<", "<=", "为空", "非空")

    def __init__(self, df: pd.DataFrame, filters: list[dict], parent=None):
        super().__init__(parent)
        self.setStyleSheet(STYLE)
        self.df = df
        self.filters = []
        self.rows = []
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(120)
        self._preview_timer.timeout.connect(self.update_preview)
        self.setWindowTitle("筛选本次分析的数据范围")
        self.resize(760, 430)
        layout = QVBoxLayout(self)
        intro = QLabel("多个条件按 AND 合并。应用后，预览、分析和报告都会使用这个范围。")
        intro.setObjectName("muted")
        layout.addWidget(intro)

        self.rules_layout = QVBoxLayout()
        layout.addLayout(self.rules_layout)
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
        self.rules_layout.addWidget(wrap)
        if rule:
            index = int(rule.get("column", 0))
            column.setCurrentIndex(max(0, min(index, column.count() - 1)))
            operator.setCurrentText(rule.get("operator", "等于"))
            value.setText(str(rule.get("value", "")))
        operator.currentTextChanged.connect(lambda op, field=value: field.setDisabled(op in ("为空", "非空")))
        remove.clicked.connect(lambda _checked=False, current=entry: self.remove_row(current))
        value.textChanged.connect(self._schedule_preview)
        operator.currentTextChanged.connect(self._schedule_preview)
        column.currentIndexChanged.connect(self._schedule_preview)
        value.setDisabled(operator.currentText() in ("为空", "非空"))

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
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(STYLE)
        self.setWindowTitle("导出分析报告")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("选择需要生成的报告格式："))
        self.formats = {}
        for key, label in (
            ("docx", "Word 文档 (.docx)"),
            ("xlsx", "Excel 工作簿 (.xlsx)"),
            ("pdf", "PDF 文档 (.pdf)"),
        ):
            box = QCheckBox(label)
            box.setChecked(True)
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
    """最近分析 / DOE 报告历史列表弹窗，支持直接回看与二次导出。"""

    def __init__(self, runs: list[dict], parent=None):
        super().__init__(parent)
        self.setStyleSheet(STYLE)
        self.setWindowTitle("历史报告")
        self.resize(760, 440)
        self.selected_run_dir: str | None = None
        layout = QVBoxLayout(self)

        intro = QLabel("选择一条历史记录即可在主界面加载结果、查看图表或导出 Word / Excel / PDF。")
        intro.setObjectName("muted")
        layout.addWidget(intro)

        self.list_widget = QListWidget()
        for entry in runs:
            method = entry.get("method") or "未知记录"
            stamp = entry.get("finished_at") or entry.get("name") or ""
            n_val = entry.get("n")
            n_text = f" · n={n_val}" if n_val is not None else ""
            conclusion = str(entry.get("conclusion") or "").strip().replace("\n", " ")
            if len(conclusion) > 64:
                conclusion = conclusion[:64] + "…"
            summary_line = f"{method}{n_text}　[{stamp}]"
            if conclusion:
                summary_line += f"\n{conclusion}"
            item = QListWidgetItem(summary_line)
            item.setData(Qt.ItemDataRole.UserRole, entry.get("run_dir"))
            self.list_widget.addItem(item)
        if self.list_widget.count():
            self.list_widget.setCurrentRow(0)
        self.list_widget.itemDoubleClicked.connect(lambda _item: self.accept())
        layout.addWidget(self.list_widget, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.load_button = buttons.addButton("查看报告", QDialogButtonBox.ButtonRole.AcceptRole)
        self.open_dir_button = buttons.addButton("打开目录", QDialogButtonBox.ButtonRole.ActionRole)
        self.load_button.setEnabled(self.list_widget.count() > 0)
        self.open_dir_button.setEnabled(self.list_widget.count() > 0)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.open_dir_button.clicked.connect(self._open_selected_dir)
        layout.addWidget(buttons)

    def _current_run_dir(self) -> str | None:
        item = self.list_widget.currentItem()
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _open_selected_dir(self):
        run_dir = self._current_run_dir()
        if run_dir and Path(run_dir).is_dir():
            os.startfile(run_dir)

    def accept(self):
        run_dir = self._current_run_dir()
        if not run_dir:
            return
        self.selected_run_dir = run_dir
        super().accept()
