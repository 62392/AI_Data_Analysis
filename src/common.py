# -*- coding: utf-8 -*-
"""公共工具：日志、时间戳、数值格式化。"""
from __future__ import annotations

import logging
import numbers
import os
import re
import sys
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from config.settings import LOGS_DIR

_CJK_BREAK_RE = re.compile(
    r"(?<=[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef])[\r\n\t]+(?=[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef])"
)
_WHITESPACE_RE = re.compile(r"\s+")
_STAGE_PREFIX_RE = re.compile(r"^\[([^\]]{1,16})\]\s*(.*)$")

_ANSI_RESET = "\x1b[0m"
_ANSI_DIM = "\x1b[90m"
_ANSI_BOLD = "\x1b[1m"
_STAGE_COLORS = {
    "启动": "\x1b[36m",
    "数据": "\x1b[34m",
    "体检": "\x1b[36m",
    "范围": "\x1b[34m",
    "规划": "\x1b[35m",
    "方案": "\x1b[36m",
    "分析": "\x1b[96m",
    "图表": "\x1b[36m",
    "解读": "\x1b[35m",
    "导出": "\x1b[34m",
    "界面": "\x1b[90m",
    "完成": "\x1b[92m",
    "提示": "\x1b[33m",
    "警告": "\x1b[93m",
    "错误": "\x1b[91m",
    "退出": "\x1b[90m",
}


def _enable_windows_ansi() -> bool:
    """在 Windows 控制台尝试开启 VT100 颜色支持，失败时静默降级为纯文本。"""
    if os.environ.get("NO_COLOR"):
        return False
    stream = sys.stderr
    if not hasattr(stream, "isatty") or not stream.isatty():
        return False
    if os.name != "nt":
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        # STD_ERROR_HANDLE = -12, ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
        handle = kernel32.GetStdHandle(-12)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            if mode.value & 0x0004:
                return True
            if kernel32.SetConsoleMode(handle, mode.value | 0x0004):
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


class FlushingStreamHandler(logging.StreamHandler):
    """每次输出立即 flush，确保操作人员在终端中实时看到进展。"""

    def emit(self, record: logging.LogRecord) -> None:
        super().emit(record)
        try:
            self.flush()
        except Exception:  # noqa: BLE001
            pass


class ConsoleProgressFormatter(logging.Formatter):
    """面向操作人员的可读终端日志格式：`HH:MM:SS | [阶段] 说明`。"""

    def __init__(self, *, use_color: bool = False):
        super().__init__(datefmt="%H:%M:%S")
        self.use_color = use_color

    def _stage_color(self, stage: str, levelno: int) -> str:
        if levelno >= logging.ERROR:
            return _STAGE_COLORS["错误"]
        if levelno >= logging.WARNING:
            return _STAGE_COLORS["警告"]
        base = stage.split()[0]
        return _STAGE_COLORS.get(base, "\x1b[36m")

    def format(self, record: logging.LogRecord) -> str:
        ts = self.formatTime(record, self.datefmt)
        raw_msg = record.getMessage()
        stage = getattr(record, "stage", None)
        body = raw_msg
        match = _STAGE_PREFIX_RE.match(raw_msg)
        if match:
            stage = stage or match.group(1)
            body = match.group(2)
        elif not stage:
            if record.levelno >= logging.ERROR:
                stage = "错误"
            elif record.levelno >= logging.WARNING:
                stage = "警告"
            else:
                stage = "进展"

        if record.exc_info and not record.exc_text:
            record.exc_text = self.formatException(record.exc_info)
        if record.exc_text:
            body = f"{body}\n{record.exc_text}"

        tag = f"[{stage}]"
        if self.use_color:
            color = self._stage_color(stage, record.levelno)
            return f"{_ANSI_DIM}{ts}{_ANSI_RESET} | {color}{_ANSI_BOLD}{tag}{_ANSI_RESET} {body}"
        return f"{ts} | {tag} {body}"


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


def setup_logging(
    name: str = "workbench",
    log_dir: Path = LOGS_DIR,
    *,
    console_level: int | None = None,
) -> logging.Logger:
    """控制台 + 滚动文件日志（挂在 root logger 上，子模块日志也会被收集）。

    - 文件日志始终记录完整 INFO 级别日志；
    - 控制台默认 WARNING（避免 CLI `--json` 与 MCP stdio 噪音），
      桌面工作台或交互式 CLI 可传 ``console_level=logging.INFO`` 实时展示可读进展；
    - 重复调用不会重复添加 handler，若显式指定 ``console_level`` 会同步更新控制台级别。
    """
    root = logging.getLogger()
    effective_console = logging.WARNING if console_level is None else int(console_level)

    if root.handlers:
        if console_level is not None:
            for handler in root.handlers:
                if isinstance(handler, logging.StreamHandler) and not isinstance(handler, logging.FileHandler):
                    handler.setLevel(effective_console)
        return logging.getLogger(name)

    file_fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")

    log_dir.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        log_dir / "workbench.log",
        maxBytes=2_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(file_fmt)
    file_handler.setLevel(logging.INFO)
    root.addHandler(file_handler)

    stream_handler = FlushingStreamHandler(sys.stderr)
    stream_handler.setFormatter(ConsoleProgressFormatter(use_color=_enable_windows_ansi()))
    stream_handler.setLevel(effective_console)
    root.addHandler(stream_handler)

    root.setLevel(logging.INFO)
    return logging.getLogger(name)


def log_progress(logger: logging.Logger, stage: str, message: str, *, level: int = logging.INFO) -> None:
    """以统一阶段标签输出一条面向操作人员的进度日志。"""
    logger.log(level, "[%s] %s", stage, message, extra={"stage": stage})


def set_log_level(level: int) -> None:
    """调整全局与控制台日志级别（例如 CLI 的 --json 模式只需要 WARNING）。"""
    root = logging.getLogger()
    root.setLevel(level)
    for handler in root.handlers:
        if isinstance(handler, logging.StreamHandler) and not isinstance(handler, logging.FileHandler):
            handler.setLevel(level)


def fmt_num(value, digits: int = 10) -> str:
    """把统计量格式化成适合展示的字符串，尽量保留有效数字。"""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, numbers.Integral):
        return str(int(value))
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
    if isinstance(value, numbers.Real) and not isinstance(value, bool):
        return fmt_num(value)
    return str(value)
