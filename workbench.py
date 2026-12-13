# -*- coding: utf-8 -*-
"""AI 数据分析工作台（桌面 GUI）。

职责边界：只做"选文件 → 选列/方法 → 触发分析 → 展示结果"，
统计计算、Minitab 通信、出图、报告全部在 src/analysis_core.py 中完成。
新增分析方法时不需要改这个文件（见 src/methods.py 的注册表）。

支持单列方法（描述统计、正态性检验）和双列方法（相关性分析、回归分析）：
方法需要几列由注册表里的 ``n_columns`` 决定，"第二列"下拉框会自动启用/禁用。

旧版 Tk 启动：python ai_workbench_tk.py（也可直接运行本文件）
"""
from __future__ import annotations

import logging
import math
import os
import queue
import re
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from src import analysis_core as core  # noqa: E402
from src import doe  # noqa: E402
from src import doe_analysis  # noqa: E402
from src.common import format_metric_value, setup_logging  # noqa: E402
from src.export import export_report  # noqa: E402
from src.interpret import format_interpretation_text  # noqa: E402

APP_TITLE = "AI 自动化数据分析工作台"
PREVIEW_COLUMNS = 8
PREVIEW_ROWS = 50


class WorkbenchApp:
    """主窗口。所有耗时操作放在后台线程，界面通过队列轮询更新。"""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.file_var = tk.StringVar(value="尚未选择 Excel 文件")
        self.status_var = tk.StringVar(value="系统状态：等待选择 Excel 文件")
        self.alpha_var = tk.StringVar(value="0.05")
        self.visible_var = tk.BooleanVar(value=False)
        self.method_hint_var = tk.StringVar(value="")
        self.param_var = tk.StringVar(value="")
        self.param_hint_var = tk.StringVar(value="")

        self._file: str | None = None
        self._sheet: str | None = None
        self._df: pd.DataFrame | None = None
        self._scope_df: pd.DataFrame | None = None
        self._row_filters: list[dict] = []
        self._column_map: dict[str, int] = {}
        self._role_labels: list[ttk.Label] = []
        self._last_run_dir: str | None = None
        self._last_result: dict | None = None
        self._busy = False
        self._queue: queue.Queue | None = None
        self._run_button: ttk.Button | None = None
        self._open_button: ttk.Button | None = None
        self._export_button: ttk.Button | None = None
        self._text: tk.Text | None = None

        self._build()

    # ------------------------------------------------------------------
    # 界面搭建
    # ------------------------------------------------------------------
    def _build(self) -> None:
        self.root.title(APP_TITLE)
        self.root.geometry("1320x900")
        self.root.minsize(1120, 760)
        self._configure_style()
        self.root.configure(bg="#F3F6FA")

        header = tk.Frame(self.root, bg="#14263D", height=104)
        header.pack(fill="x")
        header.pack_propagate(False)
        tk.Label(
            header, text=APP_TITLE, bg="#14263D", fg="#F8FAFC",
            font=("Microsoft YaHei UI", 21, "bold"), anchor="w",
        ).pack(anchor="w", padx=28, pady=(17, 2))
        tk.Label(
            header, text="从数据范围到分析结论，清楚选择、可靠复现",
            bg="#14263D", fg="#B9C9DB", font=("Microsoft YaHei UI", 10), anchor="w",
        ).pack(anchor="w", padx=30)

        main = ttk.Frame(self.root, padding=(22, 16, 22, 12), style="App.TFrame")
        main.pack(fill="both", expand=True)

        # 1. 数据文件
        file_frame = ttk.LabelFrame(
            main, text=" 01  数据源与范围 ", padding=(14, 10), style="Card.TLabelframe"
        )
        file_frame.pack(fill="x", pady=(0, 10))
        ttk.Label(
            file_frame, textvariable=self.file_var, wraplength=760, style="Muted.TLabel"
        ).pack(
            side="left", padx=8, fill="x", expand=True
        )
        ttk.Button(file_frame, text="浏览 Excel 文件", command=self.choose_file).pack(
            side="right", padx=6
        )
        ttk.Button(file_frame, text="生成 DOE 设计", command=self.open_doe_dialog).pack(
            side="right", padx=6
        )
        ttk.Button(
            file_frame, text="DOE 数据分析", command=self.open_doe_analysis_dialog
        ).pack(side="right", padx=6)
        self._scope_button = ttk.Button(
            file_frame, text="筛选数据范围", command=self.open_scope_dialog, state="disabled"
        )
        self._scope_button.pack(side="right", padx=6)

        # 2. 分析设置
        setting = ttk.LabelFrame(
            main, text=" 02  分析方案 ", padding=(14, 10), style="Card.TLabelframe"
        )
        setting.pack(fill="x", pady=(0, 10))

        ttk.Label(setting, text="工作表：").grid(row=0, column=0, padx=4, pady=4)
        self.sheet_combo = ttk.Combobox(setting, state="readonly", width=14)
        self.sheet_combo.grid(row=0, column=1, padx=4, pady=4)
        self.sheet_combo.bind("<<ComboboxSelected>>", self.load_sheet)

        self._role_labels = []
        for text, column in (("数据列 1：", 2), ("数据列 2：", 4), ("数据列 3：", 6)):
            label = ttk.Label(setting, text=text)
            label.grid(row=0, column=column, padx=4, pady=4)
            self._role_labels.append(label)
        self.column_combo = ttk.Combobox(setting, state="readonly", width=20)
        self.column_combo.grid(row=0, column=3, padx=4, pady=4)

        self.column2_combo = ttk.Combobox(setting, state="disabled", width=20)
        self.column2_combo.grid(row=0, column=5, padx=4, pady=4)

        self.column3_combo = ttk.Combobox(setting, state="disabled", width=20)
        self.column3_combo.grid(row=0, column=7, padx=4, pady=4)

        ttk.Label(setting, text="分析方法：").grid(row=1, column=0, padx=4, pady=(4, 2))
        self.method_combo = ttk.Combobox(
            setting,
            state="readonly",
            width=20,
            values=[item["label"] for item in core.supported_methods()],
        )
        self.method_combo.grid(row=1, column=1, padx=4, pady=(4, 2), sticky="w")
        self.method_combo.current(0)
        self.method_combo.bind("<<ComboboxSelected>>", self._on_method_change)

        ttk.Label(setting, text="α：").grid(row=1, column=2, padx=4, pady=(4, 2))
        ttk.Entry(setting, textvariable=self.alpha_var, width=6).grid(
            row=1, column=3, padx=4, pady=(4, 2), sticky="w"
        )

        ttk.Checkbutton(
            setting, text="显示 Minitab 窗口（调试用）", variable=self.visible_var
        ).grid(row=1, column=4, columnspan=2, padx=4, pady=(4, 2), sticky="w")

        self._run_button = ttk.Button(
            setting, text="开始分析", command=self.start_analysis, style="Primary.TButton"
        )
        self._run_button.grid(row=1, column=6, padx=6, pady=(4, 2))
        self._open_button = ttk.Button(
            setting,
            text="打开报告目录",
            command=self.open_report_dir,
            state="disabled",
        )
        self._open_button.grid(row=1, column=7, padx=4, pady=(4, 2))
        self._export_button = ttk.Button(
            setting,
            text="导出报告",
            command=self.open_export_dialog,
            state="disabled",
        )
        self._export_button.grid(row=1, column=8, padx=4, pady=(4, 2))

        ttk.Label(setting, text="参数：").grid(row=2, column=0, padx=4, pady=(2, 4))
        self.param_entry = ttk.Entry(
            setting, textvariable=self.param_var, width=34, state="disabled"
        )
        self.param_entry.grid(
            row=2, column=1, columnspan=4, padx=4, pady=(2, 4), sticky="w"
        )
        ttk.Label(
            setting,
            textvariable=self.param_hint_var,
            foreground="#777777",
            wraplength=520,
        ).grid(row=2, column=5, columnspan=3, padx=4, pady=(2, 4), sticky="w")

        self.method_hint = ttk.Label(
            setting,
            textvariable=self.method_hint_var,
            foreground="#555555",
            wraplength=1000,
        )
        self.method_hint.grid(
            row=3, column=0, columnspan=9, padx=4, pady=(0, 2), sticky="w"
        )

        # 3. 数据预览
        preview = ttk.LabelFrame(
            main,
            text=f" 03  当前范围预览（最多 {PREVIEW_ROWS} 行） ",
            padding=(12, 8),
            style="Card.TLabelframe",
        )
        preview.pack(fill="both", expand=True, pady=5)
        tree_frame = ttk.Frame(preview)
        tree_frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tree_frame, columns=(), show="headings", height=8)
        self.tree.tag_configure("even", background="#FFFFFF")
        self.tree.tag_configure("odd", background="#F5F8FC")
        y_scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=y_scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        y_scroll.pack(side="right", fill="y")

        # 4. 分析结果
        result_frame = ttk.LabelFrame(
            main, text=" 04  分析结果与解读 ", padding=(12, 8), style="Card.TLabelframe"
        )
        result_frame.pack(fill="both", expand=True, pady=(0, 5))
        text_frame = ttk.Frame(result_frame)
        text_frame.pack(fill="both", expand=True)
        self._text = tk.Text(
            text_frame,
            height=14,
            font=("Microsoft YaHei UI", 10),
            wrap="word",
            state="disabled",
            background="#FBFCFE",
            foreground="#1E293B",
            relief="flat",
            padx=14,
            pady=12,
            insertbackground="#0F766E",
            selectbackground="#CDEFE8",
            selectforeground="#102A2A",
        )
        self._text.tag_configure(
            "result-title",
            font=("Microsoft YaHei UI", 13, "bold"),
            foreground="#12304A",
            spacing3=7,
        )
        self._text.tag_configure(
            "result-section",
            font=("Microsoft YaHei UI", 10, "bold"),
            foreground="#0F766E",
            spacing1=10,
            spacing3=4,
        )
        self._text.tag_configure("result-meta", foreground="#64748B")
        text_scroll = ttk.Scrollbar(
            text_frame, orient="vertical", command=self._text.yview
        )
        self._text.configure(yscrollcommand=text_scroll.set)
        self._text.pack(side="left", fill="both", expand=True)
        text_scroll.pack(side="right", fill="y")
        self._set_text("等待执行分析任务...")

        # 状态栏
        ttk.Label(
            self.root, textvariable=self.status_var, style="Status.TLabel", anchor="w"
        ).pack(side="bottom", fill="x")

        self._on_method_change()

    # ------------------------------------------------------------------
    # 数据加载
    # ------------------------------------------------------------------
    def choose_file(self) -> None:
        path = filedialog.askopenfilename(
            title="选择 Excel 文件",
            filetypes=[("Excel 文件", "*.xlsx *.xlsm"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            sheets = core.list_sheets(path)
        except core.AnalysisError as exc:
            messagebox.showerror("读取失败", str(exc))
            return

        self._file = path
        self._sheet = None
        self._df = None
        self._scope_df = None
        self._row_filters = []
        self._scope_button.configure(text="筛选数据范围", state="disabled")
        self.file_var.set("文件：" + os.path.basename(path) + "    " + path)
        self.sheet_combo["values"] = sheets
        if sheets:
            self.sheet_combo.current(0)
        self.load_sheet()

    def load_sheet(self, event=None) -> None:
        if not self._file:
            return
        sheet = self.sheet_combo.get()
        if not sheet:
            return
        if self._sheet is not None and self._sheet != sheet:
            self._row_filters = []
        try:
            self._df = core.read_sheet(self._file, sheet)
        except core.AnalysisError as exc:
            messagebox.showerror("读取失败", str(exc))
            return

        self._sheet = sheet
        self._scope_df = self._df.copy()
        self._scope_button.configure(state="normal", text="筛选数据范围")
        self._column_map = {}
        items = []
        for index in range(self._df.shape[1]):
            series = self._df.iloc[:, index]
            numeric = pd.to_numeric(series, errors="coerce")
            valid = int(numeric.notna().sum())
            name = str(self._df.columns[index])
            if valid > 0:
                label = f"{index + 1} - {name}（有效数值 {valid}）"
            elif series.notna().any():
                categories = int(series.dropna().astype(str).nunique())
                label = f"{index + 1} - {name}（分类，{categories} 类）"
            else:
                label = f"{index + 1} - {name}（空列）"
            items.append(label)
            self._column_map[label] = index

        self.column_combo["values"] = items
        self.column2_combo["values"] = items
        self.column3_combo["values"] = items
        if items:
            self.column_combo.current(0)
            self.column2_combo.current(1 if len(items) > 1 else 0)
            self.column3_combo.current(2 if len(items) > 2 else 0)

        self._load_preview()
        self.status_var.set(
            f"工作表：{sheet} | 数据行数：{len(self._scope_df)} / {len(self._df)} | "
            f"列数：{self._df.shape[1]}"
        )

    def open_scope_dialog(self) -> None:
        if self._df is not None:
            DataScopeDialog(self)

    def _apply_scope(self, filters: list[dict]) -> bool:
        try:
            scoped = core.apply_row_filters(self._df, filters)
        except core.AnalysisError as exc:
            messagebox.showerror("筛选条件无效", str(exc))
            return False
        if scoped.empty:
            messagebox.showwarning("没有匹配数据", "当前筛选条件没有匹配的数据行。")
            return False
        self._row_filters = filters
        self._scope_df = scoped
        self._load_preview()
        self.status_var.set(
            f"工作表：{self._sheet} | 当前范围：{len(scoped)} / {len(self._df)} 行 | "
            f"列数：{self._df.shape[1]}"
        )
        self._scope_button.configure(
            text=f"筛选数据范围（{len(scoped)}/{len(self._df)}）"
        )
        return True

    def _load_preview(self) -> None:
        self.tree.delete(*self.tree.get_children())
        if self._df is None:
            return
        frame = self._scope_df if self._scope_df is not None else self._df
        columns = list(frame.columns[:PREVIEW_COLUMNS])
        self.tree["columns"] = [f"c{i}" for i in range(len(columns))]
        for index, name in enumerate(columns):
            key = f"c{index}"
            self.tree.heading(key, text=str(name))
            self.tree.column(key, width=130, anchor="center")
        for row_index, row in enumerate(
            frame.head(PREVIEW_ROWS).itertuples(index=False)
        ):
            values = ["" if value is None else str(value) for value in row[: len(columns)]]
            tag = "even" if row_index % 2 == 0 else "odd"
            self.tree.insert("", "end", values=values, tags=(tag,))

    def _on_method_change(self, event=None) -> None:
        label = self.method_combo.get()
        try:
            spec = core.get_method(label)
        except KeyError:
            return
        if spec.n_columns is None:
            # 可变列数方法（DOE 分析）通过独立对话框选列
            self.column_combo.configure(state="disabled")
            self.column2_combo.configure(state="disabled")
            self.column3_combo.configure(state="disabled")
        else:
            self.column_combo.configure(state="readonly")
            if spec.n_columns >= 2:
                self.column2_combo.configure(state="readonly")
            else:
                self.column2_combo.configure(state="disabled")
            if spec.n_columns >= 3:
                self.column3_combo.configure(state="readonly")
            else:
                self.column3_combo.configure(state="disabled")

        if spec.params:
            self.param_entry.configure(state="normal")
            hint_parts = []
            default_parts = []
            for key, default, text in spec.params:
                if default is None or (
                    isinstance(default, float) and math.isnan(default)
                ):
                    kind = "必填" if default is None else "可选"
                    hint_parts.append(f"{key}（{kind}）")
                    default_parts.append(f"{key}=")
                else:
                    hint_parts.append(f"{key}={default:g}（{text}）")
                    default_parts.append(f"{key}={default:g}")
            self.param_hint_var.set("参数格式 key=value：" + "、".join(hint_parts))
            if not self.param_var.get().strip():
                self.param_var.set(", ".join(default_parts))
        else:
            self.param_entry.configure(state="disabled")
            self.param_var.set("")
            self.param_hint_var.set("（该方法无需额外参数）")

        self.method_hint_var.set(
            f"{spec.description}（引擎：{spec.engine}，需要 {spec.column_requirement()}）"
        )
        for index, role_label in enumerate(self._role_labels):
            role = (
                spec.column_roles[index]
                if index < len(spec.column_roles)
                else f"分析列 {index + 1}"
            )
            role_label.configure(text=role + "：")

    # ------------------------------------------------------------------
    # 分析执行
    # ------------------------------------------------------------------
    def start_analysis(self) -> None:
        if self._busy:
            return
        if not self._file or not self._sheet:
            messagebox.showwarning("提示", "请先选择 Excel 文件和工作表")
            return

        method = self.method_combo.get()
        try:
            spec = core.get_method(method)
        except KeyError as exc:
            messagebox.showerror("提示", str(exc))
            return
        if spec.n_columns is None:
            # 可变列数方法（DOE 分析）改用专用对话框选因子与响应列
            self.open_doe_analysis_dialog()
            return

        label = self.column_combo.get()
        if label not in self._column_map:
            messagebox.showwarning("提示", "请选择分析数据列")
            return

        try:
            alpha = float(self.alpha_var.get())
        except ValueError:
            messagebox.showwarning("提示", "显著性水平 α 必须是数字，例如 0.05")
            return
        if not 0.0 < alpha < 1.0:
            messagebox.showwarning("提示", "显著性水平 α 必须在 0 和 1 之间")
            return

        combos = [self.column_combo, self.column2_combo, self.column3_combo]
        columns = []
        for position in range(spec.n_columns):
            column_label = combos[position].get()
            if column_label not in self._column_map:
                messagebox.showwarning(
                    "提示",
                    f"该方法需要 {spec.n_columns} 列数据，请选择数据列 {position + 1}",
                )
                return
            index = self._column_map[column_label]
            if index in columns:
                messagebox.showwarning("提示", "所选的数据列不能重复")
                return
            columns.append(index)

        # 解析方法参数（key=value，逗号/空格分隔）
        method_params = {}
        if spec.params:
            raw = self.param_var.get().strip()
            for part in re.split(r"[,，\s]+", raw):
                if not part:
                    continue
                if "=" not in part:
                    messagebox.showwarning(
                        "提示", f"参数格式应为 key=value，收到：{part}"
                    )
                    return
                key, value = part.split("=", 1)
                if value.strip() == "":
                    continue
                try:
                    method_params[key.strip()] = float(value)
                except ValueError:
                    messagebox.showwarning(
                        "提示", f"参数 {key.strip()} 的值必须是数字，收到：{value}"
                    )
                    return

        visible = self.visible_var.get()
        self._busy = True
        if self._run_button is not None:
            self._run_button.configure(state="disabled")
        self.status_var.set("正在执行分析，请稍候...")
        self._queue = queue.Queue()

        thread = threading.Thread(
            target=self._worker,
            args=(columns, method, alpha, visible, method_params, list(self._row_filters), self._queue),
            daemon=True,
        )
        thread.start()
        self.root.after(150, self._poll_queue)

    def _worker(self, columns, method, alpha, visible, method_params, row_filters, out_queue) -> None:
        try:
            result = core.run_analysis(
                file=self._file,
                sheet=self._sheet,
                columns=columns,
                method=method,
                alpha=alpha,
                visible=visible,
                params=method_params,
                row_filters=row_filters,
            )
            out_queue.put(("ok", result))
        except Exception as exc:  # noqa: BLE001 - 交给界面展示
            out_queue.put(("err", exc))

    def _poll_queue(self) -> None:
        if self._queue is None:
            return
        try:
            kind, payload = self._queue.get_nowait()
        except queue.Empty:
            self.root.after(150, self._poll_queue)
            return

        self._busy = False
        if self._run_button is not None:
            self._run_button.configure(state="normal")

        if kind == "ok":
            self._show_result(payload)
            self.status_var.set("分析完成")
        else:
            self.status_var.set("分析失败")
            messagebox.showerror(
                "分析失败", f"{type(payload).__name__}\n\n{payload}"
            )

    def _show_result(self, result: dict) -> None:
        self._last_result = result
        self._last_run_dir = result.get("run_dir")
        if self._open_button is not None and self._last_run_dir:
            self._open_button.configure(state="normal")
        if self._export_button is not None and self._last_run_dir:
            self._export_button.configure(state="normal")

        input_info = result.get("input", {})
        lines = [
            "=" * 60,
            f"分析完成：{result.get('method')}（{result.get('engine')}）",
            "=" * 60,
            f"文件：{input_info.get('file')}",
            f"工作表：{input_info.get('sheet')}",
            f"分析列：{'、'.join(map(str, input_info.get('columns', [])))}",
            f"有效样本量：{input_info.get('n')}",
            f"耗时：{result.get('duration_sec')} 秒",
        ]
        row_filters = input_info.get("row_filters") or []
        if row_filters:
            rendered = []
            for rule in row_filters:
                column = rule.get("column_name") or f"第{int(rule.get('column', 0)) + 1}列"
                value = rule.get("value")
                rendered.append(
                    f"{column} {rule.get('operator', '')}"
                    + (f" {value}" if value not in (None, "") else "")
                )
            lines.append("筛选条件：" + "；".join(rendered))
        method_params = result.get("params") or {}
        shown_params = {
            key: value for key, value in method_params.items() if value is not None
        }
        if shown_params:
            lines.append(
                "方法参数："
                + "、".join(f"{key}={value:g}" for key, value in shown_params.items())
            )
        lines += [
            "",
            "---------- 统计结果 ----------",
        ]
        for name, value in (result.get("metrics") or {}).items():
            lines.append(f"{name}：{format_metric_value(value)}")

        lines += ["", "---------- 结论 ----------", str(result.get("conclusion") or "")]

        interpretation_text = format_interpretation_text(
            result.get("interpretation") or {}
        )
        if interpretation_text:
            lines += [
                "",
                "---------- AI 解读与建议 ----------",
                interpretation_text,
            ]

        charts = result.get("charts") or []
        if charts:
            lines += ["", "---------- 图表 ----------"]
            lines += [str(chart) for chart in charts]

        if result.get("report_md"):
            lines += ["", "---------- 报告 ----------", str(result["report_md"])]
        self._set_text("\n".join(lines))

    def open_report_dir(self) -> None:
        if self._last_run_dir and os.path.isdir(self._last_run_dir):
            os.startfile(self._last_run_dir)  # noqa: S606 - Windows 平台专用

    def open_export_dialog(self) -> None:
        if not self._last_result:
            messagebox.showwarning("提示", "请先完成一次分析或 DOE 设计")
            return
        ExportDialog(self)

    def open_doe_dialog(self) -> None:
        DoEDesignDialog(self)

    def open_doe_analysis_dialog(self) -> None:
        if not self._file:
            messagebox.showwarning("提示", "请先选择 Excel 文件")
            return
        DoEAnalysisDialog(self)

    def show_doe_result(self, result: dict) -> None:
        self._last_result = result
        self._last_run_dir = result.get("run_dir")
        if self._open_button is not None and self._last_run_dir:
            self._open_button.configure(state="normal")
        if self._export_button is not None and self._last_run_dir:
            self._export_button.configure(state="normal")
        lines = ["=" * 60, "DOE 试验设计已生成", "=" * 60]
        for key, value in (result.get("summary") or {}).items():
            lines.append(f"{key}：{value}")
        lines.append("因子：" + "、".join(result.get("factor_names") or []))
        lines.append("")
        lines.append("运行表 Excel：" + str(result.get("xlsx_path")))
        lines.append("设计说明：" + str(result.get("report_md")))
        self._set_text("\n".join(lines))
        self.status_var.set("DOE 设计已生成")

    def on_close(self) -> None:
        """关闭窗口：Minitab 清理已在每次分析结束时完成，这里直接退出进程。

        入口使用 ``os._exit`` 是刻意为之：Minitab 的"是否保存项目"弹窗在隐藏
        窗口时不可见，可能阻塞解释器退出；分析结束时已自动另存消除弹窗，
        这里再兜底一次，详见 README「设计要点与坑」。
        """
        if self._busy and not messagebox.askyesno(
            "确认退出", "分析仍在进行中，现在退出会中断本次分析。确定退出吗？"
        ):
            return
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        try:
            logging.shutdown()
        except Exception:  # noqa: BLE001
            pass
        os._exit(0)

    # ------------------------------------------------------------------
    def _set_text(self, content: str) -> None:
        if self._text is None:
            return
        self._text.configure(state="normal")
        self._text.delete("1.0", "end")
        meta_prefixes = (
            "文件：", "工作表：", "分析列：", "有效样本量：", "耗时：", "筛选条件："
        )
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("分析完成：") or stripped == "DOE 试验设计已生成":
                self._text.insert("end", line + "\n", "result-title")
            elif stripped.startswith("----------"):
                self._text.insert("end", line + "\n", "result-section")
            elif stripped.startswith(meta_prefixes):
                self._text.insert("end", line + "\n", "result-meta")
            else:
                self._text.insert("end", line + "\n")
        self._text.configure(state="disabled")

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("App.TFrame", background="#F3F6FA")
        style.configure("TFrame", background="#F3F6FA")
        style.configure(
            "TLabel", background="#FFFFFF", foreground="#1E293B",
            font=("Microsoft YaHei UI", 9),
        )
        style.configure("Muted.TLabel", background="#FFFFFF", foreground="#526579")
        style.configure(
            "Card.TLabelframe", background="#FFFFFF", bordercolor="#D8E1EC",
            relief="solid", borderwidth=1,
        )
        style.configure(
            "Card.TLabelframe.Label", background="#FFFFFF", foreground="#19344F",
            font=("Microsoft YaHei UI", 10, "bold"),
        )
        style.configure(
            "TButton", font=("Microsoft YaHei UI", 9), padding=(10, 6),
            background="#E8EEF5", foreground="#20364D", bordercolor="#D4DEE9",
        )
        style.map(
            "TButton", background=[("active", "#DDE7F1"), ("disabled", "#EDF1F5")],
            foreground=[("disabled", "#8795A5")],
        )
        style.configure(
            "Primary.TButton", background="#0F766E", foreground="#FFFFFF",
            bordercolor="#0F766E", font=("Microsoft YaHei UI", 9, "bold"),
            padding=(13, 7),
        )
        style.map(
            "Primary.TButton",
            background=[("active", "#0B5D57"), ("disabled", "#9CBAB7")],
            foreground=[("disabled", "#F5FAF9")],
        )
        style.configure("TEntry", padding=5, fieldbackground="#FFFFFF", bordercolor="#CBD5E1")
        style.configure(
            "TCombobox", padding=5, fieldbackground="#FFFFFF", background="#FFFFFF",
            bordercolor="#CBD5E1",
        )
        style.map(
            "TCombobox", fieldbackground=[("readonly", "#FFFFFF")],
            selectbackground=[("readonly", "#E6F3F1")],
        )
        style.configure(
            "Treeview", rowheight=27, background="#FFFFFF", fieldbackground="#FFFFFF",
            foreground="#1E293B", bordercolor="#D8E1EC",
            font=("Microsoft YaHei UI", 9),
        )
        style.configure(
            "Treeview.Heading", background="#EAF0F6", foreground="#31465B",
            font=("Microsoft YaHei UI", 9, "bold"), padding=(7, 7), relief="flat",
        )
        style.map(
            "Treeview", background=[("selected", "#CDEFE8")],
            foreground=[("selected", "#123B37")],
        )
        style.map("Treeview.Heading", background=[("active", "#DDE7F0")])
        style.configure(
            "Status.TLabel", background="#E8EEF5", foreground="#526579",
            padding=(16, 7), font=("Microsoft YaHei UI", 9),
        )


class DataScopeDialog:
    """数据行筛选器；多个条件按 AND 合并。"""

    OPERATORS = ("等于", "不等于", "包含", ">", ">=", "<", "<=", "为空", "非空")

    def __init__(self, app: WorkbenchApp):
        self.app = app
        self.window = tk.Toplevel(app.root)
        self.window.title("选择分析数据范围")
        self.window.transient(app.root)
        self.window.grab_set()
        self.window.geometry("700x440")
        self.labels = [
            f"{index + 1} · {name}" for index, name in enumerate(app._df.columns)
        ]
        self.rows = []

        ttk.Label(
            self.window,
            text="设置行筛选条件。多个条件同时满足（AND）；不添加条件表示使用全部数据。",
            wraplength=660,
        ).pack(fill="x", padx=14, pady=(14, 8))
        header = ttk.Frame(self.window)
        header.pack(fill="x", padx=14)
        for text, width in (("列", 28), ("条件", 12), ("值", 22)):
            ttk.Label(header, text=text, width=width).pack(side="left", padx=2)
        self.rules_frame = ttk.Frame(self.window)
        self.rules_frame.pack(fill="x", padx=14, pady=4)
        controls = ttk.Frame(self.window)
        controls.pack(fill="x", padx=14, pady=4)
        ttk.Button(controls, text="＋ 添加条件", command=self._add_rule).pack(side="left")
        ttk.Button(controls, text="预览匹配行数", command=self._preview).pack(side="left", padx=8)
        self.preview_var = tk.StringVar(value=f"当前数据：{len(app._df)} 行")
        ttk.Label(controls, textvariable=self.preview_var).pack(side="left", padx=8)

        footer = ttk.Frame(self.window)
        footer.pack(side="bottom", fill="x", padx=14, pady=14)
        ttk.Button(footer, text="取消", command=self.window.destroy).pack(side="right")
        ttk.Button(footer, text="应用范围", command=self._apply).pack(side="right", padx=8)
        ttk.Button(footer, text="清除条件", command=self._clear).pack(side="left")

        for rule in app._row_filters:
            self._add_rule(rule)
        if not self.rows:
            self._add_rule()
        self._preview()

    def _add_rule(self, rule=None):
        row = ttk.Frame(self.rules_frame)
        row.pack(fill="x", pady=2)
        col_var = tk.StringVar()
        op_var = tk.StringVar(value="等于")
        value_var = tk.StringVar()
        col_combo = ttk.Combobox(row, textvariable=col_var, values=self.labels, state="readonly", width=27)
        col_combo.pack(side="left", padx=2)
        op_combo = ttk.Combobox(row, textvariable=op_var, values=self.OPERATORS, state="readonly", width=11)
        op_combo.pack(side="left", padx=2)
        value_entry = ttk.Entry(row, textvariable=value_var, width=23)
        value_entry.pack(side="left", padx=2)
        row_data = {"frame": row, "column": col_var, "operator": op_var, "value": value_var, "entry": value_entry}
        self.rows.append(row_data)
        if rule:
            index = int(rule.get("column", 0))
            if 0 <= index < len(self.labels):
                col_var.set(self.labels[index])
            op_var.set(rule.get("operator", "等于"))
            value_var.set(str(rule.get("value", "")))
        elif self.labels:
            col_combo.current(0)
        op_combo.bind("<<ComboboxSelected>>", lambda _event, data=row_data: self._toggle_value(data))
        ttk.Button(row, text="移除", command=lambda data=row_data: self._remove_rule(data)).pack(side="left", padx=4)
        self._toggle_value(row_data)

    def _toggle_value(self, row):
        row["entry"].configure(state="disabled" if row["operator"].get() in ("为空", "非空") else "normal")

    def _remove_rule(self, row):
        row["frame"].destroy()
        self.rows.remove(row)
        self._preview()

    def _read_rules(self):
        rules = []
        for row in self.rows:
            label = row["column"].get()
            if not label:
                continue
            index = self.labels.index(label)
            rules.append({
                "column": index,
                "column_name": str(self.app._df.columns[index]),
                "operator": row["operator"].get(),
                "value": row["value"].get().strip(),
            })
        return rules

    def _preview(self):
        try:
            scoped = core.apply_row_filters(self.app._df, self._read_rules())
        except core.AnalysisError as exc:
            self.preview_var.set(str(exc))
            return
        self.preview_var.set(f"匹配 {len(scoped)} / {len(self.app._df)} 行")

    def _apply(self):
        if self.app._apply_scope(self._read_rules()):
            self.window.destroy()
            return True
        return False

    def _clear(self):
        for row in list(self.rows):
            self._remove_rule(row)
        self._preview()


class ExportDialog:
    """报告导出对话框：勾选 Word / Excel / PDF，后台导出到报告目录。"""

    LABELS = {
        "docx": "Word（.docx）",
        "xlsx": "Excel（.xlsx）",
        "pdf": "PDF（.pdf）",
    }

    def __init__(self, app: WorkbenchApp):
        self.app = app
        self._result = None
        self._button: ttk.Button | None = None

        self.window = tk.Toplevel(app.root)
        self.window.title("导出报告")
        self.window.geometry("460x300")
        self.window.transient(app.root)
        self.window.grab_set()

        self.format_vars = {
            fmt: tk.BooleanVar(value=True) for fmt in self.LABELS
        }
        self.status_var = tk.StringVar(
            value="导出到报告目录，文件名 report.docx / report.xlsx / report.pdf。"
        )

        frame = ttk.Frame(self.window, padding=14)
        frame.pack(fill="both", expand=True)
        ttk.Label(
            frame,
            text="选择导出格式（可多选）：",
            font=("Microsoft YaHei UI", 10, "bold"),
        ).pack(anchor="w", pady=(0, 6))
        for fmt, label in self.LABELS.items():
            ttk.Checkbutton(
                frame, text=label, variable=self.format_vars[fmt]
            ).pack(anchor="w", padx=10, pady=4)

        ttk.Label(
            frame,
            textvariable=self.status_var,
            foreground="#555555",
            wraplength=420,
        ).pack(anchor="w", pady=(10, 6))

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", side="bottom", pady=(8, 0))
        ttk.Button(buttons, text="取消", command=self.window.destroy).pack(
            side="right", padx=6
        )
        self._button = ttk.Button(buttons, text="开始导出", command=self.run)
        self._button.pack(side="right", padx=6)

    def run(self) -> None:
        formats = [
            fmt for fmt, variable in self.format_vars.items() if variable.get()
        ]
        if not formats:
            messagebox.showwarning(
                "提示", "请至少选择一种导出格式", parent=self.window
            )
            return
        result = self.app._last_result
        if not result:
            messagebox.showwarning(
                "提示", "没有可导出的结果，请先完成一次分析或 DOE 设计",
                parent=self.window,
            )
            return
        if self._button is not None:
            self._button.configure(state="disabled")
        self.status_var.set("正在导出，请稍候...")
        threading.Thread(
            target=self._worker, args=(result, formats), daemon=True
        ).start()
        self.window.after(200, self._poll)

    def _worker(self, result: dict, formats: list[str]) -> None:
        try:
            self._result = ("ok", export_report(result, formats=formats))
        except Exception as exc:  # noqa: BLE001
            self._result = ("err", exc)

    def _poll(self) -> None:
        try:
            if not self.window.winfo_exists():
                return
        except tk.TclError:
            return
        if self._result is None:
            self.window.after(200, self._poll)
            return
        kind, payload = self._result
        if kind == "ok":
            lines = [
                f"{fmt.upper()}：{path}" for fmt, path in payload.items()
            ]
            self.app.status_var.set("报告导出完成")
            messagebox.showinfo(
                "导出完成", "\n".join(lines), parent=self.window
            )
            self.window.destroy()
        else:
            self._result = None
            if self._button is not None:
                self._button.configure(state="normal")
            self.status_var.set("导出失败，请检查报告目录和依赖。")
            messagebox.showerror(
                "导出失败",
                f"{type(payload).__name__}\n\n{payload}",
                parent=self.window,
            )


class DoEDesignDialog:
    """DOE 试验设计生成对话框（独立于 Excel 分析方法）。"""

    def __init__(self, app: WorkbenchApp):
        self.app = app
        self._result = None
        self._button: ttk.Button | None = None

        self.window = tk.Toplevel(app.root)
        self.window.title("生成 DOE 试验设计")
        self.window.geometry("580x390")
        self.window.transient(app.root)
        self.window.grab_set()

        self.factors_var = tk.StringVar(value="3")
        self.runs_var = tk.StringVar(value="")
        self.reps_var = tk.StringVar(value="1")
        self.center_var = tk.StringVar(value="0")
        self.randomize_var = tk.BooleanVar(value=True)
        self.base_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(
            value="2 水平全因子/部分因子设计。运行次数留空 = 全因子；随机种子留空 = 随机。"
        )

        frame = ttk.Frame(self.window, padding=14)
        frame.pack(fill="both", expand=True)
        rows = [
            ("因子数（2–15）：", self.factors_var),
            ("运行次数（留空=全因子）：", self.runs_var),
            ("仿行数：", self.reps_var),
            ("中心点数：", self.center_var),
        ]
        for index, (label, variable) in enumerate(rows):
            ttk.Label(frame, text=label).grid(
                row=index, column=0, sticky="e", padx=6, pady=5
            )
            ttk.Entry(frame, textvariable=variable, width=18).grid(
                row=index, column=1, sticky="w", padx=6, pady=5
            )
        ttk.Checkbutton(
            frame, text="随机化运行顺序", variable=self.randomize_var
        ).grid(row=4, column=0, columnspan=2, sticky="w", padx=6, pady=5)
        ttk.Label(frame, text="随机种子（可选）：").grid(
            row=5, column=0, sticky="e", padx=6, pady=5
        )
        ttk.Entry(frame, textvariable=self.base_var, width=18).grid(
            row=5, column=1, sticky="w", padx=6, pady=5
        )
        ttk.Label(
            frame, textvariable=self.status_var, foreground="#555555", wraplength=500
        ).grid(row=6, column=0, columnspan=2, sticky="w", padx=6, pady=(10, 6))

        buttons = ttk.Frame(frame)
        buttons.grid(row=7, column=0, columnspan=2, sticky="e", padx=6, pady=6)
        ttk.Button(buttons, text="取消", command=self.window.destroy).pack(
            side="right", padx=6
        )
        self._button = ttk.Button(buttons, text="生成设计", command=self.generate)
        self._button.pack(side="right", padx=6)

    def _parse_int(self, variable, label, default=None, minimum=None):
        text = variable.get().strip()
        if not text:
            return default
        try:
            value = int(text)
        except ValueError as exc:
            raise ValueError(f"{label}必须是整数：{text}") from exc
        if minimum is not None and value < minimum:
            raise ValueError(f"{label}必须 ≥ {minimum}")
        return value

    def generate(self) -> None:
        try:
            factors = self._parse_int(self.factors_var, "因子数", minimum=2)
            if factors is None or factors > 15:
                raise ValueError("因子数必须在 2–15 之间")
            runs = self._parse_int(self.runs_var, "运行次数", minimum=2)
            replicates = self._parse_int(self.reps_var, "仿行数", default=1, minimum=1)
            center_points = self._parse_int(
                self.center_var, "中心点数", default=0, minimum=0
            )
            base_text = self.base_var.get().strip()
            randomize_base = int(base_text) if base_text else None
        except (ValueError, TypeError) as exc:
            messagebox.showwarning("参数错误", str(exc), parent=self.window)
            return

        if self._button is not None:
            self._button.configure(state="disabled")
        self.status_var.set("正在启动 Minitab 并生成设计，请稍候...")
        kwargs = {
            "factors": factors,
            "runs": runs,
            "replicates": replicates,
            "center_points": center_points,
            "randomize": self.randomize_var.get(),
            "randomize_base": randomize_base,
        }
        threading.Thread(target=self._worker, args=(kwargs,), daemon=True).start()
        self.window.after(200, self._poll)

    def _worker(self, kwargs) -> None:
        try:
            self._result = ("ok", doe.create_design(**kwargs))
        except Exception as exc:  # noqa: BLE001
            self._result = ("err", exc)

    def _poll(self) -> None:
        if self._result is None:
            self.window.after(200, self._poll)
            return
        kind, payload = self._result
        if kind == "ok":
            self.app.show_doe_result(payload)
            messagebox.showinfo(
                "DOE 设计已生成",
                f"运行表：{payload['xlsx_path']}\n\n设计说明：{payload['report_md']}",
                parent=self.window,
            )
            self.window.destroy()
        else:
            self._result = None
            if self._button is not None:
                self._button.configure(state="normal")
            self.status_var.set("生成失败，请检查参数或 Minitab 状态。")
            messagebox.showerror(
                "生成失败", f"{type(payload).__name__}\n\n{payload}", parent=self.window
            )


class DoEAnalysisDialog:
    """DOE 数据分析对话框：选择响应列与因子列，复用分析核心。"""

    def __init__(self, app: WorkbenchApp):
        self.app = app
        self.window = tk.Toplevel(app.root)
        self.window.title("DOE 数据分析")
        self.window.geometry("680x560")
        self.window.transient(app.root)
        self.window.grab_set()

        self.sheet_var = tk.StringVar()
        self.response_var = tk.StringVar()
        self.status_var = tk.StringVar(
            value="选择 2 个以上因子列和 1 个响应列；因子列在前、响应列在最后。"
        )
        self._df: pd.DataFrame | None = None
        self._label_to_name: dict[str, str] = {}
        self._result = None
        self._button: ttk.Button | None = None
        self._build()
        self._load_sheet()

    def _build(self) -> None:
        frame = ttk.Frame(self.window, padding=14)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="工作表：").grid(
            row=0, column=0, sticky="e", padx=6, pady=5
        )
        self.sheet_combo = ttk.Combobox(
            frame, textvariable=self.sheet_var, state="readonly", width=34
        )
        self.sheet_combo.grid(
            row=0, column=1, columnspan=2, sticky="w", padx=6, pady=5
        )
        self.sheet_combo.bind("<<ComboboxSelected>>", self._load_sheet)

        ttk.Label(frame, text="响应列：").grid(
            row=1, column=0, sticky="e", padx=6, pady=5
        )
        self.response_combo = ttk.Combobox(
            frame, textvariable=self.response_var, state="readonly", width=34
        )
        self.response_combo.grid(
            row=1, column=1, columnspan=2, sticky="w", padx=6, pady=5
        )

        ttk.Label(frame, text="因子列（Ctrl / Shift 多选）：").grid(
            row=2, column=0, columnspan=3, sticky="w", padx=6, pady=(10, 2)
        )
        list_frame = ttk.Frame(frame)
        list_frame.grid(row=3, column=0, columnspan=3, sticky="nsew", padx=6)
        self.factor_list = tk.Listbox(
            list_frame, selectmode=tk.MULTIPLE, exportselection=False, height=14
        )
        scroll = ttk.Scrollbar(
            list_frame, orient="vertical", command=self.factor_list.yview
        )
        self.factor_list.configure(yscrollcommand=scroll.set)
        self.factor_list.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        ttk.Label(
            frame, textvariable=self.status_var, foreground="#555555", wraplength=620
        ).grid(row=4, column=0, columnspan=3, sticky="w", padx=6, pady=(8, 4))

        buttons = ttk.Frame(frame)
        buttons.grid(row=5, column=0, columnspan=3, sticky="e", padx=6, pady=6)
        ttk.Button(buttons, text="取消", command=self.window.destroy).pack(
            side="right", padx=6
        )
        self._button = ttk.Button(buttons, text="开始分析", command=self.run)
        self._button.pack(side="right", padx=6)

        frame.columnconfigure(2, weight=1)
        frame.rowconfigure(3, weight=1)

    def _load_sheet(self, event=None) -> None:
        try:
            sheets = core.list_sheets(self.app._file)
        except core.AnalysisError as exc:
            messagebox.showerror("读取失败", str(exc), parent=self.window)
            return
        self.sheet_combo["values"] = sheets
        if not self.sheet_var.get() and sheets:
            self.sheet_var.set(
                self.app._sheet if self.app._sheet in sheets else sheets[0]
            )
        sheet = self.sheet_var.get()
        try:
            df = core.read_sheet(self.app._file, sheet)
            if sheet == self.app._sheet:
                df = core.apply_row_filters(df, self.app._row_filters)
        except core.AnalysisError as exc:
            messagebox.showerror("读取失败", str(exc), parent=self.window)
            return

        self._df = df
        info = doe_analysis.detect_doe_columns(df)
        self._label_to_name = {}
        items = []
        for index in range(df.shape[1]):
            name = str(df.columns[index])
            numeric = pd.to_numeric(df.iloc[:, index], errors="coerce")
            if int(numeric.notna().sum()) == 0:
                continue
            levels = int(numeric.dropna().nunique())
            label = f"{index + 1} - {name}（{levels} 个水平）"
            items.append(label)
            self._label_to_name[label] = name

        self.factor_list.delete(0, "end")
        for item in items:
            self.factor_list.insert("end", item)

        candidates = set(info.get("factor_candidates") or [])
        selected = 0
        for position, label in enumerate(items):
            if self._label_to_name[label] in candidates:
                self.factor_list.selection_set(position)
                selected += 1

        self.response_combo["values"] = items
        response_name = info.get("response")
        response_label = next(
            (label for label in items if self._label_to_name[label] == response_name),
            items[-1] if items else "",
        )
        self.response_var.set(response_label)
        self.status_var.set(
            f"工作表 {sheet}：{len(items)} 个数值列，已自动选中 {selected} 个编码因子。"
            + (f" 当前筛选后 {len(df)} 行。" if sheet == self.app._sheet and self.app._row_filters else "")
            + "请确认因子与响应列后开始分析。"
        )

    def run(self) -> None:
        sheet = self.sheet_var.get()
        response_name = self._label_to_name.get(self.response_var.get())
        if not response_name:
            messagebox.showwarning("提示", "请选择响应列", parent=self.window)
            return
        selected = [
            self._label_to_name[self.factor_list.get(index)]
            for index in self.factor_list.curselection()
        ]
        if len(selected) < 2:
            messagebox.showwarning(
                "提示", "请至少选择 2 个因子列", parent=self.window
            )
            return
        if response_name in selected:
            messagebox.showwarning(
                "提示", "响应列不能同时作为因子列", parent=self.window
            )
            return
        try:
            alpha = float(self.app.alpha_var.get())
        except ValueError:
            messagebox.showwarning(
                "提示", "显著性水平 α 必须是数字", parent=self.window
            )
            return
        if not 0.0 < alpha < 1.0:
            messagebox.showwarning(
                "提示", "显著性水平 α 必须在 0 和 1 之间", parent=self.window
            )
            return

        if self._button is not None:
            self._button.configure(state="disabled")
        self.status_var.set("正在分析，请稍候...")
        kwargs = {
            "file": self.app._file,
            "sheet": sheet,
            "columns": selected + [response_name],
            "method": "DOE 试验分析",
            "alpha": alpha,
            "visible": self.app.visible_var.get(),
            "row_filters": (
                list(self.app._row_filters) if sheet == self.app._sheet else []
            ),
        }
        threading.Thread(target=self._worker, args=(kwargs,), daemon=True).start()
        self.window.after(200, self._poll)

    def _worker(self, kwargs) -> None:
        try:
            self._result = ("ok", core.run_analysis(**kwargs))
        except Exception as exc:  # noqa: BLE001
            self._result = ("err", exc)

    def _poll(self) -> None:
        if not self.window.winfo_exists():
            return
        if self._result is None:
            self.window.after(200, self._poll)
            return
        kind, payload = self._result
        if kind == "ok":
            self.app._show_result(payload)
            self.app.status_var.set("DOE 分析完成")
            self.window.destroy()
        else:
            self._result = None
            if self._button is not None:
                self._button.configure(state="normal")
            self.status_var.set("分析失败，请检查数据与因子选择。")
            messagebox.showerror(
                "分析失败",
                f"{type(payload).__name__}\n\n{payload}",
                parent=self.window,
            )


def main(argv=None) -> None:
    setup_logging()
    argv = list(sys.argv if argv is None else argv)

    root = tk.Tk()
    try:
        ttk.Style().theme_use("clam")
    except tk.TclError:
        pass
    app = WorkbenchApp(root)  # noqa: F841 - 保持引用，绑定回调
    root.protocol("WM_DELETE_WINDOW", app.on_close)

    if "--smoke" in argv:
        root.withdraw()
        root.update()
        # 用临时 Excel 验证"双列方法自动启用第二列下拉框"的界面逻辑
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "smoke.xlsx"
            pd.DataFrame(
                {
                    "X": [1, 2, 3, 4],
                    "Y": [2.0, 4.1, 5.9, 8.2],
                    "分组": ["A", "A", "B", "B"],
                }
            ).to_excel(sample, index=False)
            app._file = str(sample)
            app.sheet_combo["values"] = core.list_sheets(sample)
            app.sheet_combo.current(0)
            app.load_sheet()
            assert "数据行数：4" in app.status_var.get(), (
                f"状态栏应显示 4 条数据行，实际：{app.status_var.get()}"
            )
            app.method_combo.set("相关性分析")
            app._on_method_change()
            assert str(app.column2_combo["state"]) == "readonly", "双列方法应启用第二列"
            assert "X（解释变量）" in app._role_labels[0].cget("text"), "相关性分析应标出 X 角色"
            scope_dialog = DataScopeDialog(app)
            scope_dialog.rows[0]["operator"].set(">")
            scope_dialog.rows[0]["value"].set("2")
            scope_dialog._preview()
            assert "匹配 2 / 4 行" == scope_dialog.preview_var.get(), "筛选预览行数应正确"
            assert scope_dialog._apply(), "筛选范围应能应用"
            assert "当前范围：2 / 4 行" in app.status_var.get(), "主界面应显示筛选后范围"
            app._apply_scope([])
            scope_dialog.window.destroy()
            app.method_combo.set("描述性统计")
            app._on_method_change()
            assert str(app.column2_combo["state"]) == "disabled", "单列方法应禁用第二列"
            app.method_combo.set("单样本 t 检验")
            app._on_method_change()
            assert str(app.param_entry["state"]) == "normal", "带参数方法应启用参数输入框"
            assert "popmean" in app.param_var.get(), "参数输入框应带默认值"
            app.method_combo.set("单因素方差分析")
            app._on_method_change()
            assert str(app.column2_combo["state"]) == "readonly", "方差分析应启用第二列"
            assert any("分类" in str(item) for item in app.column_combo["values"]), (
                "文本分组列应显示为分类列"
            )
            app.method_combo.set("过程能力分析")
            app._on_method_change()
            assert str(app.param_entry["state"]) == "normal", "能力分析应启用参数输入框"
            assert "lsl=" in app.param_var.get(), "能力分析参数应包含 lsl"
            app.method_combo.set("控制图（I-MR）")
            app._on_method_change()
            assert str(app.column2_combo["state"]) == "disabled", "I-MR 应为单列方法"
            assert str(app.column3_combo["state"]) == "disabled", "I-MR 应为单列方法"
            app.method_combo.set("测量系统分析（Gage R&R）")
            app._on_method_change()
            assert str(app.column2_combo["state"]) == "readonly", "Gage R&R 应启用第二列"
            assert str(app.column3_combo["state"]) == "readonly", "Gage R&R 应启用第三列"
            assert str(app.param_entry["state"]) == "normal", "Gage R&R 应启用参数输入框"
            assert "studyvar" in app.param_var.get(), "Gage R&R 参数应包含 studyvar"
            app.method_combo.set("DOE 试验分析")
            app._on_method_change()
            assert str(app.column_combo["state"]) == "disabled", "DOE 分析应禁用主界面列选择"
            assert "3–12 列" in app.method_hint_var.get(), "DOE 分析提示应显示列数范围"
            app.method_combo.set("描述性统计")
            app._on_method_change()
            assert str(app.column_combo["state"]) == "readonly", "切回单列方法应恢复列选择"
            dialog = DoEAnalysisDialog(app)
            assert dialog.factor_list.size() >= 2, "DOE 对话框应列出数值列"
            assert dialog.response_var.get(), "DOE 对话框应预选响应列"
            dialog.window.destroy()
            assert app._export_button is not None, "主界面应有导出按钮"
            assert str(app._export_button["state"]) == "disabled", (
                "没有结果时导出按钮应禁用"
            )
            app._show_result(
                {
                    "method": "描述性统计",
                    "engine": "Python",
                    "input": {
                        "file": str(sample),
                        "sheet": "Sheet1",
                        "columns": ["X"],
                        "n": 4,
                    },
                    "metrics": {"均值": 2.5},
                    "conclusion": "冒烟结果",
                    "charts": [],
                    "tables": [],
                    "interpretation": {},
                    "run_dir": str(Path(tmp)),
                }
            )
            assert str(app._export_button["state"]) == "normal", (
                "有结果后导出按钮应启用"
            )
            export_dialog = ExportDialog(app)
            assert export_dialog.window.winfo_exists(), "导出对话框应能打开"
            export_dialog.window.destroy()
        root.destroy()
        print("GUI 冒烟测试通过（1/2/3 列、参数、分类列、导出入口）")
        return

    root.mainloop()


if __name__ == "__main__":
    main()
