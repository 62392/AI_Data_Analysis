# -*- coding: utf-8 -*-
"""公共工具：日志、时间戳、数值格式化。"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from config.settings import LOGS_DIR

_CJK_BREAK_RE = re.compile(
    r"(?<=[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef])[\r\n\t]+(?=[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef])"
)
_WHITESPACE_RE = re.compile(r"\s+")


def clean_label(text) -> str:
    """清理表头/标签中的换行与多余空白，便于图表、报告表格与界面单行展示。"""
    s = str(text if text is not None else "").strip()
    if not s:
        return ""
    s = _CJK_BREAK_RE.sub("", s)
    return _WHITESPACE_RE.sub(" ", s).strip()


def now_stamp() -> str:
    """当前时间戳，用于报告目录命名。"""
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def setup_logging(name: str = "workbench", log_dir: Path = LOGS_DIR) -> logging.Logger:
    """控制台 + 滚动文件日志（挂在 root logger 上，子模块日志也会被收集）。

    重复调用不会重复添加 handler。
    """
    root = logging.getLogger()
    if root.handlers:
        return logging.getLogger(name)

    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")

    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        log_dir / "workbench.log",
        maxBytes=2_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(fmt)
    # 控制台只看警告，完整过程日志写文件（避免 CLI/GUI 输出被 INFO 刷屏）
    stream_handler.setLevel(logging.WARNING)
    root.addHandler(stream_handler)

    root.setLevel(logging.INFO)
    return logging.getLogger(name)


def set_log_level(level: int) -> None:
    """调整全局日志级别（例如 CLI 的 --json 模式只需要 WARNING）。"""
    logging.getLogger().setLevel(level)


def fmt_num(value, digits: int = 10) -> str:
    """把统计量格式化成适合展示的字符串，尽量保留有效数字。"""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number != number or number in (float("inf"), float("-inf")):  # NaN / inf
        return str(number)
    return f"{number:.{digits}g}"


def format_metric_value(value) -> str:
    """把结果指标格式化成报告/界面可读文本（列表用中文分号连接）。"""
    if isinstance(value, list):
        return "；".join(str(item) for item in value) if value else "无"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return fmt_num(value)
    return str(value)
