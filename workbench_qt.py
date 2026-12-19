# -*- coding: utf-8 -*-
"""PySide6 主桌面工作台；复用现有分析核心与报告流程。"""
from __future__ import annotations

import html
import math
import os
import sys
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QImageReader, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QProgressBar,
    QSpinBox,
    QTabWidget,
    QTableView,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import REPORTS_DIR  # noqa: E402
from src import analysis_core as core  # noqa: E402
from src import doe_analysis  # noqa: E402
from src import explorer  # noqa: E402
from src import planner  # noqa: E402
from src import report as report_module  # noqa: E402
from src.common import clean_label, format_metric_value, setup_logging  # noqa: E402
from src.export import _chart_label, export_report  # noqa: E402
from src.interpret import format_interpretation_text  # noqa: E402


class AnalysisSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class AnalysisWorker(QRunnable):
    def __init__(self, kwargs):
        super().__init__()
        self.kwargs = kwargs
        self.signals = AnalysisSignals()

    def run(self):
        try:
            self.signals.finished.emit(core.run_analysis(**self.kwargs))
        except Exception as exc:  # noqa: BLE001
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")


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
        column = QComboBox()
        for index, name in enumerate(self.df.columns):
            column.addItem(f"{index + 1} · {name}", index)
        operator = QComboBox()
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
            filters.append({
                "column": index,
                "column_name": str(self.df.columns[index]),
                "operator": row["operator"].currentText(),
                "value": row["value"].text().strip(),
            })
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
        self.factors = QSpinBox()
        self.factors.setRange(2, 15)
        self.factors.setValue(3)
        form.addRow("因子数", self.factors)
        runs_wrap = QWidget()
        runs_layout = QHBoxLayout(runs_wrap)
        runs_layout.setContentsMargins(0, 0, 0, 0)
        self.use_runs = QCheckBox("指定运行次数")
        self.runs = QSpinBox()
        self.runs.setRange(2, 4096)
        self.runs.setValue(8)
        self.runs.setEnabled(False)
        self.use_runs.toggled.connect(self.runs.setEnabled)
        runs_layout.addWidget(self.use_runs)
        runs_layout.addWidget(self.runs)
        form.addRow("设计大小", runs_wrap)
        self.replicates = QSpinBox()
        self.replicates.setRange(1, 50)
        self.replicates.setValue(1)
        form.addRow("仿行数", self.replicates)
        self.center_points = QSpinBox()
        self.center_points.setRange(0, 50)
        self.center_points.setValue(0)
        form.addRow("中心点数", self.center_points)
        fraction_wrap = QWidget()
        fraction_layout = QHBoxLayout(fraction_wrap)
        fraction_layout.setContentsMargins(0, 0, 0, 0)
        self.use_fraction = QCheckBox("使用部分因子")
        self.fraction = QSpinBox()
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
        for key, label in (("docx", "Word 文档 (.docx)"), ("xlsx", "Excel 工作簿 (.xlsx)"), ("pdf", "PDF 文档 (.pdf)")):
            box = QCheckBox(label)
            box.setChecked(True)
            self.formats[key] = box
            layout.addWidget(box)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok)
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


class DesignWorker(QRunnable):
    def __init__(self, kwargs):
        super().__init__()
        self.kwargs = kwargs
        self.signals = AnalysisSignals()

    def run(self):
        try:
            from src import doe

            self.signals.finished.emit(doe.create_design(**self.kwargs))
        except Exception as exc:  # noqa: BLE001
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")


class CallableWorker(QRunnable):
    def __init__(self, function, *args, **kwargs):
        super().__init__()
        self.function = function
        self.args = args
        self.kwargs = kwargs
        self.signals = AnalysisSignals()

    def run(self):
        try:
            self.signals.finished.emit(self.function(*self.args, **self.kwargs))
        except Exception as exc:  # noqa: BLE001
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")


class QtWorkbench(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("AI 数据分析工作台")
        self.resize(1500, 940)
        self.setMinimumSize(1120, 740)
        self.file_path: str | None = None
        self.sheet: str | None = None
        self.header_row: int = 1
        self.output_root: Path = Path(REPORTS_DIR)
        self.df: pd.DataFrame | None = None
        self.scope_df: pd.DataFrame | None = None
        self.row_filters: list[dict] = []
        self.column_selectors: list[QComboBox] = []
        self.param_inputs: dict[str, tuple[QLineEdit, str, float | None]] = {}
        self.column_profiles: list[dict] = []
        self.current_plan: dict | None = None
        self.plan_analysis_checks: list[tuple[QCheckBox, dict]] = []
        self.plan_chart_checks: list[tuple[QCheckBox, dict]] = []
        self._updating_explore = False
        self.factor_list: QListWidget | None = None
        self.response_combo: QComboBox | None = None
        self.last_result: dict | None = None
        self.last_result_kind: str | None = None
        self.thread_pool = QThreadPool.globalInstance()
        self.active_worker = None
        self.current_step = 0
        self._hide_progress_timer = QTimer(self)
        self._hide_progress_timer.setSingleShot(True)
        self._hide_progress_timer.setInterval(1400)
        self._hide_progress_timer.timeout.connect(self._hide_finished_progress)
        self._build_ui()

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("appRoot")
        self.setCentralWidget(root)
        page = QVBoxLayout(root)
        page.setContentsMargins(22, 18, 22, 16)
        page.setSpacing(14)

        header = QFrame()
        header.setObjectName("header")
        hbox = QHBoxLayout(header)
        hbox.setContentsMargins(22, 16, 22, 16)
        title_block = QVBoxLayout()
        title = QLabel("AI 数据分析工作台")
        title.setObjectName("appTitle")
        subtitle = QLabel("定义数据范围 · 指定变量角色 · 复核分析结果")
        subtitle.setObjectName("appSubtitle")
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        hbox.addLayout(title_block, 1)
        self.status_label = QLabel("选择数据文件开始")
        self.status_label.setObjectName("headerStatus")
        hbox.addWidget(self.status_label, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        page.addWidget(header)

        source = QGroupBox("数据源与分析范围")
        source_box = QVBoxLayout(source)
        source_box.setContentsMargins(16, 16, 16, 12)
        source_box.setSpacing(10)

        row_file = QHBoxLayout()
        row_file.setSpacing(10)
        self.file_label = QLabel("尚未选择数据文件（Excel / CSV）")
        self.file_label.setObjectName("muted")
        self.file_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.file_label.setMinimumWidth(160)
        browse = QPushButton("浏览文件")
        self.browse_button = browse
        browse.setObjectName("secondaryButton")
        browse.clicked.connect(self.choose_file)
        self.design_button = QPushButton("生成 DOE 设计")
        self.design_button.clicked.connect(self.open_design_dialog)
        self.doe_analysis_button = QPushButton("DOE 数据分析")
        self.doe_analysis_button.setEnabled(False)
        self.doe_analysis_button.clicked.connect(self.select_doe_analysis)
        self.history_button = QPushButton("历史报告")
        self.history_button.clicked.connect(self.open_history_dialog)
        row_file.addWidget(QLabel("文件"))
        row_file.addWidget(self.file_label, 1)
        row_file.addWidget(browse)
        row_file.addWidget(self.design_button)
        row_file.addWidget(self.doe_analysis_button)
        row_file.addWidget(self.history_button)
        source_box.addLayout(row_file)

        row_scope = QHBoxLayout()
        row_scope.setSpacing(10)
        self.sheet_combo = QComboBox()
        self.sheet_combo.setMinimumWidth(145)
        self.sheet_combo.setMaximumWidth(200)
        self.sheet_combo.currentTextChanged.connect(self.load_sheet_async)
        self.header_row_spin = QSpinBox()
        self.header_row_spin.setRange(1, 50)
        self.header_row_spin.setValue(1)
        self.header_row_spin.setPrefix("第 ")
        self.header_row_spin.setSuffix(" 行")
        self.header_row_spin.setMinimumHeight(32)
        self.header_row_spin.setMinimumWidth(88)
        self.header_row_spin.setEnabled(False)
        self.header_row_spin.setToolTip("指定列名所在行号（Excel 带合并大标题行时可改为第 2 行或更高）")
        self.header_row_spin.valueChanged.connect(self._on_header_row_changed)
        self.scope_button = QPushButton("筛选数据范围")
        self.scope_button.setEnabled(False)
        self.scope_button.clicked.connect(self.open_scope)
        self.scope_summary = QLabel("全表数据")
        self.scope_summary.setObjectName("muted")
        self.output_dir_label = QLabel(str(self.output_root))
        self.output_dir_label.setObjectName("muted")
        self.output_dir_label.setToolTip(str(self.output_root))
        self.output_dir_label.setMinimumWidth(120)
        self.output_dir_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.choose_output_button = QPushButton("选择输出目录")
        self.choose_output_button.clicked.connect(self.choose_output_dir)
        row_scope.addWidget(QLabel("工作表"))
        row_scope.addWidget(self.sheet_combo)
        row_scope.addWidget(QLabel("表头行"))
        row_scope.addWidget(self.header_row_spin)
        row_scope.addWidget(self.scope_button)
        row_scope.addWidget(self.scope_summary)
        row_scope.addSpacing(12)
        row_scope.addWidget(QLabel("输出目录"))
        row_scope.addWidget(self.output_dir_label, 1)
        row_scope.addWidget(self.choose_output_button)
        source_box.addLayout(row_scope)
        page.addWidget(source)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setMinimumWidth(205)
        sidebar.setMaximumWidth(245)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(14, 18, 14, 14)
        side_layout.setSpacing(8)
        workflow_title = QLabel("工作流程")
        workflow_title.setObjectName("sideTitle")
        side_layout.addWidget(workflow_title)
        step_row = QHBoxLayout()
        self.step_progress = QProgressBar()
        self.step_progress.setOrientation(Qt.Orientation.Vertical)
        self.step_progress.setRange(0, 4)
        self.step_progress.setValue(0)
        self.step_progress.setTextVisible(False)
        self.step_progress.setInvertedAppearance(True)
        self.step_progress.setFixedSize(10, 220)
        self.step_progress.setObjectName("sideProgress")
        step_row.addWidget(self.step_progress, 0)
        step_labels = QVBoxLayout()
        step_labels.setSpacing(12)
        self._step_buttons = []
        steps = (
            ("01  选择数据", self._focus_data),
            ("02  定义范围", self.open_scope),
            ("03  配置分析", self._focus_analysis),
            ("04  查看结果", self._focus_results),
        )
        for index, (text, callback) in enumerate(steps, start=1):
            button = QPushButton(text)
            button.setObjectName("stepButton")
            button.setCheckable(True)
            button.setMinimumHeight(40)
            button.setAccessibleName(text)
            description = ("选择 Excel 文件与工作表", "查看预览并设置行筛选条件", "选择分析方法和变量角色", "查看结果并导出报告")[index - 1]
            button.setAccessibleDescription(description)
            button.setToolTip(description)
            button.clicked.connect(lambda _checked=False, step=index, action=callback: self._navigate_step(step, action))
            self._step_buttons.append(button)
            step_labels.addWidget(button)
        step_row.addLayout(step_labels, 1)
        side_layout.addLayout(step_row)
        self.step_status_label = QLabel()
        self.step_status_label.setObjectName("stepStatus")
        self.step_status_label.setWordWrap(True)
        self.step_status_label.setMinimumHeight(74)
        side_layout.addWidget(self.step_status_label)
        side_layout.addSpacing(16)
        sidebar_note = QLabel("范围、变量和分析参数会随结果一起记录，方便复核与复现。")
        sidebar_note.setObjectName("muted")
        sidebar_note.setWordWrap(True)
        side_layout.addWidget(sidebar_note)
        side_layout.addStretch(1)
        self.side_scope_label = QLabel("尚未选择数据")
        self.side_scope_label.setObjectName("sideInfo")
        self.side_scope_label.setWordWrap(True)
        side_layout.addWidget(self.side_scope_label)
        split.addWidget(sidebar)

        plan = QGroupBox("分析方案")
        plan.setMinimumWidth(400)
        plan.setMaximumWidth(540)
        plan_layout = QVBoxLayout(plan)
        plan_layout.setContentsMargins(14, 18, 14, 14)
        plan_layout.setSpacing(10)

        self.mode_tabs = QTabWidget()

        # ---------- Tab 0: 智能探索（顶部意图栏固定 + 中部纵向可滚 + 底部执行按钮固定） ----------
        explore_tab = QWidget()
        explore_outer = QVBoxLayout(explore_tab)
        explore_outer.setContentsMargins(8, 10, 8, 8)
        explore_outer.setSpacing(8)

        intent_row = QHBoxLayout()
        intent_row.setSpacing(6)
        self.intent_edit = QLineEdit()
        self.intent_edit.setMinimumHeight(34)
        self.intent_edit.setMinimumWidth(80)
        self.intent_edit.setPlaceholderText("输入目标，如：温度和机台对厚度的影响，规格 9.8~10.2")
        self.intent_edit.returnPressed.connect(self.apply_intent_plan)
        self.plan_button = QPushButton("智能规划")
        self.plan_button.setObjectName("secondaryButton")
        self.plan_button.setMinimumHeight(34)
        self.plan_button.setFixedWidth(84)
        self.plan_button.setEnabled(False)
        self.plan_button.clicked.connect(self.apply_intent_plan)
        intent_row.addWidget(self.intent_edit, 1)
        intent_row.addWidget(self.plan_button)
        explore_outer.addLayout(intent_row)

        explore_scroll = QScrollArea()
        explore_scroll.setWidgetResizable(True)
        explore_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        explore_scroll.setFrameShape(QFrame.Shape.NoFrame)
        explore_inner = QWidget()
        explore_inner.setObjectName("scrollCanvas")
        explore_layout = QVBoxLayout(explore_inner)
        explore_layout.setContentsMargins(0, 2, 6, 8)
        explore_layout.setSpacing(10)

        var_form = QFormLayout()
        var_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        var_form.setVerticalSpacing(6)
        self.explore_target_combo = QComboBox()
        self.explore_target_combo.setMinimumHeight(34)
        self.explore_target_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.explore_target_combo.setMinimumContentsLength(10)
        self.explore_target_combo.currentIndexChanged.connect(self._on_explore_vars_changed)
        var_form.addRow("目标变量 Y", self.explore_target_combo)

        factors_box = QWidget()
        factors_layout = QVBoxLayout(factors_box)
        factors_layout.setContentsMargins(0, 0, 0, 0)
        factors_layout.setSpacing(5)

        factor_tools = QHBoxLayout()
        factor_tools.setContentsMargins(0, 0, 0, 0)
        factor_tools.setSpacing(6)
        self.select_num_factors_btn = QPushButton("全选数值列")
        self.select_num_factors_btn.setObjectName("miniButton")
        self.select_num_factors_btn.setToolTip("一键选中全部非序号、非常数数值列（自动排除当前目标 Y）")
        self.select_num_factors_btn.setEnabled(False)
        self.select_num_factors_btn.clicked.connect(self.select_numeric_factors)
        factor_tools.addWidget(self.select_num_factors_btn)

        self.select_all_factors_btn = QPushButton("全选")
        self.select_all_factors_btn.setObjectName("miniButton")
        self.select_all_factors_btn.setToolTip("一键选中全部非序号、非常数候选列（含数值与分类列，自动排除目标 Y）")
        self.select_all_factors_btn.setEnabled(False)
        self.select_all_factors_btn.clicked.connect(self.select_all_factors)
        factor_tools.addWidget(self.select_all_factors_btn)

        self.clear_factors_btn = QPushButton("清空")
        self.clear_factors_btn.setObjectName("miniButton")
        self.clear_factors_btn.setToolTip("取消勾选所有候选因子")
        self.clear_factors_btn.setEnabled(False)
        self.clear_factors_btn.clicked.connect(self.clear_selected_factors)
        factor_tools.addWidget(self.clear_factors_btn)

        factor_tools.addStretch(1)
        self.factors_count_label = QLabel("已选 0 列")
        self.factors_count_label.setObjectName("muted")
        factor_tools.addWidget(self.factors_count_label)
        factors_layout.addLayout(factor_tools)

        self.explore_factors_list = QListWidget()
        self.explore_factors_list.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        self.explore_factors_list.setMinimumHeight(112)
        self.explore_factors_list.setMaximumHeight(136)
        self.explore_factors_list.itemSelectionChanged.connect(self._on_explore_vars_changed)
        factors_layout.addWidget(self.explore_factors_list)
        var_form.addRow("候选因子 / X（可多选，支持数值与分类列）", factors_box)

        self.explore_group_combo = QComboBox()
        self.explore_group_combo.setMinimumHeight(34)
        self.explore_group_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.explore_group_combo.setMinimumContentsLength(10)
        self.explore_group_combo.currentIndexChanged.connect(self._on_explore_vars_changed)
        var_form.addRow("分组 / 着色列（可选）", self.explore_group_combo)

        spec_grid = QGridLayout()
        spec_grid.setContentsMargins(0, 0, 0, 0)
        spec_grid.setHorizontalSpacing(8)
        spec_grid.setVerticalSpacing(6)
        self.spec_lsl = QLineEdit()
        self.spec_lsl.setPlaceholderText("规格下限 LSL")
        self.spec_usl = QLineEdit()
        self.spec_usl.setPlaceholderText("规格上限 USL")
        self.spec_target = QLineEdit()
        self.spec_target.setPlaceholderText("目标值（可选）")
        self.spec_subgroup = QLineEdit()
        self.spec_subgroup.setPlaceholderText("子组大小（默认1）")
        for field in (self.spec_lsl, self.spec_usl, self.spec_target, self.spec_subgroup):
            field.setMinimumHeight(32)
            field.setMinimumWidth(60)
            field.textChanged.connect(self._on_explore_vars_changed)
        spec_grid.addWidget(self.spec_lsl, 0, 0)
        spec_grid.addWidget(self.spec_usl, 0, 1)
        spec_grid.addWidget(self.spec_target, 1, 0)
        spec_grid.addWidget(self.spec_subgroup, 1, 1)
        spec_wrap = QWidget()
        spec_wrap.setLayout(spec_grid)
        var_form.addRow("规格限与子组（可选）", spec_wrap)
        explore_layout.addLayout(var_form)

        self.plan_reason_label = QLabel("导入数据后，勾选变量或输入意图，系统将自动推荐分析方法与可选图表。")
        self.plan_reason_label.setObjectName("stepStatus")
        self.plan_reason_label.setWordWrap(True)
        explore_layout.addWidget(self.plan_reason_label)

        lbl_a = QLabel("推荐统计分析（自由勾选，一次连跑）")
        lbl_a.setObjectName("sectionSubTitle")
        explore_layout.addWidget(lbl_a)
        self.plan_analyses_layout = QVBoxLayout()
        self.plan_analyses_layout.setSpacing(6)
        explore_layout.addLayout(self.plan_analyses_layout)

        lbl_c = QLabel("自由探索图表（一图一文件，按需勾选）")
        lbl_c.setObjectName("sectionSubTitle")
        explore_layout.addWidget(lbl_c)
        self.plan_charts_layout = QVBoxLayout()
        self.plan_charts_layout.setSpacing(6)
        explore_layout.addLayout(self.plan_charts_layout)
        explore_layout.addStretch(1)

        explore_scroll.setWidget(explore_inner)
        explore_outer.addWidget(explore_scroll, 1)

        self.run_plan_button = QPushButton("执行所选方案")
        self.run_plan_button.setObjectName("primaryButton")
        self.run_plan_button.setMinimumHeight(40)
        self.run_plan_button.setEnabled(False)
        self.run_plan_button.clicked.connect(self.start_smart_plan)
        explore_outer.addWidget(self.run_plan_button)

        self.mode_tabs.addTab(explore_tab, "智能探索")

        # ---------- Tab 1: 经典单方法（纵向可滚，防多参数挤压） ----------
        classic_tab = QWidget()
        classic_outer = QVBoxLayout(classic_tab)
        classic_outer.setContentsMargins(4, 8, 4, 6)
        classic_outer.setSpacing(8)

        classic_scroll = QScrollArea()
        classic_scroll.setWidgetResizable(True)
        classic_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        classic_scroll.setFrameShape(QFrame.Shape.NoFrame)
        classic_inner = QWidget()
        classic_inner.setObjectName("scrollCanvas")
        classic_layout = QVBoxLayout(classic_inner)
        classic_layout.setContentsMargins(4, 4, 8, 8)
        classic_layout.setSpacing(10)

        form = QFormLayout()
        form.setVerticalSpacing(10)
        self.method_combo = QComboBox()
        self.method_combo.setMinimumHeight(34)
        self.method_combo.addItems(list(core.METHODS.keys()))
        self.method_combo.currentTextChanged.connect(self.method_changed)
        form.addRow("分析方法", self.method_combo)
        self.selector_form = QFormLayout()
        self.selector_form.setVerticalSpacing(8)
        form.addRow(self.selector_form)
        self.params_container = QWidget()
        self.params_form = QFormLayout(self.params_container)
        self.params_form.setContentsMargins(0, 0, 0, 0)
        self.params_form.setVerticalSpacing(8)
        form.addRow(self.params_container)
        self.alpha_edit = QLineEdit("0.05")
        self.alpha_edit.setMinimumHeight(32)
        self.alpha_edit.setMaximumWidth(110)
        self.alpha_edit.textChanged.connect(self._configuration_changed)
        form.addRow("显著性水平 α", self.alpha_edit)
        classic_layout.addLayout(form)
        self.method_hint = QLabel()
        self.method_hint.setObjectName("muted")
        self.method_hint.setWordWrap(True)
        classic_layout.addWidget(self.method_hint)
        self.show_minitab = QCheckBox("显示 Minitab 窗口（调试）")
        self.show_minitab.toggled.connect(self._configuration_changed)
        classic_layout.addWidget(self.show_minitab)
        classic_layout.addStretch(1)

        classic_scroll.setWidget(classic_inner)
        classic_outer.addWidget(classic_scroll, 1)

        self.run_button = QPushButton("运行分析")
        self.run_button.setObjectName("primaryButton")
        self.run_button.setMinimumHeight(40)
        self.run_button.setEnabled(False)
        self.run_button.clicked.connect(self.start_analysis)
        classic_outer.addWidget(self.run_button)
        self.validation_label = QLabel("请先导入数据文件，再配置分析方案。")
        self.validation_label.setObjectName("validationHint")
        self.validation_label.setWordWrap(True)
        classic_outer.addWidget(self.validation_label)

        self.mode_tabs.addTab(classic_tab, "经典单方法")
        plan_layout.addWidget(self.mode_tabs, 1)

        utility = QHBoxLayout()
        self.open_report_button = QPushButton("打开报告目录")
        self.open_report_button.setEnabled(False)
        self.open_report_button.clicked.connect(self.open_report_dir)
        self.export_button = QPushButton("导出报告")
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self.export_all)
        utility.addWidget(self.open_report_button)
        utility.addWidget(self.export_button)
        plan_layout.addLayout(utility)
        self.task_progress = QProgressBar()
        self.task_progress.setRange(0, 100)
        self.task_progress.setValue(0)
        self.task_progress.setTextVisible(False)
        self.task_progress.setVisible(False)
        plan_layout.addWidget(self.task_progress)
        self.task_state_label = QLabel("就绪")
        self.task_state_label.setObjectName("muted")
        plan_layout.addWidget(self.task_state_label)
        split.addWidget(plan)

        right = QSplitter(Qt.Orientation.Vertical)
        preview_box = QGroupBox("当前范围预览与数据体检")
        preview_layout = QVBoxLayout(preview_box)
        self.preview_label = QLabel("选择文件后显示数据预览")
        self.preview_label.setObjectName("muted")
        preview_layout.addWidget(self.preview_label)
        self.profile_summary_label = QLabel("")
        self.profile_summary_label.setObjectName("sideInfo")
        self.profile_summary_label.setWordWrap(True)
        self.profile_summary_label.setVisible(False)
        preview_layout.addWidget(self.profile_summary_label)
        self.table = QTableView()
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table_model = QStandardItemModel(self)
        self.table.setModel(self.table_model)
        preview_layout.addWidget(self.table)
        right.addWidget(preview_box)

        result_box = QGroupBox("分析结果与解读")
        result_layout = QVBoxLayout(result_box)
        self.result_view = QTextBrowser()
        self.result_view.setOpenExternalLinks(True)
        self.result_view.setPlaceholderText("运行分析后，统计结果、结论和 AI 解读会显示在这里。")
        result_layout.addWidget(self.result_view)
        right.addWidget(result_box)
        right.setSizes([430, 360])
        split.addWidget(right)
        split.setSizes([195, 440, 860])
        page.addWidget(split, 1)

        self.setStyleSheet(STYLE)
        for button in self.findChildren(QPushButton):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.method_changed(self.method_combo.currentText())
        self._configuration_changed()
        self._update_stepper(0)

    def choose_output_dir(self):
        directory = QFileDialog.getExistingDirectory(
            self, "选择报告输出目录", str(self.output_root)
        )
        if not directory:
            return
        self.set_output_root(directory)

    def set_output_root(self, directory: str | Path):
        path = Path(directory).expanduser().resolve()
        self.output_root = path
        self.output_dir_label.setText(str(path))
        self.output_dir_label.setToolTip(str(path))
        self.status_label.setText(f"报告输出目录已设为：{path.name}")

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择数据文件",
            str(ROOT),
            "数据文件 (*.xlsx *.xlsm *.csv);;Excel 文件 (*.xlsx *.xlsm);;CSV 文件 (*.csv)",
        )
        if not path:
            return
        self._start_file_load(path)

    def _start_file_load(self, path: str):
        """在后台线程读取工作表列表及首个工作表，避免大文件阻塞界面。"""
        def _read_initial(file_path: str):
            sheets = core.list_sheets(file_path)
            first_df = core.read_sheet(file_path, sheets[0], header_row=1) if sheets else None
            return file_path, sheets, first_df

        self._set_busy("正在读取数据文件…")
        worker = CallableWorker(_read_initial, path)
        worker.signals.finished.connect(self._file_loaded)
        worker.signals.failed.connect(self._load_failed)
        self.active_worker = worker
        self.thread_pool.start(worker)

    def _file_loaded(self, payload):
        path, sheets, first_df = payload
        self.file_path = path
        self.file_label.setText(path)
        self.sheet = None
        self.header_row = 1
        self.header_row_spin.blockSignals(True)
        self.header_row_spin.setValue(1)
        self.header_row_spin.blockSignals(False)
        self.current_step = 0
        self.df = None
        self.scope_df = None
        self.row_filters = []
        self._clear_current_result()
        self.table_model.clear()
        self.sheet_combo.blockSignals(True)
        self.sheet_combo.clear()
        self.sheet_combo.addItems(sheets)
        self.sheet_combo.blockSignals(False)
        if sheets and first_df is not None:
            self._apply_loaded_sheet(sheets[0], first_df, header_row=1)
            self._set_idle(self.status_label.text())
        else:
            self.preview_label.setText("工作簿中没有可读取的工作表")
            self._update_stepper(0)
            self._set_idle("未找到可用工作表")

    def _on_header_row_changed(self, value: int):
        if not self.file_path or not self.sheet or value == self.header_row:
            return
        self.load_sheet_async(self.sheet, header_row=value, force=True)

    def load_sheet_async(self, sheet: str, header_row: int | None = None, force: bool = False):
        """切换工作表或表头行时在后台线程加载，避免大表冻结主线程。"""
        target_header = int(header_row if header_row is not None else self.header_row_spin.value())
        if not self.file_path or not sheet:
            return
        if not force and sheet == self.sheet and target_header == self.header_row:
            return
        self._set_busy(f"正在读取 {sheet}（表头第 {target_header} 行）…")
        worker = CallableWorker(
            lambda fp, sh, hr: (sh, hr, core.read_sheet(fp, sh, header_row=hr)),
            self.file_path,
            sheet,
            target_header,
        )
        worker.signals.finished.connect(self._sheet_loaded)
        worker.signals.failed.connect(self._load_failed)
        self.active_worker = worker
        self.thread_pool.start(worker)

    def _sheet_loaded(self, payload):
        sheet, header_row, df = payload
        self._apply_loaded_sheet(sheet, df, header_row=header_row)
        self._set_idle(self.status_label.text())

    def _load_failed(self, error: str):
        self._set_idle("读取数据失败")
        QMessageBox.critical(self, "读取失败", error)

    def load_sheet(self, sheet, header_row: int | None = None):
        """同步加载工作表（保留用于脚本与单元测试直接调用）。"""
        if not self.file_path or not sheet:
            return
        target_header = int(header_row if header_row is not None else self.header_row_spin.value())
        try:
            df = core.read_sheet(self.file_path, sheet, header_row=target_header)
        except core.AnalysisError as exc:
            QMessageBox.critical(self, "读取失败", str(exc))
            return
        self._apply_loaded_sheet(sheet, df, header_row=target_header)

    def _apply_loaded_sheet(self, sheet: str, df: pd.DataFrame, header_row: int = 1):
        changed = (self.sheet is not None and self.sheet != sheet) or (self.df is not None and self.header_row != header_row)
        if changed:
            self.row_filters = []
            self._clear_current_result()
            self.explore_target_combo.blockSignals(True)
            self.explore_target_combo.clear()
            self.explore_target_combo.blockSignals(False)
            self.explore_factors_list.blockSignals(True)
            self.explore_factors_list.clear()
            self.explore_factors_list.blockSignals(False)
            self.explore_group_combo.blockSignals(True)
            self.explore_group_combo.clear()
            self.explore_group_combo.blockSignals(False)
            self._update_stepper(1)
        self.sheet = sheet
        self.header_row = int(header_row)
        self.header_row_spin.blockSignals(True)
        self.header_row_spin.setValue(self.header_row)
        self.header_row_spin.blockSignals(False)
        self.header_row_spin.setEnabled(True)
        self.df = df
        self.scope_df = core.apply_row_filters(df, self.row_filters)
        self.scope_button.setEnabled(True)
        self.doe_analysis_button.setEnabled(True)
        self.update_scope_view()
        self.method_changed(self.method_combo.currentText())
        self._configuration_changed()
        self._update_stepper(max(self.current_step, 2))
        self.side_scope_label.setText(f"{len(df):,} 行 · {len(df.columns)} 列（表头第 {self.header_row} 行）")
        suggested = core.suggest_header_row(df, current_header_row=self.header_row)
        if suggested is not None:
            self.status_label.setText(
                f"提示：第 {self.header_row} 行可能是大标题，可将「表头行」调为第 {suggested} 行"
            )
            self.preview_label.setText(
                self.preview_label.text()
                + f"　|　提示：检测到大量 Unnamed 列，建议将表头行改为第 {suggested} 行"
            )
        else:
            self.status_label.setText(f"数据已加载 · {len(df):,} 行 / {len(df.columns)} 列")

    def update_scope_view(self):
        if self.scope_df is None:
            return
        frame = self.scope_df.head(100)
        self.table.setUpdatesEnabled(False)
        try:
            self.table_model.clear()
            self.table_model.setHorizontalHeaderLabels([str(name) for name in frame.columns])
            self.table_model.setRowCount(len(frame))
            self.table_model.setColumnCount(len(frame.columns))
            for r, values in enumerate(frame.itertuples(index=False, name=None)):
                for c, value in enumerate(values):
                    text = "" if pd.isna(value) else str(value)
                    item = QStandardItem(text)
                    item.setEditable(False)
                    self.table_model.setItem(r, c, item)
        finally:
            self.table.setUpdatesEnabled(True)
        self.preview_label.setText(
            f"显示前 {len(frame):,} 行 · 当前范围 {len(self.scope_df):,} / {len(self.df):,} 行"
        )
        self.scope_summary.setText(
            f"已筛选 {len(self.scope_df):,}/{len(self.df):,} 行" if self.row_filters else f"全表 · {len(self.df):,} 行"
        )
        self.populate_selectors()
        self.populate_explore_panel()
        self._refresh_stepper()

    # ------------------------------------------------------------------
    # 智能探索模式：全表体检 → 意图/变量驱动规划 → 自由勾选执行
    # ------------------------------------------------------------------
    def _clear_layout_widgets(self, layout: QVBoxLayout) -> None:
        while layout.count():
            child = layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.deleteLater()

    def _current_alpha(self) -> float:
        try:
            val = float(self.alpha_edit.text())
            if 0 < val < 1:
                return val
        except (AttributeError, ValueError):
            pass
        return 0.05

    def populate_explore_panel(self):
        if self.scope_df is None or self.scope_df.empty:
            self.column_profiles = []
            self.profile_summary_label.setVisible(False)
            self.plan_button.setEnabled(False)
            self.run_plan_button.setEnabled(False)
            self.select_num_factors_btn.setEnabled(False)
            self.select_all_factors_btn.setEnabled(False)
            self.clear_factors_btn.setEnabled(False)
            self.factors_count_label.setText("已选 0 列")
            return

        self.column_profiles = planner.profile_dataframe(self.scope_df, alpha=self._current_alpha())
        num_cols = [p for p in self.column_profiles if p["kind"] == "numeric"]
        cat_cols = [p for p in self.column_profiles if p["kind"] == "category"]
        skew_cnt = sum(1 for p in num_cols if p["looks_normal"] is False)
        out_cnt = sum(int(p["outlier_count"]) for p in num_cols)
        miss_cnt = sum(int(p["missing"]) for p in self.column_profiles)
        total_cells = max(1, len(self.scope_df) * max(1, len(self.column_profiles)))
        summary = (
            f"全表体检：{len(num_cols)} 数值列"
            + (f"（{skew_cnt} 列偏态/非正态）" if skew_cnt else "")
            + f" · {len(cat_cols)} 分类列"
            + (f" · 共 {out_cnt} 处潜在离群" if out_cnt else "")
            + (f" · 缺失率 {miss_cnt / total_cells * 100:.1f}%" if miss_cnt else " · 无缺失值")
        )
        self.profile_summary_label.setText(summary)
        self.profile_summary_label.setVisible(True)
        self.plan_button.setEnabled(True)
        self.select_num_factors_btn.setEnabled(True)
        self.select_all_factors_btn.setEnabled(True)
        self.clear_factors_btn.setEnabled(True)

        self._updating_explore = True
        try:
            prev_target = self.explore_target_combo.currentData()
            prev_group = self.explore_group_combo.currentData()
            prev_factors = {
                self.explore_factors_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.explore_factors_list.count())
                if self.explore_factors_list.item(i).isSelected()
            }

            self.explore_target_combo.clear()
            target_candidates = [p for p in self.column_profiles if p["is_numeric"]]
            for p in target_candidates:
                disp = clean_label(p["name"]) or p["name"]
                self.explore_target_combo.addItem(
                    f"{p['index'] + 1} · {disp}（{p['summary_tag']}）", p["index"]
                )
            # 优先非 ID 数值列作为默认目标 Y
            if prev_target is not None:
                pos = self.explore_target_combo.findData(prev_target)
                if pos >= 0:
                    self.explore_target_combo.setCurrentIndex(pos)
            else:
                non_id = next((p["index"] for p in target_candidates if not p["is_id_like"]), None)
                if non_id is not None:
                    pos = self.explore_target_combo.findData(non_id)
                    if pos >= 0:
                        self.explore_target_combo.setCurrentIndex(pos)

            self.explore_factors_list.clear()
            for p in self.column_profiles:
                disp = clean_label(p["name"]) or p["name"]
                item = QListWidgetItem(f"{p['index'] + 1} · {disp}（{p['summary_tag']}）")
                item.setData(Qt.ItemDataRole.UserRole, p["index"])
                self.explore_factors_list.addItem(item)
                if p["index"] in prev_factors:
                    item.setSelected(True)

            self.explore_group_combo.clear()
            self.explore_group_combo.addItem("（不分组）", None)
            for p in cat_cols:
                disp = clean_label(p["name"]) or p["name"]
                self.explore_group_combo.addItem(
                    f"{p['index'] + 1} · {disp}（{p['summary_tag']}）", p["index"]
                )
            if prev_group is not None:
                pos = self.explore_group_combo.findData(prev_group)
                if pos >= 0:
                    self.explore_group_combo.setCurrentIndex(pos)
        finally:
            self._updating_explore = False

        self._update_factors_count_label()
        self.refresh_smart_plan()

    def _update_factors_count_label(self):
        target_col = self.explore_target_combo.currentData()
        count = sum(
            1
            for i in range(self.explore_factors_list.count())
            if self.explore_factors_list.item(i).isSelected()
            and self.explore_factors_list.item(i).data(Qt.ItemDataRole.UserRole) != target_col
        )
        self.factors_count_label.setText(f"已选 {count} 列")

    def select_numeric_factors(self):
        """一键选中全部非序号、非常数数值列（自动排除当前目标 Y）。"""
        if not self.column_profiles:
            return
        target_col = self.explore_target_combo.currentData()
        wanted = {
            p["index"]
            for p in self.column_profiles
            if p["kind"] == "numeric" and p["n_unique"] >= 2 and p["index"] != target_col
        }
        self._apply_factor_selection(wanted)

    def select_all_factors(self):
        """一键选中全部非序号、非常数候选列（数值与分类，自动排除当前目标 Y）。"""
        if not self.column_profiles:
            return
        target_col = self.explore_target_combo.currentData()
        wanted = {
            p["index"]
            for p in self.column_profiles
            if p["kind"] in ("numeric", "category") and p["n_unique"] >= 2 and p["index"] != target_col
        }
        self._apply_factor_selection(wanted)

    def clear_selected_factors(self):
        """清空所有已勾选的候选因子。"""
        self._apply_factor_selection(set())

    def _apply_factor_selection(self, wanted_indices: set[int]):
        self._updating_explore = True
        try:
            for i in range(self.explore_factors_list.count()):
                item = self.explore_factors_list.item(i)
                item.setSelected(item.data(Qt.ItemDataRole.UserRole) in wanted_indices)
        finally:
            self._updating_explore = False
        self._update_factors_count_label()
        self.refresh_smart_plan()

    def _read_explore_specs(self) -> dict[str, float | None]:
        specs: dict[str, float | None] = {}
        for key, field in (
            ("lsl", self.spec_lsl),
            ("usl", self.spec_usl),
            ("target", self.spec_target),
            ("subgroup", self.spec_subgroup),
        ):
            text = field.text().strip()
            if text:
                try:
                    specs[key] = float(text)
                except ValueError:
                    pass
        return specs

    def _on_explore_vars_changed(self, *_args):
        if self._updating_explore:
            return
        self._update_factors_count_label()
        self.refresh_smart_plan()

    def apply_intent_plan(self):
        """解析自然语言意图，自动勾选目标 Y / 因子 X / 分组 / 规格限并刷新推荐清单。"""
        if self.scope_df is None or self.scope_df.empty:
            return
        intent = self.intent_edit.text().strip()
        if not intent:
            self.refresh_smart_plan()
            return

        plan = planner.recommend_plan(
            self.scope_df,
            intent_text=intent,
            specs=self._read_explore_specs(),
            alpha=self._current_alpha(),
            profiles=self.column_profiles,
        )
        self._updating_explore = True
        try:
            if plan["target_col"] is not None:
                pos = self.explore_target_combo.findData(plan["target_col"])
                if pos >= 0:
                    self.explore_target_combo.setCurrentIndex(pos)
            selected_factors = set(plan["factor_cols"])
            for i in range(self.explore_factors_list.count()):
                item = self.explore_factors_list.item(i)
                item.setSelected(item.data(Qt.ItemDataRole.UserRole) in selected_factors)
            pos_g = self.explore_group_combo.findData(plan["group_col"])
            self.explore_group_combo.setCurrentIndex(pos_g if pos_g >= 0 else 0)
            for key, field in (
                ("lsl", self.spec_lsl),
                ("usl", self.spec_usl),
                ("target", self.spec_target),
                ("subgroup", self.spec_subgroup),
            ):
                val = plan["specs"].get(key)
                if val is not None:
                    field.setText(f"{val:g}")
        finally:
            self._updating_explore = False

        self._update_factors_count_label()
        self._render_smart_plan(plan)
        self.status_label.setText("已根据意图生成推荐方案，可勾选微调后执行")

    def refresh_smart_plan(self):
        if self.scope_df is None or self.scope_df.empty:
            return
        target_col = self.explore_target_combo.currentData()
        factor_cols = [
            self.explore_factors_list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.explore_factors_list.count())
            if self.explore_factors_list.item(i).isSelected()
        ]
        group_col = self.explore_group_combo.currentData()
        plan = planner.recommend_plan(
            self.scope_df,
            target_col=target_col,
            factor_cols=factor_cols,
            group_col=group_col,
            intent_text=self.intent_edit.text().strip(),
            specs=self._read_explore_specs(),
            alpha=self._current_alpha(),
            profiles=self.column_profiles,
        )
        self._render_smart_plan(plan)

    def _render_smart_plan(self, plan: dict):
        self.current_plan = plan
        self._clear_layout_widgets(self.plan_analyses_layout)
        self._clear_layout_widgets(self.plan_charts_layout)
        self.plan_analysis_checks = []
        self.plan_chart_checks = []

        reasons = plan.get("reasons") or []
        self.plan_reason_label.setText("\n".join(f"• {r}" for r in reasons) if reasons else "自由勾选下方分析与图表后执行。")

        for item in plan.get("analyses") or []:
            tag = "Minitab" if item.get("engine") == "minitab" else "Python"
            box = QCheckBox(f"{item['label']}  [{tag}]")
            box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            box.setMinimumHeight(24)
            box.setChecked(bool(item.get("recommended")))
            tip = f"{item['label']} [{tag}]" + (f"\n{item['reason']}" if item.get("reason") else "")
            box.setToolTip(tip)
            box.toggled.connect(self._update_plan_run_state)
            self.plan_analyses_layout.addWidget(box)
            self.plan_analysis_checks.append((box, item))

        for item in plan.get("charts") or []:
            box = QCheckBox(item["label"])
            box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            box.setMinimumHeight(24)
            box.setChecked(bool(item.get("recommended")))
            tip = item["label"] + (f"\n{item['reason']}" if item.get("reason") else "")
            box.setToolTip(tip)
            box.toggled.connect(self._update_plan_run_state)
            self.plan_charts_layout.addWidget(box)
            self.plan_chart_checks.append((box, item))

        self._update_plan_run_state()

    def _selected_plan_items(self) -> tuple[list[dict], list[dict]]:
        analyses = [spec for box, spec in self.plan_analysis_checks if box.isChecked()]
        charts = [spec for box, spec in self.plan_chart_checks if box.isChecked()]
        return analyses, charts

    def _update_plan_run_state(self, *_args):
        analyses, charts = self._selected_plan_items()
        ready = self.df is not None and (bool(analyses) or bool(charts))
        if self.active_worker is None:
            self.run_plan_button.setEnabled(ready)
        if ready:
            self.run_plan_button.setText(f"执行所选方案（{len(analyses)} 分析 · {len(charts)} 图表）")
        else:
            self.run_plan_button.setText("执行所选方案")
        self._refresh_stepper()

    def start_smart_plan(self):
        if self.df is None:
            QMessageBox.warning(self, "缺少数据", "请先选择数据文件。")
            return
        analyses, charts = self._selected_plan_items()
        if not analyses and not charts:
            QMessageBox.warning(self, "未选择项目", "请至少勾选一项分析或一张图表。")
            return
        alpha = self._current_alpha()
        target_col = self.explore_target_combo.currentData()

        self._set_busy(f"正在执行方案（{len(analyses)} 项分析 · {len(charts)} 张图表）…")
        worker = CallableWorker(
            explorer.execute_plan,
            self.df,
            selected_analyses=analyses,
            selected_charts=charts,
            target_col=target_col,
            file=self.file_path or "",
            sheet=self.sheet or "",
            alpha=alpha,
            row_filters=list(self.row_filters),
            out_root=self.output_root,
            visible=self.show_minitab.isChecked(),
            intent_text=self.intent_edit.text().strip(),
        )
        worker.signals.finished.connect(self.analysis_finished)
        worker.signals.failed.connect(self.analysis_failed)
        self.active_worker = worker
        self.thread_pool.start(worker)

    def open_scope(self):
        if self.df is None:
            self.status_label.setText("请先选择 Excel 文件")
            return
        dialog = ScopeDialog(self.df, self.row_filters, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            filters_changed = dialog.filters != self.row_filters
            self.row_filters = dialog.filters
            self.scope_df = core.apply_row_filters(self.df, self.row_filters)
            if filters_changed:
                self._clear_current_result()
            self.update_scope_view()
            self.side_scope_label.setText(
                f"范围：{len(self.scope_df):,} / {len(self.df):,} 行"
            )
            self._update_stepper(3)

    def method_changed(self, label):
        method_was_selected = self.sender() is self.method_combo
        if self.last_result_kind == "analysis":
            self._invalidate_analysis_result()
        while self.selector_form.rowCount():
            self.selector_form.removeRow(0)
        self.column_selectors = []
        self.factor_list = None
        self.response_combo = None
        spec = core.get_method(label)
        self.method_hint.setText(
            f"{spec.description}\n引擎：{spec.engine} · 需要 {spec.column_requirement()} 列"
        )
        if spec.n_columns is None:
            self.factor_list = QListWidget()
            self.factor_list.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
            self.factor_list.setMinimumHeight(110)
            self.factor_list.setMaximumHeight(150)
            self.response_combo = QComboBox()
            self.response_combo.setMinimumHeight(34)
            self.response_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.response_combo.setMinimumContentsLength(14)
            self.selector_form.addRow("因子列（多选）", self.factor_list)
            self.selector_form.addRow("响应变量", self.response_combo)
            self.populate_selectors()
            self.factor_list.itemSelectionChanged.connect(self._configuration_changed)
            self.response_combo.currentIndexChanged.connect(self._configuration_changed)
        else:
            for index in range(spec.n_columns):
                combo = QComboBox()
                combo.setMinimumHeight(34)
                combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                combo.setMinimumContentsLength(14)
                self.column_selectors.append(combo)
                role = spec.column_roles[index] if index < len(spec.column_roles) else f"分析列 {index + 1}"
                self.selector_form.addRow(role, combo)
            self.populate_selectors()
            for combo in self.column_selectors:
                combo.currentIndexChanged.connect(self._configuration_changed)

        while self.params_form.rowCount():
            self.params_form.removeRow(0)
        self.param_inputs = {}
        for key, default, param_label in spec.params:
            field = QLineEdit()
            field.setMinimumHeight(32)
            if default is None:
                field.setPlaceholderText("必填，输入数字")
            elif isinstance(default, float) and math.isnan(default):
                field.setPlaceholderText("可选，留空不使用")
            else:
                field.setText(f"{default:g}")
                field.setPlaceholderText(f"默认 {default:g}")
            field.textChanged.connect(self._configuration_changed)
            self.params_form.addRow(param_label, field)
            self.param_inputs[key] = (field, param_label, default)
        self.params_container.setVisible(bool(spec.params))
        if self.df is not None and method_was_selected:
            self.current_step = max(self.current_step, 3)
        self._configuration_changed()

    def populate_selectors(self):
        if self.df is None:
            return
        scope = self.scope_df if self.scope_df is not None else self.df
        spec = core.get_method(self.method_combo.currentText())

        col_meta: list[tuple[str, bool]] = []
        for i, name in enumerate(self.df.columns):
            series = scope.iloc[:, i]
            non_null = int(series.notna().sum())
            numeric_valid = int(pd.to_numeric(series, errors="coerce").notna().sum())
            is_numeric = numeric_valid > 0 and (non_null == 0 or numeric_valid >= non_null * 0.5)
            if is_numeric:
                label = f"{i + 1} · {name}（数值，{numeric_valid:,} 行）"
            else:
                n_unique = int(series.dropna().nunique())
                label = f"{i + 1} · {name}（分类，{n_unique} 类）"
            col_meta.append((label, is_numeric))

        labels = [item[0] for item in col_meta]
        if spec.n_columns is None:
            self.factor_list.clear()
            self.response_combo.clear()
            for index, (label, is_numeric) in enumerate(col_meta):
                if not is_numeric:
                    continue
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, index)
                self.factor_list.addItem(item)
                self.response_combo.addItem(label, index)
            detected = doe_analysis.detect_doe_columns(scope)
            candidates = set(detected.get("factor_candidates") or [])
            for i in range(self.factor_list.count()):
                item = self.factor_list.item(i)
                name = str(self.df.columns[item.data(Qt.ItemDataRole.UserRole)])
                if name in candidates:
                    item.setSelected(True)
            response_name = detected.get("response")
            if response_name is not None:
                index = next(
                    (
                        i
                        for i in range(self.response_combo.count())
                        if str(self.df.columns[self.response_combo.itemData(i)]) == response_name
                    ),
                    -1,
                )
                if index >= 0:
                    self.response_combo.setCurrentIndex(index)
        else:
            used_columns: set[int] = set()
            kinds = spec.column_kinds or ("numeric",) * len(self.column_selectors)
            for slot, combo in enumerate(self.column_selectors):
                expected_kind = kinds[slot] if slot < len(kinds) else "numeric"
                current = combo.currentData()
                combo.blockSignals(True)
                combo.clear()
                combo.addItems(labels)
                for i, _label in enumerate(labels):
                    combo.setItemData(i, i, Qt.ItemDataRole.UserRole)
                if current is not None and 0 <= current < combo.count() and current not in used_columns:
                    selected = current
                else:
                    # 优先匹配与角色类型（numeric / category）一致的未使用列
                    want_numeric = expected_kind != "category"
                    preferred = next(
                        (
                            i
                            for i in range(combo.count())
                            if i not in used_columns and col_meta[i][1] == want_numeric
                        ),
                        None,
                    )
                    if preferred is None:
                        preferred = next((i for i in range(combo.count()) if i not in used_columns), 0)
                    selected = preferred
                if combo.count():
                    combo.setCurrentIndex(selected)
                    used_columns.add(selected)
                combo.blockSignals(False)

    def _refresh_validation_state(self):
        if hasattr(self, "run_button") and self.active_worker is None:
            reason = self._analysis_block_reason()
            self.run_button.setEnabled(not reason)
            self.validation_label.setText(
                "分析方案已就绪，可以运行。" if not reason else reason
            )
            self.validation_label.setProperty(
                "validationState", "ready" if not reason else "blocked"
            )
            self.validation_label.style().unpolish(self.validation_label)
            self.validation_label.style().polish(self.validation_label)

    def _configuration_changed(self, *_args):
        if self.last_result_kind == "analysis":
            self._invalidate_analysis_result()
        self._refresh_validation_state()
        self._refresh_stepper()

    def _clear_current_result(self):
        self.last_result = None
        self.last_result_kind = None
        self.result_view.clear()
        self.open_report_button.setEnabled(False)
        self.export_button.setEnabled(False)

    def _invalidate_analysis_result(self):
        self._clear_current_result()
        self.status_label.setText("分析设置已更改，请重新运行分析")
        self.task_state_label.setText("当前结果已清除 · 请重新运行分析")
        self._update_stepper(3 if self.current_step == 4 else self.current_step)

    def _analysis_block_reason(self):
        if self.df is None:
            return "请先导入 Excel 数据。"
        spec = core.get_method(self.method_combo.currentText())
        if spec.n_columns is None:
            factors = [
                self.factor_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.factor_list.count())
                if self.factor_list.item(i).isSelected()
            ]
            response = self.response_combo.currentData()
            if len(factors) < 2:
                return "至少选择 2 个数值因子列。"
            if response is None:
                return "请选择响应变量。"
            if response in factors:
                return "响应变量不能同时作为因子列。"
        else:
            if len(self.df.columns) < spec.n_columns:
                return f"{spec.label}至少需要 {spec.n_columns} 列数据。"
            columns = [combo.currentData() for combo in self.column_selectors]
            if any(column is None for column in columns):
                return "请为每个分析角色选择数据列。"
            if len(set(columns)) != len(columns):
                return "分析角色需要选择不同的数据列。"
        try:
            alpha = float(self.alpha_edit.text())
        except (AttributeError, ValueError):
            return "显著性水平 α 需要是 0 到 1 之间的数字。"
        if not 0 < alpha < 1:
            return "显著性水平 α 需要大于 0 且小于 1。"
        for _key, (field, param_label, default) in self.param_inputs.items():
            text = field.text().strip()
            if not text:
                if default is None:
                    return f"请填写必填参数：{param_label}。"
                continue
            try:
                float(text)
            except ValueError:
                return f"参数「{param_label}」的值需要是数字。"
        return ""

    def _analysis_configuration_is_valid(self):
        return not self._analysis_block_reason()

    def _completed_step_count(self):
        if self.df is None:
            return 4 if self.last_result is not None else 0
        if self.last_result is not None:
            return 4
        if self._analysis_configuration_is_valid():
            return 3
        return 2

    def _refresh_stepper(self):
        self._update_stepper(self.current_step)

    def start_analysis(self):
        if not self.file_path or not self.sheet:
            QMessageBox.warning(self, "缺少数据", "请先选择 Excel 文件和工作表。")
            return
        try:
            alpha = float(self.alpha_edit.text())
            if not 0 < alpha < 1:
                raise ValueError
            spec = core.get_method(self.method_combo.currentText())
            if spec.n_columns is None:
                factors = [self.factor_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.factor_list.count()) if self.factor_list.item(i).isSelected()]
                response = self.response_combo.currentData()
                if len(factors) < 2 or response is None or response in factors:
                    raise ValueError("DOE 分析需要至少 2 个因子，且响应列不能同时作为因子。")
                columns = factors + [response]
            else:
                columns = [combo.currentData() for combo in self.column_selectors]
                if len(set(columns)) != len(columns):
                    raise ValueError("所选变量列不能重复。")
            params = {}
            for key, (field, param_label, default) in self.param_inputs.items():
                text = field.text().strip()
                if not text:
                    if default is None:
                        raise ValueError(f"缺少必需参数：{param_label}")
                    continue
                try:
                    params[key] = float(text)
                except ValueError as exc:
                    raise ValueError(f"参数「{param_label}」的值必须是数字") from exc
        except ValueError as exc:
            QMessageBox.warning(self, "分析设置有误", str(exc) or "显著性水平 α 必须在 0 和 1 之间。")
            return

        self.run_button.setEnabled(False)
        self._set_busy("正在分析数据…")
        worker = AnalysisWorker({
            "file": self.file_path,
            "sheet": self.sheet,
            "columns": columns,
            "method": spec.label,
            "alpha": alpha,
            "out_root": str(self.output_root),
            "visible": self.show_minitab.isChecked(),
            "params": params,
            "row_filters": list(self.row_filters),
            "dataframe": self.df,
            "header_row": self.header_row,
        })
        worker.signals.finished.connect(self.analysis_finished)
        worker.signals.failed.connect(self.analysis_failed)
        self.active_worker = worker
        self.thread_pool.start(worker)

    def _render_result_html(self, result: dict) -> str:
        """把统计结果、明细表、结论、AI 解读与图表渲染为 QTextBrowser HTML。"""
        style = (
            "<style>"
            "body { font-family: 'Microsoft YaHei UI'; color: #1E293B; line-height: 1.5; }"
            "h2 { color: #14263D; margin-bottom: 6px; }"
            "h3 { color: #19344F; margin-top: 14px; margin-bottom: 6px; }"
            "table { border-collapse: collapse; width: 100%; margin: 6px 0 12px 0; }"
            "th, td { border: 1px solid #D8E1EC; padding: 5px 8px; text-align: left; }"
            "th { background: #F1F5F9; color: #19344F; font-weight: 700; }"
            ".chart-wrap { margin: 8px 0 12px 0; }"
            "</style>"
        )
        metrics_rows = "".join(
            f"<tr><th>{html.escape(str(name))}</th>"
            f"<td>{html.escape(format_metric_value(value))}</td></tr>"
            for name, value in (result.get("metrics") or {}).items()
        )
        filters = result.get("input", {}).get("row_filters") or []
        filter_line = ""
        if filters:
            rendered_filters = []
            for rule in filters:
                column = rule.get("column_name") or f"第{int(rule.get('column', 0)) + 1}列"
                value = rule.get("value", "")
                rendered_filters.append(
                    f"{column} {rule.get('operator', '')} {value}".strip()
                )
            filter_line = (
                "<p><b>筛选范围：</b>"
                + html.escape("；".join(rendered_filters))
                + "</p>"
            )

        tables_html = []
        for table in result.get("tables") or []:
            columns = table.get("columns") or []
            rows = table.get("rows") or []
            if not columns:
                continue
            title = html.escape(str(table.get("title") or "详细结果"))
            header = "".join(f"<th>{html.escape(str(col))}</th>" for col in columns)
            body_rows = []
            for row in rows:
                cells = "".join(
                    "<td>"
                    + html.escape(
                        "—" if val is None or val == "" else format_metric_value(val)
                    )
                    + "</td>"
                    for val in row
                )
                body_rows.append(f"<tr>{cells}</tr>")
            tables_html.append(
                f"<h3>{title}</h3><table><tr>{header}</tr>{''.join(body_rows)}</table>"
            )

        interpretation = format_interpretation_text(result.get("interpretation") or {})
        max_img_width = max(480, self.result_view.viewport().width() - 48)
        charts_html = []
        for chart_path in result.get("charts") or []:
            path = Path(chart_path)
            if not path.is_file():
                continue
            img_size = QImageReader(str(path)).size()
            width = min(img_size.width(), max_img_width) if img_size.isValid() and img_size.width() > 0 else max_img_width
            url = html.escape(path.resolve().as_uri())
            caption = html.escape(_chart_label(path))
            charts_html.append(
                f'<div class="chart-wrap"><p><b>{caption}</b></p>'
                f'<img src="{url}" width="{width}" alt="{caption}"></div>'
            )

        return (
            style
            + "<h2>" + html.escape(result.get("method", "分析结果")) + "</h2>"
            + f"<p><b>样本量：</b>{result.get('input', {}).get('n', '—')}　"
            + f"<b>耗时：</b>{result.get('duration_sec', '—')} 秒</p>"
            + filter_line
            + (f"<table>{metrics_rows}</table>" if metrics_rows else "")
            + "".join(tables_html)
            + "<h3>结论</h3><p>" + html.escape(result.get("conclusion", "")).replace("\n", "<br>") + "</p>"
            + (
                "<h3>AI 解读与建议</h3><p>"
                + html.escape(interpretation).replace("\n", "<br>")
                + "</p>"
                if interpretation
                else ""
            )
            + (f"<h3>图表</h3>{''.join(charts_html)}" if charts_html else "")
        )

    def analysis_finished(self, result):
        self.last_result = result
        self.last_result_kind = "analysis"
        self.run_button.setEnabled(True)
        self._set_idle(f"分析完成 · n={result.get('input', {}).get('n', '—')}")
        self.result_view.setHtml(self._render_result_html(result))
        self.open_report_button.setEnabled(True)
        self.export_button.setEnabled(True)
        self._update_stepper(4)

    def analysis_failed(self, error):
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

    def _render_doe_html(self, result: dict) -> str:
        style = (
            "<style>"
            "body { font-family: 'Microsoft YaHei UI'; color: #1E293B; line-height: 1.5; }"
            "h2 { color: #14263D; margin-bottom: 6px; }"
            "table { border-collapse: collapse; width: 100%; margin: 6px 0 12px 0; }"
            "th, td { border: 1px solid #D8E1EC; padding: 5px 8px; text-align: left; }"
            "th { background: #F1F5F9; color: #19344F; font-weight: 700; }"
            "</style>"
        )
        return (
            style
            + "<h2>DOE 设计已生成</h2>"
            + "<table>"
            + "".join(
                f"<tr><th>{html.escape(str(key))}</th><td>{html.escape(str(value))}</td></tr>"
                for key, value in (result.get("summary") or {}).items()
            )
            + "</table><p><b>因子：</b>"
            + html.escape("、".join(result.get("factor_names") or []))
            + "</p><p><b>运行表：</b>"
            + html.escape(str(result.get("xlsx_path", "")))
            + "</p><p><b>设计说明：</b>"
            + html.escape(str(result.get("report_md", "")))
            + "</p>"
        )

    def design_finished(self, result):
        self.last_result = result
        self.last_result_kind = "doe"
        self._set_idle("DOE 设计已生成")
        self.result_view.setHtml(self._render_doe_html(result))
        self.open_report_button.setEnabled(True)
        self.export_button.setEnabled(True)
        self._update_stepper(4)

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
            QMessageBox.critical(self, "加载历史报告失败", str(exc))
            return
        self.last_result = result
        if isinstance(result.get("metrics"), dict):
            self.last_result_kind = "history"
            self.result_view.setHtml(self._render_result_html(result))
        else:
            self.last_result_kind = "doe"
            self.result_view.setHtml(self._render_doe_html(result))
        self.open_report_button.setEnabled(True)
        self.export_button.setEnabled(True)
        label = result.get("method") or Path(run_dir).name
        self.status_label.setText(f"已加载历史报告 · {label}")
        self.task_state_label.setText(f"历史记录：{Path(run_dir).name}")
        self._update_stepper(4)

    def operation_failed(self, error):
        self._set_idle("任务失败，可调整参数后重试")
        QMessageBox.critical(self, "操作失败", error)

    def export_finished(self, paths):
        self._set_idle("报告导出完成")
        QMessageBox.information(self, "导出完成", "\n".join(paths.values()))

    def export_failed(self, error):
        self._set_idle("报告导出失败")
        QMessageBox.critical(self, "导出失败", error)

    def select_doe_analysis(self):
        if self.df is None:
            self.status_label.setText("请先选择数据文件")
            return
        self.mode_tabs.setCurrentIndex(1)
        self.method_combo.setCurrentText("DOE 试验分析")
        self._focus_analysis()

    def _set_busy(self, message):
        self._hide_progress_timer.stop()
        self.status_label.setText(message)
        self.task_state_label.setText(message)
        self.task_progress.setRange(0, 0)
        self.task_progress.setVisible(True)
        self.run_button.setEnabled(False)
        self.run_plan_button.setEnabled(False)
        self.plan_button.setEnabled(False)
        self.design_button.setEnabled(False)
        self.export_button.setEnabled(False)
        self.browse_button.setEnabled(False)
        self.choose_output_button.setEnabled(False)
        self.sheet_combo.setEnabled(False)
        self.header_row_spin.setEnabled(False)
        self.scope_button.setEnabled(False)
        self.doe_analysis_button.setEnabled(False)
        self.history_button.setEnabled(False)
        self.open_report_button.setEnabled(False)
        self._set_configuration_enabled(False)
        for button in self._step_buttons:
            button.setEnabled(False)

    def _set_idle(self, message):
        self.status_label.setText(message)
        self.task_state_label.setText(message)
        self.task_progress.setRange(0, 100)
        self.task_progress.setValue(100)
        self.task_progress.setVisible(True)
        self.run_button.setEnabled(self._analysis_configuration_is_valid())
        self.plan_button.setEnabled(self.df is not None)
        self.design_button.setEnabled(True)
        self.export_button.setEnabled(self.last_result is not None)
        self.browse_button.setEnabled(True)
        self.choose_output_button.setEnabled(True)
        self.sheet_combo.setEnabled(self.sheet_combo.count() > 0)
        self.header_row_spin.setEnabled(self.df is not None)
        self.scope_button.setEnabled(self.df is not None)
        self.doe_analysis_button.setEnabled(self.df is not None)
        self.history_button.setEnabled(True)
        self.open_report_button.setEnabled(
            bool(self.last_result and self.last_result.get("run_dir"))
        )
        self._set_configuration_enabled(True)
        for button in self._step_buttons:
            button.setEnabled(True)
        self.active_worker = None
        self._refresh_validation_state()
        self._update_plan_run_state()
        self._refresh_stepper()
        self._hide_progress_timer.start()

    def _hide_finished_progress(self):
        if self.active_worker is None:
            self.task_progress.setVisible(False)

    def _set_configuration_enabled(self, enabled):
        self.method_combo.setEnabled(enabled)
        self.alpha_edit.setEnabled(enabled)
        self.show_minitab.setEnabled(enabled)
        self.intent_edit.setEnabled(enabled)
        self.explore_target_combo.setEnabled(enabled)
        self.explore_factors_list.setEnabled(enabled)
        self.explore_group_combo.setEnabled(enabled)
        for field in (self.spec_lsl, self.spec_usl, self.spec_target, self.spec_subgroup):
            field.setEnabled(enabled)
        for box, _spec in self.plan_analysis_checks:
            box.setEnabled(enabled)
        for box, _spec in self.plan_chart_checks:
            box.setEnabled(enabled)
        for field, _label, _default in self.param_inputs.values():
            field.setEnabled(enabled)
        for combo in self.column_selectors:
            combo.setEnabled(enabled)
        if self.factor_list is not None:
            self.factor_list.setEnabled(enabled)
        if self.response_combo is not None:
            self.response_combo.setEnabled(enabled)

    def _update_stepper(self, step):
        self.current_step = max(0, min(4, int(step)))
        completed = self._completed_step_count()
        self.step_progress.setValue(completed)
        labels = ("选择数据", "定义范围", "配置分析", "查看结果")
        descriptions = (
            "选择 Excel 文件与工作表。",
            "预览数据并可选筛选本次分析范围。",
            "选择分析方法、变量角色和方法参数。",
            "查看统计结果、结论与报告导出。",
        )
        if self.current_step:
            self.step_status_label.setText(
                f"当前步骤 {self.current_step}/4 · {labels[self.current_step - 1]}\n"
                f"{descriptions[self.current_step - 1]}\n"
                f"已完成 {completed}/4 步"
            )
        else:
            self.step_status_label.setText(f"已完成 {completed}/4 步 · 选择一个步骤继续。")
        for index, button in enumerate(self._step_buttons, start=1):
            button.setChecked(index == self.current_step)
            state = "active" if index == self.current_step else "complete" if index <= completed else "upcoming"
            button.setProperty("stepState", state)
            button.style().unpolish(button)
            button.style().polish(button)

    def _navigate_step(self, step, action):
        if step > 1 and self.df is None:
            self.status_label.setText("先选择 Excel 文件，再继续设置分析")
            self._update_stepper(1)
            self.browse_button.setFocus()
            return
        if step == 4 and self.last_result is None:
            self.status_label.setText("先完成分析，分析结果会显示在这里")
            self._update_stepper(3)
            self.run_button.setFocus()
            return
        self._update_stepper(step)
        self.status_label.setText(
            ("选择 Excel 文件与工作表", "设置本次分析数据范围", "选择分析方法和变量角色", "查看分析结果与报告")[step - 1]
        )
        action()

    def _focus_data(self):
        self.browse_button.setFocus()

    def _focus_analysis(self):
        self.method_combo.setFocus()

    def _focus_results(self):
        self.result_view.setFocus()

    def closeEvent(self, event):
        if self.active_worker is not None:
            answer = QMessageBox.question(
                self,
                "任务仍在运行",
                "后台任务仍在运行，关闭窗口可能中断本次操作。确定退出吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self._hide_progress_timer.stop()
        event.accept()


STYLE = """
QMainWindow { background: #F3F6FA; color: #1E293B; font-family: 'Microsoft YaHei UI'; font-size: 10pt; }
QWidget { color: #1E293B; font-family: 'Microsoft YaHei UI'; font-size: 10pt; }
QWidget#appRoot { background: #F3F6FA; }
QFrame#header { background: #14263D; border-radius: 12px; }
QFrame#sidebar { background: #FFFFFF; border: 1px solid #D8E1EC; border-radius: 10px; }
QLabel#sideTitle { color: #19344F; font-size: 12pt; font-weight: 700; padding: 2px 4px 8px 4px; }
QLabel#sectionSubTitle { color: #19344F; font-size: 9.5pt; font-weight: 700; margin-top: 6px; }
QTabWidget::pane { border: 1px solid #D8E1EC; border-radius: 8px; background: #FFFFFF; top: -1px; }
QTabBar::tab { background: #E8EEF5; color: #31465B; padding: 7px 14px; border-top-left-radius: 7px; border-top-right-radius: 7px; margin-right: 4px; font-weight: 600; }
QTabBar::tab:selected { background: #0F766E; color: #FFFFFF; }
QScrollArea { background: #FFFFFF; }
QWidget#scrollCanvas { background: #FFFFFF; }
QLabel#sideInfo { color: #31576D; background: #EAF4F3; border: 1px solid #D7EAE7; border-radius: 7px; padding: 9px; }
QLabel#stepStatus { color: #53697D; background: #F6F9FC; border: 1px solid #E4EBF2; border-radius: 7px; padding: 9px; }
QLabel#validationHint { color: #8A5A14; background: #FFF8E8; border: 1px solid #F2DFB1; border-radius: 6px; padding: 7px 9px; }
QLabel#validationHint[validationState="ready"] { color: #176B62; background: #EAF6F3; border-color: #C8E7DE; }
QLabel#appTitle { background: transparent; color: #F8FAFC; font-size: 21pt; font-weight: 700; }
QLabel#appSubtitle { background: transparent; color: #B9C9DB; font-size: 10pt; }
QLabel#headerStatus { color: #D8E6F2; background: #203852; border: 1px solid #35516C; border-radius: 8px; padding: 8px 12px; }
QLabel#muted { color: #64748B; }
QGroupBox { background: #FFFFFF; border: 1px solid #D8E1EC; border-radius: 10px; margin-top: 12px; padding-top: 12px; font-weight: 700; color: #19344F; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 6px; }
QLineEdit, QComboBox { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; padding: 4px 8px; min-height: 24px; selection-background-color: #CDEFE8; }
QListWidget { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; padding: 4px; selection-background-color: #CDEFE8; }
QLineEdit:focus, QComboBox:focus, QListWidget:focus { border: 2px solid #2B9B91; }
QComboBox::drop-down { border: 0; width: 24px; }
QPushButton { background: #E8EEF5; color: #20364D; border: 1px solid #D4DEE9; border-radius: 7px; padding: 8px 12px; min-height: 18px; }
QPushButton:hover { background: #DDE7F1; }
QPushButton:pressed { background: #C8D8E7; padding-top: 9px; padding-bottom: 7px; }
QPushButton:focus { border: 2px solid #2B9B91; }
QPushButton:disabled { color: #93A1B0; background: #EDF1F5; }
QPushButton#stepButton { text-align: left; background: transparent; border: 1px solid transparent; color: #53697D; padding: 10px 9px; }
QPushButton#stepButton:hover { background: #F1F6FA; border-color: #E1E8EF; }
QPushButton#stepButton:checked { background: #E9F5F3; border-color: #C7E5E0; color: #0F625C; font-weight: 700; }
QPushButton#stepButton[stepState="complete"] { color: #0F766E; }
QPushButton#stepButton[stepState="upcoming"] { color: #8291A1; }
QPushButton#stepButton:pressed { background: #D8EAE7; }
QProgressBar#sideProgress { background: #E8EEF5; border: 0; border-radius: 5px; max-width: 10px; }
QProgressBar#sideProgress::chunk { background: #0F766E; border-radius: 5px; }
QProgressBar { background: #E8EEF5; border: 0; border-radius: 4px; min-height: 8px; max-height: 8px; }
QProgressBar::chunk { background: #0F766E; border-radius: 4px; }
QProgressBar#sideProgress { min-width: 10px; max-width: 10px; min-height: 220px; max-height: 220px; }
QPushButton#primaryButton { background: #0F766E; color: white; border: 0; font-weight: 700; padding: 10px 14px; }
QPushButton#primaryButton:hover { background: #0B5D57; }
QPushButton#secondaryButton { background: #FFFFFF; }
QPushButton#miniButton { background: #FFFFFF; padding: 3px 9px; min-height: 22px; font-size: 12px; border-radius: 5px; }
QTableView { background: #FFFFFF; alternate-background-color: #F5F8FC; border: 1px solid #D8E1EC; border-radius: 6px; gridline-color: #E8EEF4; selection-background-color: #CDEFE8; selection-color: #123B37; }
QListWidget::item { padding: 6px; border-radius: 4px; }
QListWidget::item:selected { background: #DDF1EE; color: #123B37; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 17px; height: 17px; }
QCheckBox::indicator:checked { background: #0F766E; border: 1px solid #0F766E; border-radius: 4px; }
QCheckBox::indicator:unchecked { background: #FFFFFF; border: 1px solid #A9B7C5; border-radius: 4px; }
QHeaderView::section { background: #EAF0F6; color: #31465B; padding: 8px; border: 0; border-right: 1px solid #D8E1EC; font-weight: 700; }
QTextBrowser { background: #FBFCFE; border: 1px solid #E2E8F0; border-radius: 6px; padding: 12px; }
QSplitter::handle { background: #E3EAF2; width: 5px; height: 5px; }
"""


def main():
    setup_logging()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = QtWorkbench()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
