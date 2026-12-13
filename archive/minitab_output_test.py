
import win32com.client

print("=" * 55)
print("       Minitab COM 分析结果读取测试")
print("=" * 55)

try:
    # 1. 启动 Minitab
    app = win32com.client.Dispatch("Mtb.Application")
    app.UserInterface.Visible = True

    project = app.ActiveProject

    # 2. 写入测试数据
    print("\n[1] 写入测试数据")

    project.ExecuteCommand("""SET C1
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
END""")

    # 3. 记录命令数量
    commands = project.Commands
    before_count = commands.Count

    print("执行统计前的命令数量：", before_count)

    # 4. 执行 Minitab 描述性统计
    print("\n[2] 执行 DESCRIBE C1")

    project.ExecuteCommand("DESCRIBE C1")

    # 5. 获取新生成的命令
    after_count = commands.Count

    print("执行统计后的命令数量：", after_count)

    if after_count <= before_count:
        raise RuntimeError("没有检测到新增的 Minitab 命令对象")

    command = commands.Item(after_count)

    print("\n[3] 获取 Minitab 输出")
    print("命令名称：", command.Name)
    print("输出对象数量：", command.Outputs.Count)

    # 6. 读取输出文本
    for i in range(1, command.Outputs.Count + 1):

        output = command.Outputs.Item(i)

        print("\n---------- 输出对象", i, "----------")
        print("输出类型：", output.OutputType)
        print("输出文本：")

        print(output.Text)

    print("\n测试执行完毕！")

except Exception as e:
    print("\n测试失败：")
    print(type(e).__name__, e)

    # 提取 Minitab 输出中的统计数据
    print("\n========== 解析统计结果 ==========")

    output_text = command.Outputs.Item(1).Text

    import re

    # 找到以 C1 开头的统计结果行
    result_line = None

    for line in output_text.splitlines():
        if line.strip().startswith("C1"):
            result_line = line.strip()
            break

    if result_line is None:
        raise RuntimeError("没有找到 C1 统计结果行")

    numbers = re.findall(
        r"-?\d+(?:\.\d+)?",
        result_line
    )

    print("原始结果行：", result_line)
    print("提取的数值：", numbers)

    if len(numbers) != 10:
        raise RuntimeError("提取的统计指标数量不符合预期")

    stats = {
        "N": int(numbers[0]),
        "N_missing": int(numbers[1]),
        "Mean": float(numbers[2]),
        "SE_Mean": float(numbers[3]),
        "StDev": float(numbers[4]),
        "Minimum": float(numbers[5]),
        "Q1": float(numbers[6]),
        "Median": float(numbers[7]),
        "Q3": float(numbers[8]),
        "Maximum": float(numbers[9])
    }

    print("\n结构化统计结果：")

    for key, value in stats.items():
        print(f"{key}: {value}")

input("\n按 Enter 键结束...")

