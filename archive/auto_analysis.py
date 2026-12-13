
import win32com.client
import statistics
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from datetime import datetime

print("=" * 55)
print("       Python + Minitab 自动化统计分析系统")
print("=" * 55)

# 1. 准备测试数据
source_data = [12, 15, 18, 20, 22, 25, 28, 30, 35, 40]

print("\n[1/5] 正在启动 Minitab...")

app = win32com.client.Dispatch("Mtb.Application")
app.UserInterface.Visible = True
project = app.ActiveProject

# 2. 将数据写入 Minitab
print("[2/5] 正在向 Minitab 写入数据...")

data_command = "SET C1\n"
data_command += "\n".join(str(x) for x in source_data)
data_command += "\nEND"

project.ExecuteCommand(data_command)

# 3. 执行 Minitab 描述性统计
print("[3/5] 正在执行 Minitab 描述性统计...")

project.ExecuteCommand("DESCRIBE C1")

# 4. 从 Minitab 读取数据
print("[4/5] 正在读取 Minitab 数据...")

worksheet = project.ActiveWorksheet
column = worksheet.Columns.Item(1)

data = list(column.GetData(1, len(source_data)))

# 排除缺失值
data = [float(x) for x in data if x is not None]

print("成功读取数据：", data)

# 5. 使用 Python 计算统计指标
n = len(data)

results = [
    ["样本量", n],
    ["均值", statistics.mean(data)],
    ["中位数", statistics.median(data)],
    ["样本标准差", statistics.stdev(data)],
    ["最小值", min(data)],
    ["最大值", max(data)]
]

# 6. 创建 Excel 文件
print("[5/5] 正在生成 Excel 报告...")

wb = Workbook()

# 原始数据工作表
ws_data = wb.active
ws_data.title = "原始数据"

ws_data.append(["序号", "C1 数据"])

for i, value in enumerate(data, start=1):
    ws_data.append([i, value])

# 统计结果工作表
ws_stats = wb.create_sheet("描述性统计")

ws_stats.append(["统计指标", "结果"])
for row in results:
    ws_stats.append(row)

# 报告格式
for ws in [ws_data, ws_stats]:
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill(
            "solid", fgColor="4472C4"
        )
        cell.alignment = Alignment(horizontal="center")

    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 22

# 数值格式
for row in ws_stats.iter_rows(min_row=2, min_col=2):
    row[0].number_format = "0.00000"

# 保存文件
output_path = r"C:\AI_Data_Analysis\分析报告.xlsx"

wb.save(output_path)

print("\n" + "=" * 55)
print("自动化分析完成！")
print("Excel 报告位置：", output_path)
print("=" * 55)

input("\n按 Enter 键结束程序...")
