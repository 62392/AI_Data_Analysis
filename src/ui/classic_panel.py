# -*- coding: utf-8 -*-
"""经典单方法面板：方法选择、变量角色映射、参数校验与单方法任务提交。"""
from __future__ import annotations

import math

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import analysis_core as core
from .. import doe_analysis
from ..common import clean_label
from .widgets import AnalysisWorker, CheckableFactorList, NoWheelComboBox, SoftPrimaryButton


class ClassicPanelMixin:
    """挂接在 ``QtWorkbench`` 上的「经典单方法」标签页与校验/执行逻辑。"""

    def _build_classic_tab(self) -> QWidget:
        """构建「经典单方法」标签页（纵向可滚，防多参数挤压）。"""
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
        classic_layout.addLayout(form)
        self.method_hint = QLabel()
        self.method_hint.setObjectName("muted")
        self.method_hint.setWordWrap(True)
        classic_layout.addWidget(self.method_hint)
        classic_layout.addStretch(1)

        classic_scroll.setWidget(classic_inner)
        classic_outer.addWidget(classic_scroll, 1)

        self.run_button = SoftPrimaryButton("运行分析", icon_name="play")
        self.run_button.setMinimumHeight(40)
        self.run_button.setToolTip("运行当前经典单方法统计分析 (Ctrl+Enter)")
        self.run_button.setEnabled(False)
        self.run_button.clicked.connect(self.start_analysis)
        btn_wrap = QHBoxLayout()
        btn_wrap.setContentsMargins(2, 2, 2, 4)
        btn_wrap.addWidget(self.run_button)
        classic_outer.addLayout(btn_wrap)
        self.validation_label = QLabel("请先导入数据文件，再配置分析方案。")
        self.validation_label.setObjectName("validationHint")
        self.validation_label.setWordWrap(True)
        classic_outer.addWidget(self.validation_label)
        return classic_tab

    def method_changed(self, label):
        method_was_selected = self.sender() is self.method_combo
        if self.last_result_kind == "analysis":
            self._invalidate_analysis_result()
        while self.selector_form.rowCount():
            self.selector_form.removeRow(0)
        self.column_selectors = []
        self.factor_list = None
        self.classic_factor_search = None
        self.response_combo = None
        spec = core.get_method(label)
        self.method_hint.setText(
            f"{spec.description}\n引擎：{spec.engine} · 需要 {spec.column_requirement()} 列"
        )
        if spec.n_columns is None:
            factor_wrap = QWidget()
            factor_vbox = QVBoxLayout(factor_wrap)
            factor_vbox.setContentsMargins(0, 0, 0, 0)
            factor_vbox.setSpacing(5)
            self.classic_factor_search = QLineEdit()
            self.classic_factor_search.setObjectName("searchInput")
            self.classic_factor_search.setClearButtonEnabled(True)
            self.classic_factor_search.setPlaceholderText("搜索列名过滤因子…")
            self.factor_list = CheckableFactorList()
            self.factor_list.setMinimumHeight(110)
            self.factor_list.setMaximumHeight(200)
            self.classic_factor_search.textChanged.connect(self.factor_list.apply_filter)
            factor_vbox.addWidget(self.classic_factor_search)
            factor_vbox.addWidget(self.factor_list)

            self.response_combo = NoWheelComboBox()
            self.response_combo.setMinimumHeight(34)
            self.response_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.response_combo.setMinimumContentsLength(14)
            roles = spec.column_roles
            factor_role = roles[0] if len(roles) >= 1 else "因子列（多选）"
            resp_role = roles[1] if len(roles) >= 2 else "响应变量"
            self.selector_form.addRow(factor_role, factor_wrap)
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

    @staticmethod
    def _allows_category_factors(spec) -> bool:
        return bool(
            spec.column_kinds
            and any(str(k).startswith("auto") or k == "category" for k in spec.column_kinds[:-1])
        )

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
            allow_cat = self._allows_category_factors(spec)
            for index, (label, is_numeric) in enumerate(col_meta):
                if is_numeric or allow_cat:
                    item = QListWidgetItem(label)
                    item.setData(Qt.ItemDataRole.UserRole, index)
                    self.factor_list.addItem(item)
                if is_numeric:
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
                    non_id_positions = [
                        i
                        for i in range(self.response_combo.count())
                        if not profile_by_idx.get(self.response_combo.itemData(i), {}).get("is_id_like", False)
                    ]
                    self.response_combo.setCurrentIndex(
                        non_id_positions[-1] if non_id_positions else self.response_combo.count() - 1
                    )
            if self.classic_factor_search is not None and self.classic_factor_search.text():
                self.factor_list.apply_filter(self.classic_factor_search.text())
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
                if self._allows_category_factors(spec):
                    return f"至少选择 {min_factors} 个自变量/因子列（支持数值与分类列）。"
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
        task_id = self._next_task_id()
        self._set_busy("正在分析数据…", cancellable=True)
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
        worker.signals.finished.connect(lambda res, tid=task_id: self._guarded(tid, self.analysis_finished, res))
        worker.signals.failed.connect(lambda err, tid=task_id: self._guarded(tid, self.analysis_failed, err))
        self._connect_cancellable(worker, task_id=task_id)
        self.active_worker = worker
        self.thread_pool.start(worker)

    def select_doe_analysis(self):
        if self.df is None:
            self.status_label.setText("请先选择数据文件")
            return
        self.mode_tabs.setCurrentIndex(1)
        self.method_combo.setCurrentText("DOE 试验分析")
        self._focus_analysis()
