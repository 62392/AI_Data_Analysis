# -*- coding: utf-8 -*-
"""分析方法规格定义。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class MethodSpec:
    label: str
    engine: str  # "minitab" | "python"
    # 固定列数；None 表示可变列数（由 min_columns / max_columns 约束）
    n_columns: int | None
    runner: Callable
    description: str = ""
    # 列类型：空元组表示全部按数值处理；ANOVA 用 ("numeric", "category")
    column_kinds: tuple[str, ...] = ()
    # GUI 中列选择框对应的语义角色，顺序与 runner 入参一致。
    column_roles: tuple[str, ...] = ()
    # 方法参数：(键, 默认值, 中文标签)，CLI 用 --param key=value 传入。
    # 默认值为 None 表示必填；为 NaN 表示可选（不传则不使用）。
    params: tuple[tuple[str, float | None, str], ...] = ()
    # 可变列数方法的列数范围（n_columns 为 None 时生效）
    min_columns: int = 1
    max_columns: int = 12
    # 多列方法是否按行成对对齐剔除缺失值（独立双样本检验应设为 False）
    align_rows: bool = True

    def column_requirement(self) -> str:
        """给 CLI / GUI 展示的列数要求。"""
        if self.n_columns is not None:
            return f"{self.n_columns} 列"
        return f"{self.min_columns}–{self.max_columns} 列"
