# -*- coding: utf-8 -*-
"""控制图判异规则（Western Electric / Minitab 8 条检验）。

分工
----
- 中心线、控制限、描点由 Minitab 计算并存储到列（XRCHART / IMRCHART）；
- 本模块只负责"判异"：根据点在 σ 区域内的位置识别 8 类特殊原因模式。

σ 由控制限反推：``σ = (UCL - CL) / 3``（R / MR 图同样适用）。
本模块与 Minitab 的检验定义一致：
1. 1 个点超出 3σ 控制限
2. 连续 9 个点在中心线同一侧
3. 连续 6 个点持续上升或下降
4. 连续 14 个点上下交替
5. 连续 3 个点中有 2 个点超出 2σ（同侧）
6. 连续 5 个点中有 4 个点超出 1σ（同侧）
7. 连续 15 个点在 1σ 内（任一侧）
8. 连续 8 个点在 1σ 外（任一侧）
"""
from __future__ import annotations

RULE_DESCRIPTIONS = {
    1: "1 个点超出 3σ 控制限",
    2: "连续 9 个点在中心线同一侧",
    3: "连续 6 个点持续上升或下降",
    4: "连续 14 个点上下交替",
    5: "连续 3 个点中有 2 个点超出 2σ（同侧）",
    6: "连续 5 个点中有 4 个点超出 1σ（同侧）",
    7: "连续 15 个点在 1σ 内（任一侧）",
    8: "连续 8 个点在 1σ 外（任一侧）",
}


def estimate_sigma(center, ucl=None, lcl=None):
    """由中心线/控制限反推标准差估计值。"""
    if center is None:
        return None
    if ucl is not None and ucl > center:
        return (ucl - center) / 3.0
    if lcl is not None and center > lcl:
        return (center - lcl) / 3.0
    return None


def _valid_series(values):
    """返回（原始 1 基点号列表, 有效数值列表），跳过缺失值。"""
    indices, clean = [], []
    for index, value in enumerate(values):
        if value is None:
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        indices.append(index + 1)
        clean.append(number)
    return indices, clean


def detect_rules(values, center, sigma, ucl=None, lcl=None) -> dict[int, list[int]]:
    """检测 8 条判异规则，返回 ``{规则号: [触发的点号(1 基), ...]}``。

    对每条规则报告"完成该模式的最后一个点"（与 Minitab 的检验输出一致）。
    """
    indices, clean = _valid_series(values)
    if len(clean) < 2 or center is None:
        return {}
    if sigma is None or sigma <= 0:
        return {}

    z = [(value - center) / sigma for value in clean]
    n = len(clean)
    violations: dict[int, list[int]] = {}

    def add(rule: int, position: int) -> None:
        violations.setdefault(rule, []).append(indices[position])

    # 规则 1：超出 3σ 控制限
    for k, value in enumerate(clean):
        if ucl is not None or lcl is not None:
            out = (ucl is not None and value > ucl) or (lcl is not None and value < lcl)
        else:
            out = abs(z[k]) > 3.0
        if out:
            add(1, k)

    # 规则 2：连续 9 点同侧
    for k in range(8, n):
        window = z[k - 8 : k + 1]
        if all(zi > 0 for zi in window) or all(zi < 0 for zi in window):
            add(2, k)

    # 规则 3：连续 6 点单调上升/下降
    for k in range(5, n):
        window = z[k - 5 : k + 1]
        diffs = [window[i + 1] - window[i] for i in range(5)]
        if all(d > 0 for d in diffs) or all(d < 0 for d in diffs):
            add(3, k)

    # 规则 4：连续 14 点上下交替
    for k in range(13, n):
        window = z[k - 13 : k + 1]
        diffs = [window[i + 1] - window[i] for i in range(13)]
        if all(diffs[i] * diffs[i + 1] < 0 for i in range(12)):
            add(4, k)

    # 规则 5：连续 3 点中 2 点超出 2σ 同侧
    for k in range(2, n):
        window = z[k - 2 : k + 1]
        if sum(1 for zi in window if zi > 2) >= 2:
            add(5, k)
        elif sum(1 for zi in window if zi < -2) >= 2:
            add(5, k)

    # 规则 6：连续 5 点中 4 点超出 1σ 同侧
    for k in range(4, n):
        window = z[k - 4 : k + 1]
        if sum(1 for zi in window if zi > 1) >= 4:
            add(6, k)
        elif sum(1 for zi in window if zi < -1) >= 4:
            add(6, k)

    # 规则 7：连续 15 点在 1σ 内
    for k in range(14, n):
        if all(abs(zi) <= 1 for zi in z[k - 14 : k + 1]):
            add(7, k)

    # 规则 8：连续 8 点在 1σ 外（同侧）
    for k in range(7, n):
        window = z[k - 7 : k + 1]
        if all(zi > 1 for zi in window) or all(zi < -1 for zi in window):
            add(8, k)

    return {rule: points for rule, points in violations.items() if points}


def has_violations(violations: dict[int, list[int]]) -> bool:
    return bool(violations)


def describe_violations(violations: dict[int, list[int]], max_points: int = 12) -> list[str]:
    """把判异结果格式化成可读文本列表。"""
    lines = []
    for rule in sorted(violations):
        points = violations[rule]
        if not points:
            continue
        shown = "、".join(str(point) for point in points[:max_points])
        suffix = " 等" if len(points) > max_points else ""
        lines.append(f"规则{rule}（{RULE_DESCRIPTIONS[rule]}）：点 {shown}{suffix}")
    return lines
