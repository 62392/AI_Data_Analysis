
from mtbpy import mtbpy
import statistics

# 连接当前 Minitab 实例
mtb = mtbpy.mtb_instance()

# 读取 Minitab 工作表 C1
data = mtb.get_column("C1")

# 转换为数值
values = [float(x) for x in data if x is not None]

# 使用 Python 计算描述性统计量
n = len(values)
mean_value = statistics.mean(values)
std_value = statistics.stdev(values)
min_value = min(values)
max_value = max(values)

# 将结果返回 Minitab
mtb.add_message("Python 已成功读取 Minitab 工作表 C1。")

mtb.add_table(
    columns=[
        [n],
        [mean_value],
        [std_value],
        [min_value],
        [max_value]
    ],
    headers=[
        "样本量",
        "均值",
        "标准差",
        "最小值",
        "最大值"
    ],
    title="Python 描述性统计分析结果"
)

print("数据读取与统计计算成功！")
print("读取数据：", values)
