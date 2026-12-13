
import sys
from mtbpy import mtbpy

print("========== Minitab 集成测试 ==========")
print("Python:", sys.executable)

print("正在创建 Minitab 实例……")
mtb = mtbpy.mtb_instance()

print("Minitab 实例创建成功！")
print("实例类型:", type(mtb))
print("======================================")
