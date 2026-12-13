
import win32com.client

print("========== Minitab COM 双向数据测试 ==========")

try:
    # 1. 启动 Minitab
    app = win32com.client.Dispatch("Mtb.Application")
    app.UserInterface.Visible = True

    project = app.ActiveProject
    worksheet = project.ActiveWorksheet

    print("项目名称：", project.Name)
    print("工作表名称：", worksheet.Name)
    print("写入前列数：", worksheet.Columns.Count)

    # 2. 写入数据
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

    # 3. 检查列数
    worksheet = project.ActiveWorksheet
    print("\n写入后列数：", worksheet.Columns.Count)

    # 4. 获取 C1 并读取前 10 行
    column = worksheet.Columns.Item(1)
    data = column.GetData(1, 10)

    print("\n========== 读取结果 ==========")
    print("列名称：", column.Name)
    print("数据内容：", data)
    print("数据类型：", type(data))

    print("\n双向数据测试成功！")

except Exception as e:
    print("\n测试失败：")
    print(type(e).__name__, e)

input("\n按 Enter 键结束...")

