# -*- coding: utf-8 -*-
"""【归档】v1 版 ai_workbench.py（2026-12-12 22:27 版本，含正态性检验分支）。

已被 v2 架构取代：界面在 workbench.py，逻辑在 src/。
保留此文件仅用于追溯历史代码，不参与运行。
"""

import tkinter as tk
import win32com.client
import re
from tkinter import ttk, filedialog, messagebox
from openpyxl import load_workbook
import statistics
import os
import math
import win32com.client

excel_path = None
workbook = None

root = tk.Tk()
root.title("AI 自动化数据分析工作台")
root.geometry("1100x780")
root.minsize(900, 650)

style = ttk.Style()
style.theme_use("clam")

# 标题
ttk.Label(
    root,
    text="AI 自动化数据分析工作台",
    font=("Microsoft YaHei UI", 22, "bold")
).pack(pady=(18, 5))

ttk.Label(
    root,
    text="Python + Minitab + Excel",
    font=("Microsoft YaHei UI", 11)
).pack(pady=(0, 12))

main_frame = ttk.Frame(root, padding=15)
main_frame.pack(fill="both", expand=True)

# ==========================
# 数据输入
# ==========================

data_frame = ttk.LabelFrame(
    main_frame, text="  1. 数据输入  ", padding=12
)
data_frame.pack(fill="x", pady=6)

path_var = tk.StringVar(value="尚未选择 Excel 文件")

ttk.Label(
    data_frame,
    textvariable=path_var,
    wraplength=950
).pack(anchor="w", pady=5)

# ==========================
# 分析设置
# ==========================

setting_frame = ttk.LabelFrame(
    main_frame, text="  2. 分析设置  ", padding=12
)
setting_frame.pack(fill="x", pady=6)

ttk.Label(setting_frame, text="工作表：").grid(
    row=0, column=0, padx=5, pady=6
)

sheet_combo = ttk.Combobox(
    setting_frame, state="readonly", width=25
)
sheet_combo.grid(row=0, column=1, padx=5, pady=6)

ttk.Label(setting_frame, text="分析数据列：").grid(
    row=0, column=2, padx=5, pady=6
)

column_combo = ttk.Combobox(
    setting_frame, state="readonly", width=25
)
column_combo.grid(row=0, column=3, padx=5, pady=6)

ttk.Label(setting_frame, text="分析方法：").grid(
    row=0, column=4, padx=5, pady=6
)

method_combo = ttk.Combobox(
    setting_frame,
    state="readonly",
    width=22,
    values=[
        "描述性统计",
        "正态性检验"
    ]
)

method_combo.grid(row=0, column=5, padx=5, pady=6)
method_combo.current(0)

# ==========================
# 数据预览
# ==========================

preview_frame = ttk.LabelFrame(
    main_frame, text="  3. 数据预览（前50行）  ", padding=10
)
preview_frame.pack(fill="both", expand=True, pady=6)

tree = ttk.Treeview(
    preview_frame,
    columns=(),
    show="headings",
    height=7
)

tree.pack(fill="both", expand=True)

# ==========================
# 分析结果
# ==========================

result_frame = ttk.LabelFrame(
    main_frame, text="  4. 分析结果  ", padding=12
)
result_frame.pack(fill="both", expand=True, pady=6)

result_text = tk.Text(
    result_frame,
    height=8,
    font=("Microsoft YaHei UI", 10),
    wrap="word"
)
result_text.pack(fill="both", expand=True)

result_text.insert("end", "等待执行分析任务...")
result_text.config(state="disabled")

# ==========================
# 状态栏
# ==========================

status_var = tk.StringVar(value="系统状态：等待选择 Excel 文件")

ttk.Label(
    root,
    textvariable=status_var,
    relief="sunken",
    anchor="w"
).pack(side="bottom", fill="x")


# ==========================
# 加载工作表
# ==========================

def load_sheet(event=None):

    if workbook is None:
        return

    ws = workbook[sheet_combo.get()]

    # 获取表头
    headers = list(
        next(ws.iter_rows(
            min_row=1,
            max_row=1,
            values_only=True
        ), ())
    )

    # 建立列名与列序号映射
    column_items = []

    for i, header in enumerate(headers):
        if header is not None:
            column_items.append(
                f"{i + 1} - {header}"
            )

    column_combo["values"] = column_items

    if column_items:
        column_combo.current(0)

    # 更新数据预览
    preview_columns = [
        f"col{i}" for i in range(min(len(headers), 8))
    ]

    tree["columns"] = preview_columns

    for i, col in enumerate(preview_columns):
        heading = headers[i]
        tree.heading(
            col,
            text=str(heading) if heading is not None else f"列{i+1}"
        )
        tree.column(col, width=120, anchor="center")

    tree.delete(*tree.get_children())

    for row in ws.iter_rows(
        min_row=2,
        max_row=min(ws.max_row, 51),
        max_col=len(preview_columns),
        values_only=True
    ):
        values = [
            "" if value is None else str(value)
            for value in row
        ]
        tree.insert("", "end", values=values)

    status_var.set(
        f"工作表：{ws.title} | "
        f"数据行数：{max(0, ws.max_row - 1)} | "
        f"数据列数：{len(headers)}"
    )


# ==========================
# 选择 Excel
# ==========================

def choose_excel():

    global excel_path, workbook

    path = filedialog.askopenfilename(
        title="选择 Excel 文件",
        filetypes=[
            ("Excel 文件", "*.xlsx *.xlsm"),
            ("所有文件", "*.*")
        ]
    )

    if not path:
        return

    try:
        wb = load_workbook(
            path,
            read_only=True,
            data_only=True
        )

        excel_path = path
        workbook = wb

        path_var.set("文件：" + os.path.basename(path))

        sheet_combo["values"] = wb.sheetnames
        sheet_combo.current(0)

        load_sheet()

        status_var.set("Excel 文件读取成功")

    except Exception as e:
        messagebox.showerror("读取失败", str(e))


# ==========================
# 描述性统计
# ==========================


def run_analysis():

    if workbook is None:
        messagebox.showwarning("提示", "请先选择 Excel 文件")
        return

    if not column_combo.get():
        messagebox.showwarning("提示", "请选择分析数据列")
        return

    try:
        # 1. 从 Excel 读取选定列
        ws = workbook[sheet_combo.get()]

        column_index = int(
            column_combo.get().split(" - ")[0]
        )

        values = []

        for row in ws.iter_rows(
            min_row=2,
            min_col=column_index,
            max_col=column_index,
            values_only=True
        ):
            value = row[0]

            if value is None or isinstance(value, bool):
                continue

            try:
                number = float(value)

                if math.isfinite(number):
                    values.append(number)

            except (ValueError, TypeError):
                continue

        if len(values) == 0:
            messagebox.showwarning(
                "提示", "所选列没有有效的数值数据"
            )
            return

        # 2. 启动 Minitab
        status_var.set("正在启动 Minitab...")
        root.update_idletasks()

        app = win32com.client.Dispatch("Mtb.Application")
        app.UserInterface.Visible = True

        project = app.ActiveProject

        # 3. 将数据写入 Minitab C1
        status_var.set("正在向 Minitab 发送数据...")
        root.update_idletasks()

        data_command = "SET C1\n"
        data_command += "\n".join(
            str(x) for x in values
        )
        data_command += "\nEND"

        project.ExecuteCommand(data_command)

        # 4. 根据用户选择的分析方法执行分析
        selected_method = method_combo.get()

        if selected_method == "描述性统计":

            status_var.set("Minitab 正在执行描述性统计...")
            root.update_idletasks()

            project.ExecuteCommand("DESCRIBE C1")

        elif selected_method == "正态性检验":

            status_var.set("Minitab 正在执行正态性检验...")
            root.update_idletasks()

            project.ExecuteCommand(
                "NORMTEST C1;\nSPVALUE C2."
            )

        else:
            raise RuntimeError("未知的分析方法：" + selected_method)

        # 5. 根据分析方法分别处理结果
        if selected_method == "正态性检验":

            # 读取 C2 中保存的 P 值
            project.ExecuteCommand("PRINT C2")

            commands = project.Commands

            if commands.Count == 0:
                raise RuntimeError("Minitab 没有返回正态性检验结果")

            command = commands.Item(commands.Count)

            if command.Outputs.Count == 0:
                raise RuntimeError("Minitab 没有返回 P 值输出")

            output_text = command.Outputs.Item(1).Text

            # 从 PRINT C2 的输出中提取 P 值
            match = re.search(
                r"(?m)^\s*1\s+(<\s*)?([-+]?\d*\.?\d+(?:[Ee][-+]?\d+)?)\s*$",
                output_text
            )

            if match is None:
                raise RuntimeError(
                    "无法从 Minitab 输出中提取 P 值：\n" + output_text
                )

            p_value = float(match.group(2))
            p_value_text = (
                "<" + match.group(2)
                if match.group(1)
                else match.group(2)
            )

            if not 0 <= p_value <= 1:
                raise RuntimeError("Minitab 返回的 P 值超出有效范围")

            # 判断正态性检验结论
            alpha = 0.05

            if p_value <= alpha:
                conclusion = "拒绝正态性假设，数据不符合正态分布"
            else:
                conclusion = "不能拒绝正态性假设，数据未显示显著偏离正态分布"

            # 显示结果
            result_text.config(state="normal")
            result_text.delete("1.0", "end")

            result_text.insert(
                "end",
                "========== Minitab 正态性检验结果 ==========\n\n"
            )

            result_text.insert(
                "end",
                f"分析文件：{os.path.basename(excel_path)}\n"
            )

            result_text.insert(
                "end",
                f"工作表：{ws.title}\n"
            )

            result_text.insert(
                "end",
                f"分析列：{column_combo.get()}\n\n"
            )

            result_text.insert(
                "end",
                "检验方法：Anderson-Darling\n"
            )

            result_text.insert(
                "end",
                f"P 值：{p_value_text}\n"
            )

            result_text.insert(
                "end",
                f"显著性水平：{alpha}\n\n"
            )

            result_text.insert(
                "end",
                f"检验结论：{conclusion}\n"
            )

            result_text.config(state="disabled")

            status_var.set("分析完成：正态性检验 P 值读取成功")

            return

        # 描述性统计：继续执行原有结果解析
        # 6. 获取最新命令及其输出
        commands = project.Commands

        if commands.Count == 0:
            raise RuntimeError("Minitab 没有返回命令记录")

        command = commands.Item(commands.Count)

        if command.Outputs.Count == 0:
            raise RuntimeError("Minitab 没有返回统计输出")

        output_text = command.Outputs.Item(1).Text

        # 6. 提取 C1 对应的统计结果行
        result_line = None

        for line in output_text.splitlines():
            if line.strip().startswith("C1"):
                result_line = line.strip()
                break

        if result_line is None:
            raise RuntimeError(
                "无法从 Minitab 输出中找到 C1 统计结果"
            )

        # 去掉变量名称 C1，只解析后面的统计数值
        parts = result_line.split()

        if not parts or parts[0] != "C1":
            raise RuntimeError(
                "Minitab 返回的变量名称不符合预期：" + result_line
            )

        numbers = parts[1:]

        if len(numbers) != 10:
            raise RuntimeError(
                "统计结果解析失败，提取到的数值数量为："
                + str(len(numbers))
                + "\n原始结果："
                + result_line
            )

        numbers = [float(x) for x in numbers]

        # 7. 整理 Minitab 真实统计结果
        stats = {
            "有效样本量 N": int(numbers[0]),
            "缺失值数量 N*": int(numbers[1]),
            "均值": numbers[2],
            "均值标准误": numbers[3],
            "标准差": numbers[4],
            "最小值": numbers[5],
            "下四分位数": numbers[6],
            "中位数": numbers[7],
            "上四分位数": numbers[8],
            "最大值": numbers[9]
        }

        # 8. 显示结果
        result_text.config(state="normal")
        result_text.delete("1.0", "end")

        result_text.insert(
            "end",
            "========== Minitab 描述性统计结果 ==========\n\n"
        )

        result_text.insert(
            "end",
            f"分析文件：{os.path.basename(excel_path)}\n"
        )

        result_text.insert(
            "end",
            f"工作表：{ws.title}\n"
        )

        result_text.insert(
            "end",
            f"分析列：{column_combo.get()}\n\n"
        )

        result_text.insert(
            "end",
            "统计指标：\n"
        )

        for name, value in stats.items():
            result_text.insert(
                "end",
                f"{name}：{value}\n"
            )

        result_text.insert(
            "end",
            "\n========== Minitab 原始输出 ==========\n\n"
        )

        result_text.insert(
            "end",
            output_text
        )

        result_text.config(state="disabled")

        status_var.set(
            "分析完成：已成功读取 Minitab 原生统计结果"
        )

    except Exception as e:

        status_var.set("分析失败")

        messagebox.showerror(
            "分析失败",
            f"{type(e).__name__}\n\n{e}"
        )

ttk.Button(
    data_frame,
    text="浏览 Excel 文件",
    command=choose_excel
).pack(anchor="w", pady=6)

ttk.Button(
    setting_frame,
    text="开始分析",
    command=run_analysis
).grid(row=0, column=6, padx=15, pady=6)

sheet_combo.bind(
    "<<ComboboxSelected>>", load_sheet
)

root.mainloop()
