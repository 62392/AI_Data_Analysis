# -*- coding: utf-8 -*-
"""PySide6 主桌面工作台控制器；UI 子组件、弹窗、主题与 HTML 渲染已解耦至 ``src/ui/``。"""
from __future__ import annotations

import logging
import math
import os
import sys
import time
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QRect, QThreadPool, QTimer, Qt
from PySide6.QtGui import QImageReader, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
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
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTabWidget,
    QTableView,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import LOGS_DIR, REPORTS_DIR  # noqa: E402
from src import analysis_core as core  # noqa: E402
from src import doe_analysis  # noqa: E402
from src import explorer  # noqa: E402
from src import planner  # noqa: E402
from src import report as report_module  # noqa: E402
from src.common import clean_label, log_progress, setup_logging  # noqa: E402
from src.export import export_report  # noqa: E402
from src.ui import (  # noqa: E402
    STYLE,
    AnalysisSignals,
    AnalysisWorker,
    CallableWorker,
    DataFramePreviewModel,
    DesignDialog,
    DesignWorker,
    ElidedLabel,
    ExportDialog,
    HistoryDialog,
    NoWheelComboBox,
    NoWheelSpinBox,
    ScopeDialog,
    render_analysis_html,
    render_doe_html,
)

log = logging.getLogger("workbench.ui")


class QtWorkbench(QMainWindow):
    MIN_WINDOW_WIDTH = 920
    MIN_WINDOW_HEIGHT = 560

    def __init__(self):
        super().__init__()
        self.setWindowTitle("AI 数据分析工作台")
        self.setMinimumSize(self.MIN_WINDOW_WIDTH, self.MIN_WINDOW_HEIGHT)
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
        self._initial_positioned = False
        self.is_result_fullscreen = False
        self._pre_fs_was_maximized = False
        self._pre_fs_geometry: QRect | None = None
        self._pre_fs_main_sizes: list[int] | None = None
        self._pre_fs_right_sizes: list[int] | None = None
        self._summary_row_alert: dict | None = None
        self._image_size_cache: dict[str, tuple[int, int]] = {}
        self._hide_progress_timer = QTimer(self)
        self._hide_progress_timer.setSingleShot(True)
        self._hide_progress_timer.setInterval(1400)
        self._hide_progress_timer.timeout.connect(self._hide_finished_progress)
        self._spec_debounce_timer = QTimer(self)
        self._spec_debounce_timer.setSingleShot(True)
        self._spec_debounce_timer.setInterval(120)
        self._spec_debounce_timer.timeout.connect(self.refresh_smart_plan)
        self._resize_render_timer = QTimer(self)
        self._resize_render_timer.setSingleShot(True)
        self._resize_render_timer.setInterval(160)
        self._resize_render_timer.timeout.connect(self._rerender_current_result)
        self._build_ui()
        self.apply_initial_window_geometry()

    @classmethod
    def compute_initial_geometry(
        cls,
        avail: QRect,
        *,
        area_ratio: float = 0.5,
        min_width: int | None = None,
        min_height: int | None = None,
    ) -> QRect:
        """按屏幕可用区域计算占指定面积比例（默认 50%）且严格居中的初始窗口矩形。"""
        scale = math.sqrt(max(0.2, min(0.95, float(area_ratio))))
        avail_w = max(640, int(avail.width()))
        avail_h = max(480, int(avail.height()))
        floor_w = cls.MIN_WINDOW_WIDTH if min_width is None else int(min_width)
        floor_h = cls.MIN_WINDOW_HEIGHT if min_height is None else int(min_height)

        target_w = round(avail_w * scale)
        target_h = round(avail_h * scale)
        max_w = max(640, avail_w - 24)
        max_h = max(480, avail_h - 24)
        w = min(max_w, max(target_w, min(floor_w, max_w)))
        h = min(max_h, max(target_h, min(floor_h, max_h)))
        x = int(avail.x()) + (avail_w - w) // 2
        y = int(avail.y()) + (avail_h - h) // 2
        return QRect(x, y, w, h)

    def apply_initial_window_geometry(self, screen=None) -> QRect:
        """每次启动时自动按当前屏幕分辨率将窗口缩放至 50% 面积并置于屏幕正中央。"""
        target_screen = screen or self.screen() or QApplication.primaryScreen()
        avail = (
            target_screen.availableGeometry()
            if target_screen is not None
            else QRect(0, 0, 1920, 1040)
        )
        rect = self.compute_initial_geometry(avail)
        self.resize(rect.width(), rect.height())
        self.move(rect.x(), rect.y())
        self._apply_responsive_splitter_sizes(rect.width(), rect.height())
        return rect

    def _apply_responsive_splitter_sizes(self, width: int, height: int) -> None:
        if hasattr(self, "main_splitter"):
            side_w = max(168, min(210, int(width * 0.15)))
            plan_w = max(330, min(440, int(width * 0.31)))
            right_w = max(360, width - side_w - plan_w - 40)
            self.main_splitter.setSizes([side_w, plan_w, right_w])
        if hasattr(self, "right_splitter"):
            preview_h = max(190, int(height * 0.40))
            result_h = max(240, int(height * 0.54))
            self.right_splitter.setSizes([preview_h, result_h])

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if not self._initial_positioned:
            self._initial_positioned = True
            target_screen = self.screen() or QApplication.primaryScreen()
            if target_screen is not None:
                avail = target_screen.availableGeometry()
                frame = self.frameGeometry()
                frame.moveCenter(avail.center())
                clamped_x = max(avail.x(), min(frame.x(), avail.right() - frame.width() + 1))
                clamped_y = max(avail.y(), min(frame.y(), avail.bottom() - frame.height() + 1))
                self.move(clamped_x, clamped_y)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        if self.last_result is not None:
            self._resize_render_timer.start()

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("appRoot")
        self.setCentralWidget(root)
        page = QVBoxLayout(root)
        page.setContentsMargins(14, 12, 14, 12)
        page.setSpacing(10)
        self.page_layout = page

        header = QFrame()
        header.setObjectName("header")
        self.header_frame = header
        hbox = QHBoxLayout(header)
        hbox.setContentsMargins(18, 10, 18, 10)
        title_block = QVBoxLayout()
        title_block.setSpacing(2)
        title = QLabel("AI 数据分析工作台")
        title.setObjectName("appTitle")
        subtitle = QLabel("智能体检 · 变量规划 · 统计分析与可视化解读")
        subtitle.setObjectName("appSubtitle")
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        hbox.addLayout(title_block, 1)
        self.status_label = ElidedLabel("选择数据文件开始", elide_mode=Qt.TextElideMode.ElideRight)
        self.status_label.setObjectName("headerStatus")
        self.status_label.setMinimumWidth(220)
        self.status_label.setMaximumWidth(460)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        hbox.addWidget(self.status_label, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        page.addWidget(header)

        source = QGroupBox("数据源与分析范围")
        self.source_box = source
        source_box = QVBoxLayout(source)
        source_box.setContentsMargins(14, 14, 14, 10)
        source_box.setSpacing(8)

        row_file = QHBoxLayout()
        row_file.setSpacing(8)
        self.file_label = ElidedLabel("尚未选择数据文件（Excel / CSV）")
        self.file_label.setObjectName("muted")
        self.file_label.setMinimumWidth(140)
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
        row_scope.setSpacing(8)
        self.sheet_combo = NoWheelComboBox()
        self.sheet_combo.setMinimumWidth(115)
        self.sheet_combo.setMaximumWidth(180)
        self.sheet_combo.currentTextChanged.connect(self.load_sheet_async)
        self.header_row_spin = NoWheelSpinBox()
        self.header_row_spin.setRange(1, 50)
        self.header_row_spin.setValue(1)
        self.header_row_spin.setPrefix("第 ")
        self.header_row_spin.setSuffix(" 行")
        self.header_row_spin.setMinimumHeight(30)
        self.header_row_spin.setMinimumWidth(82)
        self.header_row_spin.setEnabled(False)
        self.header_row_spin.setToolTip("指定列名所在行号（Excel 带合并大标题行时可改为第 2 行或更高）")
        self.header_row_spin.valueChanged.connect(self._on_header_row_changed)
        self.scope_button = QPushButton("筛选范围")
        self.scope_button.setToolTip("按列条件筛选本次参与分析的数据行")
        self.scope_button.setEnabled(False)
        self.scope_button.clicked.connect(self.open_scope)
        self.scope_summary = QLabel("全表数据")
        self.scope_summary.setObjectName("muted")
        self.output_dir_label = ElidedLabel(str(self.output_root))
        self.output_dir_label.setObjectName("muted")
        self.output_dir_label.setToolTip(str(self.output_root))
        self.output_dir_label.setMinimumWidth(100)
        self.choose_output_button = QPushButton("输出目录")
        self.choose_output_button.setToolTip("选择分析报告与图表的保存根目录")
        self.choose_output_button.clicked.connect(self.choose_output_dir)
        row_scope.addWidget(QLabel("工作表"))
        row_scope.addWidget(self.sheet_combo)
        row_scope.addWidget(QLabel("表头"))
        row_scope.addWidget(self.header_row_spin)
        row_scope.addWidget(self.scope_button)
        row_scope.addWidget(self.scope_summary)
        row_scope.addSpacing(8)
        row_scope.addWidget(QLabel("输出"))
        row_scope.addWidget(self.output_dir_label, 1)
        row_scope.addWidget(self.choose_output_button)
        source_box.addLayout(row_scope)
        page.addWidget(source)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        self.main_splitter = split

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setMinimumWidth(168)
        sidebar.setMaximumWidth(220)
        self.sidebar_frame = sidebar
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(12, 14, 12, 12)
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
        self.step_progress.setFixedSize(10, 196)
        self.step_progress.setObjectName("sideProgress")
        step_row.addWidget(self.step_progress, 0)
        step_labels = QVBoxLayout()
        step_labels.setSpacing(8)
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
            button.setMinimumHeight(36)
            button.setAccessibleName(text)
            description = ("选择 Excel / CSV 文件与工作表", "查看预览并设置行筛选条件", "选择分析方法和变量角色", "查看结果并导出报告")[index - 1]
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
        self.step_status_label.setMinimumHeight(64)
        side_layout.addWidget(self.step_status_label)
        side_layout.addSpacing(8)
        sidebar_note = QLabel("范围、变量与参数会随报告自动留痕，便于复现。")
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
        plan.setMinimumWidth(330)
        plan.setMaximumWidth(520)
        self.plan_box = plan
        plan_layout = QVBoxLayout(plan)
        plan_layout.setContentsMargins(12, 16, 12, 12)
        plan_layout.setSpacing(8)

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
        self.explore_target_combo = NoWheelComboBox()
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

        self.explore_group_combo = NoWheelComboBox()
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
            field.textChanged.connect(self._on_spec_text_changed)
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
        self.method_combo = NoWheelComboBox()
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
        split.addWidget(right)
        page.addWidget(split, 1)

        self._fs_toggle_shortcut = QShortcut(QKeySequence("F11"), self)
        self._fs_toggle_shortcut.activated.connect(lambda: self.toggle_result_fullscreen())
        self._fs_exit_shortcut = QShortcut(QKeySequence("Escape"), self)
        self._fs_exit_shortcut.activated.connect(self.exit_result_fullscreen)

        self.setStyleSheet(STYLE)
        for button in self.findChildren(QPushButton):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.method_changed(self.method_combo.currentText())
        self._configuration_changed()
        self._update_stepper(0)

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
        self.status_label.setToolTip(f"报告输出目录：{path}")
        log_progress(log, "界面", f"报告输出目录已切换为：{path}")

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
        """在后台线程读取工作表列表、首个工作表并完成列体检，避免大文件阻塞界面。"""
        alpha = self._current_alpha()

        def _read_initial(file_path: str):
            t0 = time.perf_counter()
            log_progress(log, "数据", f"正在读取文件：{Path(file_path).name}…")
            sheets = core.list_sheets(file_path)
            first_df = core.read_sheet(file_path, sheets[0], header_row=1) if sheets else None
            profiles = planner.profile_dataframe(first_df, alpha=alpha) if (first_df is not None and not first_df.empty) else []
            elapsed = time.perf_counter() - t0
            if first_df is not None:
                log_progress(
                    log,
                    "数据",
                    f"已加载「{sheets[0]}」（表头第 1 行）：{len(first_df):,} 行 × {len(first_df.columns)} 列（耗时 {elapsed:.2f}s）",
                )
            return file_path, sheets, first_df, profiles

        self._set_busy(f"正在读取 {Path(path).name}…")
        worker = CallableWorker(_read_initial, path)
        worker.signals.finished.connect(self._file_loaded)
        worker.signals.failed.connect(self._load_failed)
        self.active_worker = worker
        self.thread_pool.start(worker)

    def _file_loaded(self, payload):
        if len(payload) == 4:
            path, sheets, first_df, profiles = payload
        else:
            path, sheets, first_df = payload
            profiles = None
        self.file_path = path
        self.file_label.setText(path)
        self.file_label.setToolTip(path)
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
            self._apply_loaded_sheet(sheets[0], first_df, header_row=1, precomputed_profiles=profiles)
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
        """切换工作表或表头行时在后台线程加载并体检，避免大表冻结主线程。"""
        target_header = int(header_row if header_row is not None else self.header_row_spin.value())
        if not self.file_path or not sheet:
            return
        if not force and sheet == self.sheet and target_header == self.header_row:
            return
        alpha = self._current_alpha()

        def _read_sheet_task(fp: str, sh: str, hr: int):
            t0 = time.perf_counter()
            log_progress(log, "数据", f"正在切换工作表「{sh}」（表头第 {hr} 行）…")
            df = core.read_sheet(fp, sh, header_row=hr)
            profiles = planner.profile_dataframe(df, alpha=alpha) if not df.empty else []
            elapsed = time.perf_counter() - t0
            log_progress(
                log,
                "数据",
                f"工作表「{sh}」就绪：{len(df):,} 行 × {len(df.columns)} 列（耗时 {elapsed:.2f}s）",
            )
            return sh, hr, df, profiles

        self._set_busy(f"正在读取 {sheet}（表头第 {target_header} 行）…")
        worker = CallableWorker(_read_sheet_task, self.file_path, sheet, target_header)
        worker.signals.finished.connect(self._sheet_loaded)
        worker.signals.failed.connect(self._load_failed)
        self.active_worker = worker
        self.thread_pool.start(worker)

    def _sheet_loaded(self, payload):
        if len(payload) == 4:
            sheet, header_row, df, profiles = payload
        else:
            sheet, header_row, df = payload
            profiles = None
        self._apply_loaded_sheet(sheet, df, header_row=header_row, precomputed_profiles=profiles)
        self._set_idle(self.status_label.text())

    def _load_failed(self, error: str):
        log_progress(log, "错误", f"读取数据失败：{error}", level=logging.ERROR)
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
            log_progress(log, "错误", f"读取工作表失败：{exc}", level=logging.ERROR)
            QMessageBox.critical(self, "读取失败", str(exc))
            return
        self._apply_loaded_sheet(sheet, df, header_row=target_header)

    def _apply_loaded_sheet(
        self,
        sheet: str,
        df: pd.DataFrame,
        header_row: int = 1,
        precomputed_profiles: list[dict] | None = None,
    ):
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
        use_profiles = precomputed_profiles if (precomputed_profiles is not None and not self.row_filters) else None
        self.update_scope_view(precomputed_profiles=use_profiles)
        self.method_changed(self.method_combo.currentText())
        self._configuration_changed()
        self._update_stepper(max(self.current_step, 2))
        self.side_scope_label.setText(f"{len(df):,} 行 · {len(df.columns)} 列（表头第 {self.header_row} 行）")
        suggested = core.suggest_header_row(df, current_header_row=self.header_row)
        if suggested is not None:
            hint_msg = f"提示：第 {self.header_row} 行可能是大标题，可将「表头」调为第 {suggested} 行"
            self.status_label.setText(hint_msg)
            self.status_label.setToolTip(hint_msg)
            self.preview_label.setText(
                self.preview_label.text()
                + f"　|　提示：检测到大量 Unnamed 列，建议将表头行改为第 {suggested} 行"
            )
            log_progress(log, "提示", f"检测到大量 Unnamed 列，建议将「表头行」切换为第 {suggested} 行", level=logging.WARNING)
        else:
            status_msg = f"数据已加载 · {len(df):,} 行 / {len(df.columns)} 列"
            self.status_label.setText(status_msg)
            self.status_label.setToolTip(status_msg)

    def update_scope_view(self, precomputed_profiles: list[dict] | None = None):
        if self.scope_df is None:
            return
        frame = self.scope_df.head(200)
        self.table_model.set_dataframe(frame)
        self.preview_label.setText(
            f"预览前 {len(frame):,} 行 · 当前范围 {len(self.scope_df):,} / {len(self.df):,} 行 · {len(frame.columns)} 列"
        )
        self.scope_summary.setText(
            f"已筛选 {len(self.scope_df):,}/{len(self.df):,} 行" if self.row_filters else f"全表 · {len(self.df):,} 行"
        )
        # 先完成智能探索列体检，再复用列画像填充经典单方法下拉框，避免重复全表扫描
        self.populate_explore_panel(precomputed_profiles=precomputed_profiles)
        self.populate_selectors()
        self._check_summary_row_alert()
        self._refresh_stepper()

    def _check_summary_row_alert(self):
        """检测当前数据范围末尾是否混入合计/SUM 行，并展示醒目提示与一键排除入口。"""
        alert = core.detect_summary_rows(self.scope_df) if self.scope_df is not None else None
        self._summary_row_alert = alert
        if alert is None:
            self.summary_row_banner.setVisible(False)
            return
        self.summary_row_label.setText("⚠ " + alert["reason"])
        self.exclude_summary_row_btn.setVisible(alert.get("suggested_filter") is not None)
        self.summary_row_banner.setVisible(True)
        log_progress(log, "警告", alert["reason"], level=logging.WARNING)

    def exclude_detected_summary_row(self):
        """按检测建议添加一条筛选规则，一键剔除末尾疑似汇总行。"""
        if self.df is None or not self._summary_row_alert:
            return
        rule = self._summary_row_alert.get("suggested_filter")
        if not rule:
            return
        if rule not in self.row_filters:
            self.row_filters = list(self.row_filters) + [dict(rule)]
        self.scope_df = core.apply_row_filters(self.df, self.row_filters)
        self._clear_current_result()
        self.update_scope_view()
        col_disp = clean_label(rule.get("column_name")) or f"第{int(rule['column']) + 1}列"
        cond = f"{col_disp} {rule['operator']} {rule.get('value', '')}".strip()
        self.side_scope_label.setText(f"范围：{len(self.scope_df):,} / {len(self.df):,} 行")
        self.status_label.setText(f"已排除疑似汇总行（条件：{cond}），当前 {len(self.scope_df):,} 行")
        log_progress(
            log,
            "范围",
            f"已一键排除疑似汇总行（筛选条件：{cond}）→ 保留 {len(self.scope_df):,} / {len(self.df):,} 行",
        )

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

    def populate_explore_panel(self, precomputed_profiles: list[dict] | None = None):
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

        if precomputed_profiles is not None and len(precomputed_profiles) == self.scope_df.shape[1]:
            self.column_profiles = precomputed_profiles
        else:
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
        log_progress(log, "体检", summary)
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

    def _on_spec_text_changed(self, *_args):
        if self._updating_explore:
            return
        self._spec_debounce_timer.start()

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
        self.status_label.setToolTip("已根据意图生成推荐方案，可勾选微调后执行")
        target_name = (
            clean_label(self.scope_df.columns[plan["target_col"]])
            if plan.get("target_col") is not None
            else "未指定"
        )
        rec_a = sum(1 for a in plan.get("analyses") or [] if a.get("recommended"))
        rec_c = sum(1 for c in plan.get("charts") or [] if c.get("recommended"))
        log_progress(
            log,
            "规划",
            f"意图解析完成 → 目标 Y={target_name}，候选因子 {len(plan.get('factor_cols') or [])} 列，推荐 {rec_a} 项分析 + {rec_c} 张图表",
        )

    def refresh_smart_plan(self):
        self._spec_debounce_timer.stop()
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
        if self._spec_debounce_timer.isActive():
            self._spec_debounce_timer.stop()
            self.refresh_smart_plan()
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
        log_progress(
            log,
            "方案",
            f"提交智能探索任务：{len(analyses)} 项分析 · {len(charts)} 张图表（输出目录：{self.output_root}）",
        )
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
            header_row=self.header_row,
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
            log_progress(
                log,
                "范围",
                f"已应用 {len(self.row_filters)} 条筛选条件：保留 {len(self.scope_df):,} / {len(self.df):,} 行",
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
            self.response_combo = NoWheelComboBox()
            self.response_combo.setMinimumHeight(34)
            self.response_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.response_combo.setMinimumContentsLength(14)
            roles = spec.column_roles
            factor_role = roles[0] if len(roles) >= 1 else "因子列（多选）"
            resp_role = roles[1] if len(roles) >= 2 else "响应变量"
            self.selector_form.addRow(factor_role, self.factor_list)
            self.selector_form.addRow(resp_role, self.response_combo)
            self.populate_selectors()
            self.factor_list.itemSelectionChanged.connect(self._configuration_changed)
            self.response_combo.currentIndexChanged.connect(self._configuration_changed)
        else:
            for index in range(spec.n_columns):
                combo = NoWheelComboBox()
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

        profile_by_idx = (
            {p["index"]: p for p in self.column_profiles}
            if len(self.column_profiles) == len(self.df.columns)
            else {}
        )
        col_meta: list[tuple[str, bool]] = []
        for i, name in enumerate(self.df.columns):
            disp = clean_label(name) or str(name)
            prof = profile_by_idx.get(i)
            if prof is not None:
                is_numeric = bool(prof["is_numeric"])
                if is_numeric:
                    label = f"{i + 1} · {disp}（数值，{prof['non_null']:,} 行）"
                else:
                    label = f"{i + 1} · {disp}（分类，{prof['n_unique']} 类）"
            else:
                series = scope.iloc[:, i]
                non_null = int(series.notna().sum())
                numeric_valid = int(pd.to_numeric(series, errors="coerce").notna().sum())
                is_numeric = numeric_valid > 0 and (non_null == 0 or numeric_valid >= non_null * 0.5)
                if is_numeric:
                    label = f"{i + 1} · {disp}（数值，{numeric_valid:,} 行）"
                else:
                    n_unique = int(series.dropna().nunique())
                    label = f"{i + 1} · {disp}（分类，{n_unique} 类）"
            col_meta.append((label, is_numeric))

        labels = [item[0] for item in col_meta]
        if spec.n_columns is None:
            prev_resp = self.response_combo.currentData()
            prev_selected = {
                self.factor_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.factor_list.count())
                if self.factor_list.item(i).isSelected()
            }
            self.factor_list.clear()
            self.response_combo.clear()
            for index, (label, is_numeric) in enumerate(col_meta):
                if not is_numeric:
                    continue
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, index)
                self.factor_list.addItem(item)
                self.response_combo.addItem(label, index)

            if spec.label == "DOE 试验分析":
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
                for i in range(self.factor_list.count()):
                    item = self.factor_list.item(i)
                    if item.data(Qt.ItemDataRole.UserRole) in prev_selected:
                        item.setSelected(True)
                if prev_resp is not None and self.response_combo.findData(prev_resp) >= 0:
                    self.response_combo.setCurrentIndex(self.response_combo.findData(prev_resp))
                elif self.response_combo.count() > 0:
                    # 默认挑选最后一个非序号数值列作为因变量 Y
                    non_id_positions = [
                        i
                        for i in range(self.response_combo.count())
                        if not profile_by_idx.get(self.response_combo.itemData(i), {}).get("is_id_like", False)
                    ]
                    self.response_combo.setCurrentIndex(
                        non_id_positions[-1] if non_id_positions else self.response_combo.count() - 1
                    )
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

    def _analysis_block_reason(self):
        if self.df is None:
            return "请先导入 Excel 数据。"
        spec = core.get_method(self.method_combo.currentText())
        if spec.n_columns is None:
            min_factors = max(1, (spec.min_columns or 3) - 1)
            max_factors = max(min_factors, (spec.max_columns or 12) - 1)
            factors = [
                self.factor_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.factor_list.count())
                if self.factor_list.item(i).isSelected()
            ]
            response = self.response_combo.currentData()
            if len(factors) < min_factors:
                return f"至少选择 {min_factors} 个数值自变量/因子列。"
            if len(factors) > max_factors:
                return f"{spec.label}最多支持 {max_factors} 个自变量/因子列（当前已选 {len(factors)} 列）。"
            if response is None:
                return "请选择因变量 / 响应变量。"
            if response in factors:
                return "因变量 / 响应变量不能同时作为自变量或因子列。"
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
                min_factors = max(1, (spec.min_columns or 3) - 1)
                max_factors = max(min_factors, (spec.max_columns or 12) - 1)
                factors = [
                    self.factor_list.item(i).data(Qt.ItemDataRole.UserRole)
                    for i in range(self.factor_list.count())
                    if self.factor_list.item(i).isSelected()
                ]
                response = self.response_combo.currentData()
                if not (min_factors <= len(factors) <= max_factors) or response is None or response in factors:
                    raise ValueError(
                        f"{spec.label}需要 {min_factors}–{max_factors} 个自变量/因子列，且因变量不能同时作为自变量。"
                    )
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

    def _render_doe_html(self, result: dict) -> str:
        return render_doe_html(result)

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
        self.fs_open_report_btn.setEnabled(False)
        self.fs_export_btn.setEnabled(False)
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
        has_run_dir = bool(self.last_result and self.last_result.get("run_dir"))
        self.open_report_button.setEnabled(has_run_dir)
        self.fs_open_report_btn.setEnabled(has_run_dir)
        self.fs_export_btn.setEnabled(self.last_result is not None)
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
        has_profiles = bool(self.column_profiles)
        self.select_num_factors_btn.setEnabled(enabled and has_profiles)
        self.select_all_factors_btn.setEnabled(enabled and has_profiles)
        self.clear_factors_btn.setEnabled(enabled and has_profiles)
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
        self._spec_debounce_timer.stop()
        self._resize_render_timer.stop()
        log_progress(log, "退出", "工作台窗口已关闭")
        event.accept()


def main():
    setup_logging(console_level=logging.INFO)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = QtWorkbench()
    screen = window.screen() or app.primaryScreen()
    if screen is not None:
        avail = screen.availableGeometry()
        area_pct = (window.width() * window.height()) / max(1, avail.width() * avail.height()) * 100.0
        log_progress(
            log,
            "启动",
            f"工作台已就绪 · 屏幕可用区域 {avail.width()}×{avail.height()} → 居中窗口 {window.width()}×{window.height()}（约占屏幕 {area_pct:.0f}%）",
        )
    else:
        log_progress(log, "启动", f"工作台已就绪 · 窗口尺寸 {window.width()}×{window.height()}")
    log_progress(log, "启动", f"报告默认目录：{window.output_root} | 日志文件：{LOGS_DIR / 'workbench.log'}")
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
