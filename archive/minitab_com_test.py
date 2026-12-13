
import win32com.client

print("========== Python + Minitab 自动化统计测试 ==========")

# 1. 启动 Minitab
print("正在启动 Minitab...")
app = win32com.client.Dispatch("Mtb.Application")
app.UserInterface.Visible = True
project = app.ActiveProject

print("Minitab 启动成功！")

# 2. 使用 SET 命令写入数据
print("正在写入测试数据...")

data_command = """SET C1
12
15
18
20
22
25
28
30
35
40
END"""

project.ExecuteCommand(data_command)

print("数据写入命令已发送！")

# 3. 执行描述性统计
print("正在执行描述性统计...")
project.ExecuteCommand("DESCRIBE C1")

print("统计命令已发送！")
input("按 Enter 键结束 Python 脚本...")
