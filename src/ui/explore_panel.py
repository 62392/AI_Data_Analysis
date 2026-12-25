# -*- coding: utf-8 -*-
"""智能探索面板：全表体检、意图/变量驱动规划、推荐分析与自由图表勾选执行。"""
from __future__ import annotations

import logging

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import explorer, planner
from ..common import clean_label, log_progress
from .icons import vector_icon
from .widgets import CancellableWorker, CheckableFactorList, NoWheelComboBox, SoftPrimaryButton

log = logging.getLogger("workbench.ui")


class ExplorePanelMixin:
    """挂接在 ``QtWorkbench`` 上的「智能探索」标签页与规划/执行交互逻辑。"""

    def _build_explore_tab(self) -> QWidget:
        """构建「智能探索」标签页（顶部意图栏固定 + 中部纵向可滚 + 底部执行按钮固定）。"""
        explore_tab = QWidget()
        explore_outer = QVBoxLayout(explore_tab)
        explore_outer.setContentsMargins(2, 6, 2, 2)
        explore_outer.setSpacing(7)

        intent_row = QHBoxLayout()
        intent_row.setSpacing(7)
        self.intent_edit = QLineEdit()
        self.intent_edit.setMinimumHeight(34)
        self.intent_edit.setMinimumWidth(80)
        self.intent_edit.setPlaceholderText("输入目标，如：温度和机台对厚度的影响，规格 9.8~10.2")
        self.intent_edit.returnPressed.connect(self.apply_intent_plan)
        self.plan_button = QPushButton("智能规划")
        self.plan_button.setObjectName("secondaryButton")
        self.plan_button.setIcon(vector_icon("wand", "#4338ca", size=13))
        self.plan_button.setIconSize(QSize(13, 13))
        self.plan_button.setMinimumHeight(34)
        self.plan_button.setFixedWidth(98)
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

        self.explore_factor_search = QLineEdit()
        self.explore_factor_search.setObjectName("searchInput")
        self.explore_factor_search.setClearButtonEnabled(True)
        self.explore_factor_search.setPlaceholderText("搜索列名过滤候选因子…")
        self.explore_factor_search.setEnabled(False)
        factors_layout.addWidget(self.explore_factor_search)

        self.explore_factors_list = CheckableFactorList()
        self.explore_factors_list.setMinimumHeight(136)
        self.explore_factors_list.setMaximumHeight(260)
        self.explore_factors_list.itemSelectionChanged.connect(self._on_explore_vars_changed)
        self.explore_factor_search.textChanged.connect(self.explore_factors_list.apply_filter)
        factors_layout.addWidget(self.explore_factors_list)
        var_form.addRow("候选因子 / X（勾选多选，支持数值与分类列）", factors_box)

        self.explore_group_combo = NoWheelComboBox()
        self.explore_group_combo.setMinimumHeight(34)
        self.explore_group_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.explore_group_combo.setMinimumContentsLength(10)
        self.explore_group_combo.currentIndexChanged.connect(self._on_explore_vars_changed)
        var_form.addRow("分组 / 着色列（可选）", self.explore_group_combo)

        self.spec_toggle_btn = QPushButton("规格限与子组（可选）")
        self.spec_toggle_btn.setObjectName("sectionToggleBtn")
        self.spec_toggle_btn.setCheckable(True)
        self.spec_toggle_btn.setChecked(False)
        self.spec_toggle_btn.setIcon(vector_icon("chevron_right", "#64748b", active_color="#4338ca", size=13))
        self.spec_toggle_btn.setIconSize(QSize(13, 13))
        self.spec_toggle_btn.setToolTip("展开或收起 LSL / USL / 目标值与子组大小（做过程能力或控制图时填写）")
        self.spec_toggle_btn.toggled.connect(self.set_spec_expanded)

        spec_grid = QGridLayout()
        spec_grid.setContentsMargins(0, 4, 0, 0)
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
            field.setMinimumHeight(30)
            field.setMinimumWidth(60)
            field.textChanged.connect(self._on_spec_text_changed)
        spec_grid.addWidget(self.spec_lsl, 0, 0)
        spec_grid.addWidget(self.spec_usl, 0, 1)
        spec_grid.addWidget(self.spec_target, 1, 0)
        spec_grid.addWidget(self.spec_subgroup, 1, 1)
        self.spec_wrap = QWidget()
        self.spec_wrap.setLayout(spec_grid)
        self.spec_wrap.setVisible(False)
        spec_section = QWidget()
        spec_section_layout = QVBoxLayout(spec_section)
        spec_section_layout.setContentsMargins(0, 2, 0, 0)
        spec_section_layout.setSpacing(4)
        spec_section_layout.addWidget(self.spec_toggle_btn)
        spec_section_layout.addWidget(self.spec_wrap)
        var_form.addRow(spec_section)
        explore_layout.addLayout(var_form)

        self.plan_reason_label = QLabel("导入数据后，勾选变量或输入意图，系统将自动推荐分析方法与可选图表。")
        self.plan_reason_label.setObjectName("planReasonBox")
        self.plan_reason_label.setWordWrap(True)
        explore_layout.addWidget(self.plan_reason_label)

        ana_head = QHBoxLayout()
        ana_head.setContentsMargins(0, 2, 0, 0)
        ana_head.setSpacing(5)
        lbl_a = QLabel("推荐统计分析")
        lbl_a.setObjectName("sectionSubTitle")
        ana_head.addWidget(lbl_a, 1)
        self.reset_analyses_btn = QPushButton("推荐")
        self.reset_analyses_btn.setObjectName("miniButton")
        self.reset_analyses_btn.setToolTip("恢复系统推荐的分析项")
        self.reset_analyses_btn.clicked.connect(lambda: self._batch_toggle_plan("analyses", "recommended"))
        self.all_analyses_btn = QPushButton("全选")
        self.all_analyses_btn.setObjectName("miniButton")
        self.all_analyses_btn.clicked.connect(lambda: self._batch_toggle_plan("analyses", "all"))
        self.clear_analyses_btn = QPushButton("清空")
        self.clear_analyses_btn.setObjectName("miniButton")
        self.clear_analyses_btn.clicked.connect(lambda: self._batch_toggle_plan("analyses", "none"))
        for b in (self.reset_analyses_btn, self.all_analyses_btn, self.clear_analyses_btn):
            ana_head.addWidget(b, 0)
        explore_layout.addLayout(ana_head)
        self.plan_analyses_layout = QVBoxLayout()
        self.plan_analyses_layout.setSpacing(5)
        explore_layout.addLayout(self.plan_analyses_layout)

        chart_head = QHBoxLayout()
        chart_head.setContentsMargins(0, 2, 0, 0)
        chart_head.setSpacing(5)
        lbl_c = QLabel("自由探索图表")
        lbl_c.setObjectName("sectionSubTitle")
        chart_head.addWidget(lbl_c, 1)
        self.reset_charts_btn = QPushButton("推荐")
        self.reset_charts_btn.setObjectName("miniButton")
        self.reset_charts_btn.setToolTip("恢复系统推荐的图表项")
        self.reset_charts_btn.clicked.connect(lambda: self._batch_toggle_plan("charts", "recommended"))
        self.all_charts_btn = QPushButton("全选")
        self.all_charts_btn.setObjectName("miniButton")
        self.all_charts_btn.clicked.connect(lambda: self._batch_toggle_plan("charts", "all"))
        self.clear_charts_btn = QPushButton("清空")
        self.clear_charts_btn.setObjectName("miniButton")
        self.clear_charts_btn.clicked.connect(lambda: self._batch_toggle_plan("charts", "none"))
        for b in (self.reset_charts_btn, self.all_charts_btn, self.clear_charts_btn):
            chart_head.addWidget(b, 0)
        explore_layout.addLayout(chart_head)
        self.plan_charts_layout = QVBoxLayout()
        self.plan_charts_layout.setSpacing(5)
        explore_layout.addLayout(self.plan_charts_layout)
        explore_layout.addStretch(1)

        explore_scroll.setWidget(explore_inner)
        explore_outer.addWidget(explore_scroll, 1)

        self.run_plan_button = SoftPrimaryButton("执行所选方案", icon_name="play")
        self.run_plan_button.setMinimumHeight(40)
        self.run_plan_button.setToolTip("运行勾选的统计分析与探索图表 (Ctrl+Enter)")
        self.run_plan_button.setEnabled(False)
        self.run_plan_button.clicked.connect(self.start_smart_plan)
        btn_wrap = QHBoxLayout()
        btn_wrap.setContentsMargins(2, 2, 2, 4)
        btn_wrap.addWidget(self.run_plan_button)
        explore_outer.addLayout(btn_wrap)
        return explore_tab

    def set_spec_expanded(self, expanded: bool) -> None:
        """展开或收起「规格限与子组」高级区，并在紧凑窗口释放候选因子浏览空间。"""
        state = bool(expanded)
        self.spec_wrap.setVisible(state)
        self.spec_toggle_btn.blockSignals(True)
        self.spec_toggle_btn.setChecked(state)
        self.spec_toggle_btn.blockSignals(False)
        from .theme import is_dark_theme

        muted = "#94a3b8" if is_dark_theme() else "#64748b"
        act = "#a5b4fc" if is_dark_theme() else "#4338ca"
        self.spec_toggle_btn.setIcon(
            vector_icon("chevron_down" if state else "chevron_right", muted, active_color=act, size=13)
        )
        filled = sum(
            1
            for f in (self.spec_lsl, self.spec_usl, self.spec_target, self.spec_subgroup)
            if f.text().strip()
        )
        suffix = f"（已填 {filled} 项）" if filled else "（可选）"
        self.spec_toggle_btn.setText(f"规格限与子组{suffix}")

    def _batch_toggle_plan(self, kind: str, mode: str) -> None:
        if self._spec_debounce_timer.isActive():
            self._spec_debounce_timer.stop()
            self.refresh_smart_plan()
        items = self.plan_analysis_checks if kind == "analyses" else self.plan_chart_checks
        for box, spec in items:
            box.blockSignals(True)
            if mode == "all":
                box.setChecked(True)
            elif mode == "none":
                box.setChecked(False)
            else:
                box.setChecked(bool(spec.get("recommended")))
            box.blockSignals(False)
        self._update_plan_run_state()

    def _clear_layout_widgets(self, layout: QVBoxLayout) -> None:
        while layout.count():
            child = layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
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
            self.explore_factor_search.setEnabled(False)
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
        self.explore_factor_search.setEnabled(True)
        for btn_name in (
            "spec_toggle_btn",
            "reset_analyses_btn",
            "all_analyses_btn",
            "clear_analyses_btn",
            "reset_charts_btn",
            "all_charts_btn",
            "clear_charts_btn",
        ):
            btn = getattr(self, btn_name, None)
            if btn is not None:
                btn.setEnabled(True)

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
            if self.explore_factor_search.text():
                self.explore_factors_list.apply_filter(self.explore_factor_search.text())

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
        if self.last_result_kind == "analysis":
            self._invalidate_analysis_result()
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
        if hasattr(self, "spec_toggle_btn"):
            has_any = any(
                f.text().strip()
                for f in (self.spec_lsl, self.spec_usl, self.spec_target, self.spec_subgroup)
            )
            if has_any and not self.spec_wrap.isVisible():
                self.set_spec_expanded(True)
            else:
                filled = sum(
                    1
                    for f in (self.spec_lsl, self.spec_usl, self.spec_target, self.spec_subgroup)
                    if f.text().strip()
                )
                suffix = f"（已填 {filled} 项）" if filled else "（可选）"
                self.spec_toggle_btn.setText(f"规格限与子组{suffix}")
        if self._updating_explore:
            return
        if self.last_result_kind == "analysis":
            self._invalidate_analysis_result()
        self._spec_debounce_timer.start()

    def _on_explore_vars_changed(self, *_args):
        if self._updating_explore:
            return
        self._update_factors_count_label()
        if self.last_result_kind == "analysis":
            self._invalidate_analysis_result()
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
            any_spec = False
            for key, field in (
                ("lsl", self.spec_lsl),
                ("usl", self.spec_usl),
                ("target", self.spec_target),
                ("subgroup", self.spec_subgroup),
            ):
                val = plan["specs"].get(key)
                if val is not None:
                    field.setText(f"{val:g}")
                    any_spec = True
            if any_spec and hasattr(self, "set_spec_expanded"):
                self.set_spec_expanded(True)
        finally:
            self._updating_explore = False

        self._update_factors_count_label()
        if self.last_result_kind == "analysis":
            self._invalidate_analysis_result()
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

        task_id = self._next_task_id()
        self._set_busy(f"正在执行方案（{len(analyses)} 项分析 · {len(charts)} 张图表）…", cancellable=True)
        log_progress(
            log,
            "方案",
            f"提交智能探索任务：{len(analyses)} 项分析 · {len(charts)} 张图表（输出目录：{self.output_root}）",
        )
        worker = CancellableWorker(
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
        worker.signals.finished.connect(lambda res, tid=task_id: self._guarded(tid, self.analysis_finished, res))
        worker.signals.failed.connect(lambda err, tid=task_id: self._guarded(tid, self.analysis_failed, err))
        self._connect_cancellable(worker, task_id=task_id)
        self.active_worker = worker
        self.thread_pool.start(worker)
