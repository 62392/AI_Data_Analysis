
import win32com.client

print("=" * 55)
print("       Minitab 正态性检验 P 值读取测试")
print("=" * 55)

try:
    app = win32com.client.Dispatch("Mtb.Application")
    app.UserInterface.Visible = True
    project = app.ActiveProject

    # 1. 写入测试数据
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

    # 2. 执行正态性检验，并将 P 值存入 C2
    print("\n[2] 执行 NORMTEST，并将 P 值存入 C2")

    project.ExecuteCommand(
        "NORMTEST C1;\nSPVALUE C2."
    )

    # 3. 读取最新命令输出
    commands = project.Commands
    command = commands.Item(commands.Count)

    print("\n命令名称：", command.Name)
    print("输出对象数量：", command.Outputs.Count)

    for i in range(1, command.Outputs.Count + 1):
        output = command.Outputs.Item(i)
        print("\n输出对象", i)
        print("类型：", output.OutputType)
        print(output.Text)

    # 4. 使用 PRINT 命令读取 C2
    print("\n[3] 读取 C2 中存储的 P 值")

    project.ExecuteCommand("PRINT C2")

    commands = project.Commands
    print_command = commands.Item(commands.Count)

    for i in range(1, print_command.Outputs.Count + 1):
        output = print_command.Outputs.Item(i)

        print("\nP 值输出：")
        print(output.Text)

    print("\n测试完成！")

except Exception as e:
    print("\n测试失败：")
    print(type(e).__name__, e)

input("\n按 Enter 键结束...")
