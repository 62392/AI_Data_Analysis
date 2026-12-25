# -*- coding: utf-8 -*-
"""PySide6 主桌面工作台控制器；各功能面板、弹窗、主题与 HTML 渲染已解耦至 ``src/ui/``。"""
from __future__ import annotations

import logging
import math
import os
import sys
import time
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QRect, QSettings, QThreadPool, QTimer, Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import LOGS_DIR, REPORTS_DIR, get_engine_mode, get_llm_config  # noqa: E402
from src import analysis_core as core  # noqa: E402
from src import planner  # noqa: E402
from src.common import clean_label, log_progress, setup_logging  # noqa: E402
from src.ui import (  # noqa: E402
    STYLE,
    AnalysisSignals,
    AnalysisWorker,
    CallableWorker,
    CancellableWorker,
    ChartViewerDialog,
    ClassicPanelMixin,
    DataFramePreviewModel,
    DesignDialog,
    DesignWorker,
    ElidedLabel,
    ExplorePanelMixin,
    ExportDialog,
    HistoryDialog,
    NoWheelComboBox,
    NoWheelSpinBox,
    ResultPanelMixin,
    ScopeDialog,
    SettingsDialog,
)

log = logging.getLogger("workbench.ui")


class QtWorkbench(ExplorePanelMixin, ClassicPanelMixin, ResultPanelMixin, QMainWindow):
    MIN_WINDOW_WIDTH = 920
    MIN_WINDOW_HEIGHT = 560
    SUPPORTED_DROP_EXTS = {".xlsx", ".xlsm", ".csv"}
    MAX_RECENT_FILES = 8
    STEP_ITEMS = (
        ("01  选择数据", "01", "选择 Excel / CSV 文件与工作表"),
        ("02  定义范围", "02", "查看预览并设置行筛选条件"),
        ("03  配置分析", "03", "选择分析方法和变量角色"),
        ("04  查看结果", "04", "查看结果并导出报告"),
    )

    def __init__(self, *, settings: QSettings | None = None):
        super().__init__()
        self.setWindowTitle("AI 数据分析工作台")
        self.setMinimumSize(self.MIN_WINDOW_WIDTH, self.MIN_WINDOW_HEIGHT)
        self.setAcceptDrops(True)

        if settings is not None:
            self._settings: QSettings | None = settings
        elif os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            self._settings = None
        else:
            self._settings = QSettings("AI_Data_Analysis", "Workbench")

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
        self.classic_factor_search: QLineEdit | None = None
        self.response_combo: QComboBox | None = None
        self.last_result: dict | None = None
        self.last_result_kind: str | None = None
        self.thread_pool = QThreadPool.globalInstance()
        self.active_worker = None
        self._task_seq: int = 0
        self._active_task_id: int = 0
        self.current_step = 0
        self._initial_positioned = False
        self.is_result_fullscreen = False
        self.is_result_expanded = False
        self.is_sidebar_collapsed = False
        self.preview_mode = "head"
        self._recent_files: list[str] = []
        self._preferred_export_formats: list[str] = ["docx", "xlsx", "pdf"]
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
        if not self._load_user_prefs():
            self.apply_initial_window_geometry()
        self._refresh_engine_badge()
        self._rebuild_recent_files_menu()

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
        """每次首次启动时自动按当前屏幕分辨率将窗口缩放至 50% 面积并置于屏幕正中央。"""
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
            side_w = 54 if self.is_sidebar_collapsed else max(168, min(210, int(width * 0.15)))
            plan_w = max(330, min(440, int(width * 0.31)))
            right_w = max(360, width - side_w - plan_w - 40)
            self.main_splitter.setSizes([side_w, plan_w, right_w])
        if hasattr(self, "right_splitter"):
            preview_h = max(190, int(height * 0.40))
            result_h = max(240, int(height * 0.54))
            self.right_splitter.setSizes([preview_h, result_h])

    # ------------------------------------------------------------------
    # 用户偏好与布局记忆（QSettings）
    # ------------------------------------------------------------------
    def _load_user_prefs(self) -> bool:
        """从 QSettings 恢复偏好与窗口布局；返回是否已恢复有效窗口几何。"""
        if self._settings is None:
            return False
        s = self._settings
        saved_engine = str(s.value("runtime/engine_mode", "") or "").strip().lower()
        if saved_engine in {"auto", "minitab", "python"}:
            os.environ["WORKBENCH_ENGINE_MODE"] = saved_engine
        if s.contains("runtime/llm_enabled"):
            enabled = str(s.value("runtime/llm_enabled", "0")).strip().lower() in {"1", "true", "yes"}
            os.environ["WORKBENCH_LLM_ENABLED"] = "1" if enabled else "0"
        for key, env_name in (
            ("runtime/llm_base_url", "WORKBENCH_LLM_BASE_URL"),
            ("runtime/llm_model", "WORKBENCH_LLM_MODEL"),
            ("runtime/llm_api_key", "WORKBENCH_LLM_API_KEY"),
            ("runtime/llm_timeout", "WORKBENCH_LLM_TIMEOUT"),
        ):
            val = str(s.value(key, "") or "").strip()
            if val:
                os.environ[env_name] = val

        saved_out = str(s.value("paths/output_root", "") or "").strip()
        if saved_out and Path(saved_out).is_dir():
            self.output_root = Path(saved_out).resolve()
            self.output_dir_label.setText(str(self.output_root))
            self.output_dir_label.setToolTip(str(self.output_root))

        raw_recent = s.value("paths/recent_files", [])
        if isinstance(raw_recent, str):
            raw_recent = [raw_recent] if raw_recent else []
        elif not isinstance(raw_recent, list):
            raw_recent = []
        self._recent_files = [
            str(p) for p in raw_recent if p and Path(str(p)).is_file()
        ][: self.MAX_RECENT_FILES]

        raw_formats = s.value("export/formats", [])
        if isinstance(raw_formats, str):
            raw_formats = [raw_formats] if raw_formats else []
        valid_formats = [f for f in (raw_formats or []) if f in {"docx", "xlsx", "pdf"}]
        if valid_formats:
            self._preferred_export_formats = valid_formats

        collapsed = str(s.value("layout/sidebar_collapsed", "false")).strip().lower() in {"1", "true"}
        if collapsed:
            self.toggle_sidebar(True)

        geom = s.value("layout/geometry")
        restored = False
        if geom is not None:
            try:
                restored = bool(self.restoreGeometry(geom))
            except Exception:  # noqa: BLE001
                restored = False
        if restored:
            self._initial_positioned = True
            for key, splitter in (("layout/main_splitter", self.main_splitter), ("layout/right_splitter", self.right_splitter)):
                raw_sizes = s.value(key)
                if isinstance(raw_sizes, list) and raw_sizes:
                    try:
                        sizes = [int(v) for v in raw_sizes]
                        if len(sizes) == splitter.count() and all(v > 0 for v in sizes):
                            splitter.setSizes(sizes)
                    except (TypeError, ValueError):
                        pass
        return restored

    def _save_user_prefs(self) -> None:
        if self._settings is None:
            return
        s = self._settings
        s.setValue("paths/output_root", str(self.output_root))
        s.setValue("paths/recent_files", list(self._recent_files[: self.MAX_RECENT_FILES]))
        s.setValue("export/formats", list(self._preferred_export_formats))
        s.setValue("layout/sidebar_collapsed", self.is_sidebar_collapsed)
        if not self.is_result_fullscreen and not self.is_result_expanded:
            s.setValue("layout/geometry", self.saveGeometry())
            s.setValue("layout/main_splitter", [int(v) for v in self.main_splitter.sizes()])
            s.setValue("layout/right_splitter", [int(v) for v in self.right_splitter.sizes()])
        s.sync()

    def _save_runtime_prefs(self, cfg: dict) -> None:
        if self._settings is None:
            return
        s = self._settings
        s.setValue("runtime/engine_mode", cfg["engine_mode"])
        s.setValue("runtime/llm_enabled", "1" if cfg["llm_enabled"] else "0")
        s.setValue("runtime/llm_base_url", cfg["llm_base_url"])
        s.setValue("runtime/llm_model", cfg["llm_model"])
        s.setValue("runtime/llm_api_key", cfg["llm_api_key"])
        s.setValue("runtime/llm_timeout", str(cfg["llm_timeout"]))
        s.sync()

    # ------------------------------------------------------------------
    # 窗口事件与文件拖拽导入
    # ------------------------------------------------------------------
    def _extract_droppable_file(self, mime_data) -> str | None:
        if mime_data is None or not mime_data.hasUrls():
            return None
        for url in mime_data.urls():
            if not url.isLocalFile():
                continue
            local = Path(url.toLocalFile())
            if local.is_file() and local.suffix.lower() in self.SUPPORTED_DROP_EXTS:
                return str(local)
        return None

    def dragEnterEvent(self, event):  # noqa: N802
        if self.active_worker is None and self._extract_droppable_file(event.mimeData()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event):  # noqa: N802
        if self.active_worker is not None:
            event.ignore()
            return
        path = self._extract_droppable_file(event.mimeData())
        if not path:
            event.ignore()
            return
        event.acceptProposedAction()
        self._start_file_load(path)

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

    # ------------------------------------------------------------------
    # 主窗口骨架装配
    # ------------------------------------------------------------------
    def _build_header(self) -> QFrame:
        header = QFrame()
        header.setObjectName("header")
        self.header_frame = header
        hbox = QHBoxLayout(header)
        hbox.setContentsMargins(18, 10, 18, 10)
        hbox.setSpacing(10)
        title_block = QVBoxLayout()
        title_block.setSpacing(2)
        title = QLabel("AI 数据分析工作台")
        title.setObjectName("appTitle")
        subtitle = QLabel("智能体检 · 变量规划 · 统计分析与可视化解读（支持拖入 Excel / CSV）")
        subtitle.setObjectName("appSubtitle")
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        hbox.addLayout(title_block, 1)
        self.status_label = ElidedLabel("选择或拖入数据文件开始", elide_mode=Qt.TextElideMode.ElideRight)
        self.status_label.setObjectName("headerStatus")
        self.status_label.setMinimumWidth(200)
        self.status_label.setMaximumWidth(440)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        hbox.addWidget(self.status_label, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.settings_button = QPushButton("⚙ 设置")
        self.settings_button.setObjectName("headerActionButton")
        self.settings_button.setToolTip("配置统计引擎模式（Auto / Minitab / Python）与 LLM AI 深度解读")
        self.settings_button.clicked.connect(self.open_settings_dialog)
        hbox.addWidget(self.settings_button, 0)
        return header

    def _build_source_bar(self) -> QGroupBox:
        source = QGroupBox("数据源与分析范围")
        self.source_box = source
        source_box = QVBoxLayout(source)
        source_box.setContentsMargins(14, 14, 14, 10)
        source_box.setSpacing(8)

        row_file = QHBoxLayout()
        row_file.setSpacing(8)
        self.file_label = ElidedLabel("尚未选择数据文件（Excel / CSV，可直接拖入窗口）")
        self.file_label.setObjectName("muted")
        self.file_label.setMinimumWidth(140)
        browse = QPushButton("浏览文件")
        self.browse_button = browse
        browse.setObjectName("secondaryButton")
        browse.clicked.connect(self.choose_file)

        self.recent_files_button = QPushButton("最近 ▾")
        self.recent_files_button.setObjectName("secondaryButton")
        self.recent_files_button.setToolTip("快速重新打开最近使用过的 Excel / CSV 文件")
        self.recent_files_menu = QMenu(self)
        self.recent_files_button.setMenu(self.recent_files_menu)
        self.recent_files_button.setEnabled(False)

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
        row_file.addWidget(self.recent_files_button)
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
        return source

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setMinimumWidth(168)
        sidebar.setMaximumWidth(220)
        self.sidebar_frame = sidebar
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(10, 12, 10, 12)
        side_layout.setSpacing(8)
        self._side_layout = side_layout

        side_head = QHBoxLayout()
        side_head.setContentsMargins(0, 0, 0, 0)
        side_head.setSpacing(4)
        self.workflow_title = QLabel("工作流程")
        self.workflow_title.setObjectName("sideTitle")
        side_head.addWidget(self.workflow_title, 1)
        self.sidebar_toggle_btn = QPushButton("◀")
        self.sidebar_toggle_btn.setObjectName("sidebarToggleBtn")
        self.sidebar_toggle_btn.setFixedSize(26, 24)
        self.sidebar_toggle_btn.setToolTip("收起/展开左侧工作流程栏，释放横向空间")
        self.sidebar_toggle_btn.clicked.connect(lambda: self.toggle_sidebar())
        side_head.addWidget(self.sidebar_toggle_btn, 0)
        side_layout.addLayout(side_head)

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
        callbacks = (self._focus_data, self.open_scope, self._focus_analysis, self._focus_results)
        for index, ((text, _short, desc), callback) in enumerate(zip(self.STEP_ITEMS, callbacks), start=1):
            button = QPushButton(text)
            button.setObjectName("stepButton")
            button.setCheckable(True)
            button.setMinimumHeight(36)
            button.setAccessibleName(text)
            button.setAccessibleDescription(desc)
            button.setToolTip(f"{text}\n{desc}")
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
        self.sidebar_note = QLabel("范围、变量与参数会随报告自动留痕，便于复现。")
        self.sidebar_note.setObjectName("muted")
        self.sidebar_note.setWordWrap(True)
        side_layout.addWidget(self.sidebar_note)
        side_layout.addStretch(1)
        self.side_scope_label = QLabel("尚未选择数据")
        self.side_scope_label.setObjectName("sideInfo")
        self.side_scope_label.setWordWrap(True)
        side_layout.addWidget(self.side_scope_label)
        return sidebar

    def toggle_sidebar(self, collapsed: bool | None = None) -> bool:
        """折叠或展开左侧工作流程栏，为宽表和图表释放横向空间。"""
        target = (not self.is_sidebar_collapsed) if collapsed is None else bool(collapsed)
        if target == self.is_sidebar_collapsed:
            return self.is_sidebar_collapsed
        self.is_sidebar_collapsed = target

        for widget in (self.workflow_title, self.step_progress, self.step_status_label, self.sidebar_note, self.side_scope_label):
            widget.setVisible(not target)

        for button, (full_text, short_text, _desc) in zip(self._step_buttons, self.STEP_ITEMS):
            button.setText(short_text if target else full_text)
            button.setProperty("compact", "true" if target else "false")
            button.style().unpolish(button)
            button.style().polish(button)

        if target:
            self.sidebar_frame.setMinimumWidth(52)
            self.sidebar_frame.setMaximumWidth(56)
            self._side_layout.setContentsMargins(6, 12, 6, 12)
            self.sidebar_toggle_btn.setText("▶")
        else:
            self.sidebar_frame.setMinimumWidth(168)
            self.sidebar_frame.setMaximumWidth(220)
            self._side_layout.setContentsMargins(10, 12, 10, 12)
            self.sidebar_toggle_btn.setText("◀")

        if hasattr(self, "main_splitter"):
            sizes = list(self.main_splitter.sizes())
            if len(sizes) == 3 and sum(sizes) > 0:
                new_side = 54 if target else 188
                delta = sizes[0] - new_side
                sizes[0] = new_side
                sizes[2] = max(320, sizes[2] + delta)
                self.main_splitter.setSizes(sizes)
        return self.is_sidebar_collapsed

    def _build_shared_options_bar(self) -> QFrame:
        """构建「智能探索」与「经典单方法」共享的公共运行参数栏（α、Minitab 调试、引擎状态）。"""
        bar = QFrame()
        bar.setObjectName("sharedOptionsBar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 5, 8, 5)
        row.setSpacing(8)

        lbl_alpha = QLabel("显著性 α")
        lbl_alpha.setObjectName("muted")
        self.alpha_edit = QLineEdit("0.05")
        self.alpha_edit.setMinimumHeight(26)
        self.alpha_edit.setFixedWidth(58)
        self.alpha_edit.setToolTip("假设检验与置信区间的显著性水平 α（智能探索与经典单方法共用）")
        self.alpha_edit.textChanged.connect(self._on_alpha_changed)

        self.show_minitab = QCheckBox("显示 Minitab")
        self.show_minitab.setToolTip("执行 Minitab 方法时显示 Minitab 主窗口（便于调试）")
        self.show_minitab.toggled.connect(self._configuration_changed)

        self.engine_badge = QLabel("引擎: 自动")
        self.engine_badge.setObjectName("engineBadge")
        self.engine_badge.setToolTip("可在顶部「⚙ 设置」中切换引擎模式与 LLM 解读配置")

        row.addWidget(lbl_alpha)
        row.addWidget(self.alpha_edit)
        row.addWidget(self.show_minitab)
        row.addStretch(1)
        row.addWidget(self.engine_badge)
        return bar

    def _on_alpha_changed(self, *_args) -> None:
        self._configuration_changed()
        if self.scope_df is not None and not self.scope_df.empty:
            self._spec_debounce_timer.start()

    def _refresh_engine_badge(self) -> None:
        mode = get_engine_mode()
        mode_text = {"auto": "自动", "minitab": "Minitab", "python": "纯Python"}.get(mode, mode)
        llm = get_llm_config()
        llm_on = bool(llm.get("enabled") and llm.get("api_key"))
        ai_text = "LLM" if llm_on else "规则"
        self.engine_badge.setText(f"{mode_text} · {ai_text}")
        self.engine_badge.setToolTip(
            f"统计引擎策略：{mode_text}\nAI 解读：{'LLM 深度解读（' + str(llm.get('model') or '') + '）' if llm_on else '本地规则引擎（离线）'}\n点击右上角「⚙ 设置」修改"
        )

    def open_settings_dialog(self) -> None:
        dialog = SettingsDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        cfg = dialog.apply_to_env()
        self._save_runtime_prefs(cfg)
        self._refresh_engine_badge()
        self.status_label.setText(f"设置已保存 · 引擎={cfg['engine_mode']}")
        log_progress(
            log,
            "设置",
            f"已更新运行配置：引擎模式={cfg['engine_mode']}，LLM={'启用' if cfg['llm_enabled'] else '关闭'}",
        )

    def _build_plan_panel(self) -> QGroupBox:
        plan = QGroupBox("分析方案")
        plan.setMinimumWidth(330)
        plan.setMaximumWidth(520)
        self.plan_box = plan
        plan_layout = QVBoxLayout(plan)
        plan_layout.setContentsMargins(12, 16, 12, 12)
        plan_layout.setSpacing(8)

        self.mode_tabs = QTabWidget()
        self.mode_tabs.addTab(self._build_explore_tab(), "智能探索")
        self.mode_tabs.addTab(self._build_classic_tab(), "经典单方法")
        plan_layout.addWidget(self.mode_tabs, 1)

        plan_layout.addWidget(self._build_shared_options_bar())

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
        self.cancel_task_button = QPushButton("取消任务")
        self.cancel_task_button.setObjectName("cancelTaskButton")
        self.cancel_task_button.setToolTip("在当前步骤完成后停止分析，并清理未完成的报告目录")
        self.cancel_task_button.setVisible(False)
        self.cancel_task_button.clicked.connect(self.cancel_active_task)
        progress_row = QHBoxLayout()
        progress_row.setSpacing(8)
        progress_row.addWidget(self.task_progress, 1)
        progress_row.addWidget(self.cancel_task_button, 0)
        plan_layout.addLayout(progress_row)

        self.task_state_label = QLabel("就绪")
        self.task_state_label.setObjectName("muted")
        plan_layout.addWidget(self.task_state_label)
        return plan

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("appRoot")
        self.setCentralWidget(root)
        page = QVBoxLayout(root)
        page.setContentsMargins(14, 12, 14, 12)
        page.setSpacing(10)
        self.page_layout = page

        page.addWidget(self._build_header())
        page.addWidget(self._build_source_bar())

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        self.main_splitter = split
        split.addWidget(self._build_sidebar())
        split.addWidget(self._build_plan_panel())
        split.addWidget(self._build_right_panels())
        page.addWidget(split, 1)

        self._fs_toggle_shortcut = QShortcut(QKeySequence("F11"), self)
        self._fs_toggle_shortcut.activated.connect(lambda: self.toggle_result_fullscreen())
        self._fs_exit_shortcut = QShortcut(QKeySequence("Escape"), self)
        self._fs_exit_shortcut.setEnabled(False)
        self._fs_exit_shortcut.activated.connect(self.exit_result_fullscreen)

        self.setStyleSheet(STYLE)
        for button in self.findChildren(QPushButton):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.method_changed(self.method_combo.currentText())
        self._configuration_changed()
        self._update_stepper(0)

    # ------------------------------------------------------------------
    # 最近文件与输出目录管理
    # ------------------------------------------------------------------
    def _record_recent_file(self, path: str | Path) -> None:
        resolved = str(Path(path).expanduser().resolve())
        self._recent_files = [resolved] + [p for p in self._recent_files if p != resolved]
        self._recent_files = self._recent_files[: self.MAX_RECENT_FILES]
        self._rebuild_recent_files_menu()
        self._save_user_prefs()

    def _rebuild_recent_files_menu(self) -> None:
        self.recent_files_menu.clear()
        existing = [p for p in self._recent_files if Path(p).is_file()]
        self._recent_files = existing[: self.MAX_RECENT_FILES]
        for file_path in self._recent_files:
            name = Path(file_path).name
            act = QAction(f"{name}  ({Path(file_path).parent.name})", self)
            act.setToolTip(file_path)
            act.triggered.connect(lambda _checked=False, fp=file_path: self._start_file_load(fp))
            self.recent_files_menu.addAction(act)
        if self._recent_files:
            self.recent_files_menu.addSeparator()
            clear_act = QAction("清空最近记录", self)
            clear_act.triggered.connect(self._clear_recent_files)
            self.recent_files_menu.addAction(clear_act)
        self.recent_files_button.setEnabled(bool(self._recent_files) and self.active_worker is None)

    def _clear_recent_files(self) -> None:
        self._recent_files = []
        self._rebuild_recent_files_menu()
        self._save_user_prefs()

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
        self._save_user_prefs()
        log_progress(log, "界面", f"报告输出目录已切换为：{path}")

    # ------------------------------------------------------------------
    # 数据加载、范围筛选与汇总行防呆
    # ------------------------------------------------------------------
    def choose_file(self):
        start_dir = str(Path(self.file_path).parent) if self.file_path else str(ROOT)
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择数据文件",
            start_dir,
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

        task_id = self._next_task_id()
        self._set_busy(f"正在读取 {Path(path).name}…")
        worker = CallableWorker(_read_initial, path)
        worker.signals.finished.connect(lambda res, tid=task_id: self._guarded(tid, self._file_loaded, res))
        worker.signals.failed.connect(lambda err, tid=task_id: self._guarded(tid, self._load_failed, err))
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
        if Path(path).is_file():
            self._record_recent_file(path)
        self.sheet = None
        self.header_row = 1
        self.preview_mode = "head"
        self.preview_head_btn.setChecked(True)
        self.preview_tail_btn.setChecked(False)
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

        task_id = self._next_task_id()
        self._set_busy(f"正在读取 {sheet}（表头第 {target_header} 行）…")
        worker = CallableWorker(_read_sheet_task, self.file_path, sheet, target_header)
        worker.signals.finished.connect(lambda res, tid=task_id: self._guarded(tid, self._sheet_loaded, res))
        worker.signals.failed.connect(lambda err, tid=task_id: self._guarded(tid, self._load_failed, err))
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
            self.preview_mode = "head"
            self.preview_head_btn.setChecked(True)
            self.preview_tail_btn.setChecked(False)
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
        self.scope_summary.setText(
            f"已筛选 {len(self.scope_df):,}/{len(self.df):,} 行" if self.row_filters else f"全表 · {len(self.df):,} 行"
        )
        self.populate_explore_panel(precomputed_profiles=precomputed_profiles)
        self.populate_selectors()
        self._check_summary_row_alert()
        self._refresh_preview_table()
        self._refresh_stepper()

    def _check_summary_row_alert(self):
        """检测当前数据范围末尾是否混入合计/SUM 行，并展示醒目提示与定位/一键排除入口。"""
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

    # ------------------------------------------------------------------
    # 任务世代防护、进度、取消与工作流步骤协调
    # ------------------------------------------------------------------
    def _next_task_id(self) -> int:
        self._task_seq += 1
        self._active_task_id = self._task_seq
        return self._active_task_id

    def _guarded(self, task_id: int, callback, *args) -> None:
        if task_id != self._active_task_id:
            log.debug("忽略已过期的后台任务回调 (task_id=%s, active=%s)", task_id, self._active_task_id)
            return
        callback(*args)

    def _connect_cancellable(self, worker, *, task_id: int | None = None) -> None:
        if task_id is None:
            worker.signals.progress.connect(self._on_task_progress)
            worker.signals.cancelled.connect(self._on_task_cancelled)
        else:
            worker.signals.progress.connect(
                lambda pct, msg, tid=task_id: self._guarded(tid, self._on_task_progress, pct, msg)
            )
            worker.signals.cancelled.connect(
                lambda msg, tid=task_id: self._guarded(tid, self._on_task_cancelled, msg)
            )

    def _on_task_progress(self, percent: int, message: str) -> None:
        worker = self.active_worker
        if worker is None:
            return
        pct = max(0, min(100, int(percent)))
        if self.task_progress.maximum() == 0:
            self.task_progress.setRange(0, 100)
        self.task_progress.setValue(pct)
        if getattr(worker, "is_cancel_requested", False):
            text = f"{pct}% · 正在取消，等待当前步骤结束…"
        else:
            text = f"{pct}% · {message}" if message else f"{pct}%"
        self.task_state_label.setText(text)
        self.status_label.setText(text)

    def cancel_active_task(self) -> bool:
        """请求取消当前可取消的后台任务；返回是否已发出取消请求。"""
        worker = self.active_worker
        if worker is None or not getattr(worker, "cancellable", False):
            return False
        if worker.is_cancel_requested:
            return True
        worker.cancel()
        self.cancel_task_button.setEnabled(False)
        self.cancel_task_button.setText("正在取消…")
        message = "正在取消，当前步骤完成后将停止…"
        self.task_state_label.setText(message)
        self.status_label.setText(message)
        log_progress(log, "取消", "已请求取消后台任务，将在当前步骤结束后停止", level=logging.WARNING)
        return True

    def _on_task_cancelled(self, message: str) -> None:
        self.run_button.setEnabled(True)
        self._set_idle("任务已取消，可调整方案后重新执行")
        self.task_progress.setValue(0)
        log_progress(log, "取消", message or "任务已取消", level=logging.WARNING)

    def _set_busy(self, message, *, cancellable: bool = False):
        self._hide_progress_timer.stop()
        self.status_label.setText(message)
        self.task_state_label.setText(message)
        if cancellable:
            self.task_progress.setRange(0, 100)
            self.task_progress.setValue(0)
        else:
            self.task_progress.setRange(0, 0)
        self.task_progress.setVisible(True)
        self.cancel_task_button.setText("取消任务")
        self.cancel_task_button.setEnabled(cancellable)
        self.cancel_task_button.setVisible(cancellable)
        self.run_button.setEnabled(False)
        self.run_plan_button.setEnabled(False)
        self.plan_button.setEnabled(False)
        self.design_button.setEnabled(False)
        self.export_button.setEnabled(False)
        self.browse_button.setEnabled(False)
        self.recent_files_button.setEnabled(False)
        self.settings_button.setEnabled(False)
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
        self.cancel_task_button.setVisible(False)
        self.cancel_task_button.setEnabled(False)
        self.cancel_task_button.setText("取消任务")
        self.run_button.setEnabled(self._analysis_configuration_is_valid())
        self.plan_button.setEnabled(self.df is not None)
        self.design_button.setEnabled(True)
        self.export_button.setEnabled(self.last_result is not None)
        self.browse_button.setEnabled(True)
        self.recent_files_button.setEnabled(bool(self._recent_files))
        self.settings_button.setEnabled(True)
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
        self.explore_factor_search.setEnabled(enabled and has_profiles)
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
        if self.classic_factor_search is not None:
            self.classic_factor_search.setEnabled(enabled)
        if self.response_combo is not None:
            self.response_combo.setEnabled(enabled)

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
            self.cancel_active_task()
        self._save_user_prefs()
        self._hide_progress_timer.stop()
        self._spec_debounce_timer.stop()
        self._resize_render_timer.stop()
        log_progress(log, "退出", "工作台窗口已关闭")
        event.accept()


def main():
    setup_logging(console_level=logging.INFO)
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("AI 数据分析工作台")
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
