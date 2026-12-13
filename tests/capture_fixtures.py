# -*- coding: utf-8 -*-
"""采集真实 Minitab 输出，生成测试 fixture（需要本机装有 Minitab）。

用法（在项目根目录）：
    .venv\\Scripts\\python.exe tests\\capture_fixtures.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from src.mtb_bridge import MinitabBridge  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURES.mkdir(exist_ok=True)

# 与项目历史测试数据一致：10 个近似正态数据，Minitab AD P 值应为 0.968
NORMAL_VALUES = [12, 15, 18, 20, 22, 25, 28, 30, 35, 40]

# 50 个指数分布数据：强烈非正态，Minitab P 值应显示为 "<0.005"
rng = np.random.default_rng(42)
NONNORMAL_VALUES = [round(float(x), 6) for x in rng.exponential(1.0, 50)]

# 过程能力/控制图 fixture：固定随机种子，保证结果可复现
CAP_DATA = [round(float(x), 4) for x in np.random.default_rng(2026).normal(50, 2, 100)]
SPC_DATA = [round(float(x), 4) for x in np.random.default_rng(7).normal(10, 1, 125)]


def build_gage_data():
    """构造固定的 Gage R&R 数据：10 部件 × 3 操作员 × 3 次重复。"""
    rng = np.random.default_rng(2026)
    true_values = np.round(rng.normal(50, 5, 10), 4)
    parts, opers, measures = [], [], []
    for part in range(10):
        for oper in range(3):
            bias = (oper - 1) * 0.4
            for _ in range(3):
                parts.append(part + 1)
                opers.append(oper + 1)
                measures.append(
                    round(float(true_values[part] + bias + rng.normal(0, 0.6)), 4)
                )
    return parts, opers, measures


def main() -> None:
    bridge = MinitabBridge(visible=False)

    bridge.set_column(NORMAL_VALUES, 1)
    metrics, describe_raw = bridge.describe(1)
    (FIXTURES / "describe_c1.txt").write_text(describe_raw, encoding="utf-8")
    (FIXTURES / "describe_c1_expected.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("DESCRIBE 原始输出:", repr(describe_raw))
    print("解析结果:", metrics)

    p_normal, raw_normal = bridge.normality(1)
    (FIXTURES / "print_p_normal.txt").write_text(raw_normal, encoding="utf-8")
    print("正态数据 P 值:", p_normal["p_text"])

    bridge.set_column(NONNORMAL_VALUES, 1)
    p_small, raw_small = bridge.normality(1)
    (FIXTURES / "print_p_small.txt").write_text(raw_small, encoding="utf-8")
    print("非正态数据 P 值:", p_small["p_text"], "| 原始输出:", repr(raw_small))

    # 过程能力（CAPA + 存储到列）
    bridge.set_column(CAP_DATA, 1)
    cap_metrics, cap_raw = bridge.capability(1, lsl=44, usl=56, target=50, subgroup=1)
    (FIXTURES / "capa_print.txt").write_text(cap_raw, encoding="utf-8")
    (FIXTURES / "capa_expected.json").write_text(
        json.dumps(cap_metrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("过程能力:", cap_metrics)

    # Xbar-R 控制图
    bridge.set_column(SPC_DATA, 1)
    xbar = bridge.xbar_r(1, 5)
    payload = {key: xbar[key] for key in ("chart", "subgroup", "center", "limits", "points")}
    (FIXTURES / "xbar_r.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for name in ("center", "limits", "points"):
        (FIXTURES / f"xbar_r_{name}.txt").write_text(
            xbar["raw_print"][name], encoding="utf-8"
        )
    print("Xbar-R:", xbar["center"], xbar["limits"])

    # I-MR 控制图
    imr = bridge.imr(1)
    payload = {key: imr[key] for key in ("chart", "subgroup", "center", "limits", "points")}
    (FIXTURES / "imr.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for name in ("center", "limits", "points"):
        (FIXTURES / f"imr_{name}.txt").write_text(
            imr["raw_print"][name], encoding="utf-8"
        )
    print("I-MR:", imr["center"], imr["limits"])

    # Gage R&R（MSA）
    gage_parts, gage_opers, gage_measures = build_gage_data()
    bridge.set_columns({1: gage_parts, 2: gage_opers, 3: gage_measures})
    gage_data, gage_raw = bridge.gage_rr(1, 2, 3, studyvar=6)
    (FIXTURES / "gage_expected.json").write_text(
        json.dumps(gage_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (FIXTURES / "gage_print.txt").write_text(gage_raw, encoding="utf-8")
    print("Gage R&R:", gage_data["Total Gage R&R"], "NDC:", gage_data["distinct_categories"])

    # DOE 设计生成（3 因子 × 2 仿行 + 2 中心点，随机化基准 123）
    design = bridge.create_factorial_design(
        3, replicates=2, center_points=2, randomize=True, randomize_base=123
    )
    (FIXTURES / "doe_design.json").write_text(
        json.dumps(
            {
                "names": design["names"],
                "rows": design["rows"],
                "summary_text": design["summary_text"],
                "factors": design["factors"],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (FIXTURES / "doe_design_print.txt").write_text(design["raw"], encoding="utf-8")
    print("DOE design rows:", len(design["rows"]), design["names"])

    (FIXTURES / "fixture_meta.json").write_text(
        json.dumps(
            {
                "minitab_version": bridge.version,
                "normal_values": NORMAL_VALUES,
                "nonnormal_values": NONNORMAL_VALUES,
                "cap_values": CAP_DATA,
                "spc_values": SPC_DATA,
                "gage_parts": gage_parts,
                "gage_opers": gage_opers,
                "gage_measures": gage_measures,
                "p_normal": p_normal["p_text"],
                "p_small": p_small["p_text"],
                "cap_metrics": cap_metrics,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print("\nfixture 已写入:", FIXTURES)
    bridge.shutdown()


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    sys.stderr.flush()
    # Minitab COM 对象会让解释器 finalize 卡死，清理完成后直接退出
    os._exit(0)
