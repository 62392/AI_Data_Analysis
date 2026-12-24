# -*- coding: utf-8 -*-
"""Minitab COM 桥接层：本项目唯一直接与 Minitab 打交道的模块。

设计原则
--------
1. 只向下暴露结构化 dict 和原始文本，业务层不接触 Minitab 输出格式；
2. 命令执行失败统一包装成 ``BridgeError``，并附上完整原始输出，便于排查；
3. 文本解析逻辑用模块级函数实现，便于用固定样本做"金标准"回归测试；
4. 已实测的接口（Minitab 22.4）：
   - ``Mtb.Application`` → ``ActiveProject.ExecuteCommand``
   - ``project.Commands.Item(project.Commands.Count).Outputs.Item(i).Text``
   - ``DESCRIBE C1`` 读取描述性统计（输出为一行 10 个数值）
   - ``NORMTEST C1; SPVALUE C2.`` + ``PRINT C2`` 读取 Anderson-Darling P 值
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Iterable, Mapping, Sequence

try:
    import pythoncom
    import win32com.client
except ImportError:  # 无 pywin32 / 非 Windows 环境允许安全导入，启动桥接时转 BridgeError 触发降级
    pythoncom = None
    win32com = None

from config.settings import DEFAULT_VISIBLE, MINITAB_PROGID

log = logging.getLogger(__name__)

# DESCRIBE 默认输出的十项统计量（顺序固定）
DESCRIBE_FIELDS = (
    "N",
    "N*",
    "Mean",
    "SE Mean",
    "StDev",
    "Minimum",
    "Q1",
    "Median",
    "Q3",
    "Maximum",
)

# 兼容 PRINT C1/C2 的两种 P 值输出：
#   行  C2
#   1  0.968          → p = 0.968
#   1  <0.005         → p < 0.005
P_VALUE_RE = re.compile(
    r"(?m)^\s*1\s+(<\s*)?([-+]?\d*\.?\d+(?:[Ee][-+]?\d+)?)\s*$"
)

# SET 命令内嵌写入的行数阈值，超过时改由 READ 从临时文件导入
MAX_SET_ROWS = 200_000

# 串行化本进程内的 Minitab COM 会话，避免 MCP / 多线程并发调用时发生
# Dispatch 竞争或 spawned PID 误判。
_MINITAB_LOCK = threading.Lock()


def list_minitab_pids() -> set[int]:
    """列出当前所有 Mtb.exe 进程 PID。

    用途：区分"本进程通过 COM 启动的 Minitab"和"用户手动打开的 Minitab"，
    只清理前者，避免误关用户正在使用的会话。
    """
    try:
        completed = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq Mtb.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except Exception as exc:  # noqa: BLE001 - 查询失败时按"无实例"处理
        log.debug("查询 Minitab 进程失败：%s", exc)
        return set()

    pids = set()
    for line in (completed.stdout or "").splitlines():
        parts = line.strip().strip('"').split('","')
        if len(parts) >= 2 and parts[0].strip().lower() == "mtb.exe":
            try:
                pids.add(int(parts[1]))
            except ValueError:
                continue
    return pids


class BridgeError(RuntimeError):
    """Minitab 通信失败或输出无法解析。"""


def _try_float(token: str):
    try:
        return float(token)
    except (TypeError, ValueError):
        return None


def parse_p_value(text: str) -> dict:
    """解析 ``PRINT`` 输出的 P 值，兼容 ``0.968`` 与 ``<0.005``。

    返回字段：
    - ``p_text``：用于展示的字符串（保留 ``<``）
    - ``p_value``：数值（``<0.005`` 时是上界，不是真实 P 值）
    - ``is_upper_bound``：是否为 ``<`` 形式
    - ``raw``：原始输出文本
    """
    match = P_VALUE_RE.search(text)
    if match is None:
        raise BridgeError(
            "无法从 Minitab 输出中解析 P 值。原始输出：\n" + (text or "<空>")
        )

    raw_number = match.group(2)
    value = _try_float(raw_number)
    if value is None:
        raise BridgeError("P 值不是有效数字：" + raw_number)
    if not 0.0 <= value <= 1.0:
        raise BridgeError("P 值超出 [0, 1] 范围：" + raw_number)

    is_upper_bound = bool(match.group(1))
    return {
        "p_text": f"<{raw_number}" if is_upper_bound else raw_number,
        "p_value": value,
        "is_upper_bound": is_upper_bound,
        "raw": text,
    }


def parse_describe(text: str, column: int = 1) -> dict:
    """解析 ``DESCRIBE Cn`` 的输出行，返回十项统计量。"""
    prefix = f"C{column}"
    for line in (text or "").splitlines():
        tokens = line.split()
        if len(tokens) != 1 + len(DESCRIBE_FIELDS) or tokens[0] != prefix:
            continue

        numbers = []
        for token in tokens[1:]:
            value = _try_float(token)
            if value is None:
                numbers = []
                break
            numbers.append(value)
        if not numbers:
            continue

        metrics = {}
        for name, value in zip(DESCRIBE_FIELDS, numbers):
            metrics[name] = int(round(value)) if name in ("N", "N*") else value
        return metrics

    raise BridgeError(
        f"无法从 Minitab 输出中解析 C{column} 的描述性统计。原始输出：\n"
        + (text or "<空>")
    )


def parse_numeric_table(text: str) -> list[list]:
    """解析 ``PRINT`` 多列输出表格，返回按行的数值列表。

    例：
        数据
        行      C10       C11
        1  1.01474  0.999521

    ``*``（缺失值）解析为 ``None``。无法识别的行会被跳过。
    """
    rows = []
    for line in (text or "").splitlines():
        tokens = line.split()
        if len(tokens) < 2 or not tokens[0].isdigit():
            continue
        values = []
        for token in tokens[1:]:
            if token == "*":
                values.append(None)
                continue
            try:
                values.append(float(token))
            except ValueError:
                values = []
                break
        if values:
            rows.append(values)
    return rows


def parse_numeric_table_with_header(text: str) -> tuple[list[str], list[list]]:
    """解析带表头的 ``PRINT`` 输出，返回 (列名, 数值行)。

    表头行以 ``行`` / ``Row`` 开头（例如 ``行  标准序 运行序 区组 A B C``），
    数值行以行号开头；``*`` 解析为 ``None``。
    """
    header: list[str] = []
    rows: list[list] = []
    for line in (text or "").splitlines():
        tokens = line.split()
        if len(tokens) < 2:
            continue
        first = tokens[0].lower()
        if first in ("行", "row") and not header:
            header = tokens[1:]
            continue
        if not tokens[0].isdigit():
            continue
        values: list = []
        valid = True
        for token in tokens[1:]:
            if token == "*":
                values.append(None)
                continue
            try:
                values.append(float(token))
            except ValueError:
                valid = False
                break
        if valid and values:
            rows.append(values)

    width = len(rows[0]) if rows else len(header)
    names = header[:width] if header else []
    return names, rows


class MinitabBridge:
    """Minitab COM 会话封装。一个实例对应一个 Minitab 进程/项目。

    生命周期说明（实测结论，2026-12-12）
    ------------------------------------
    Minitab 22.4 的自动化实例执行过修改项目的命令（SET/DESCRIBE/NORMTEST 等）后，
    直接 Quit/断开会在后台弹"是否保存项目"的模态框；窗口隐藏时看不到它，
    表现为 COM 调用和 Python 退出"卡死"。
    本类在 :meth:`shutdown` 里先 ``SaveAs`` 到临时文件再 ``Quit``，弹窗不会再出现，
    Minitab 会在客户端退出后自行关闭。入口脚本额外用 ``os._exit`` 兜底，防止异常情况。
    用户手动打开、被 COM 复用的 Minitab 实例不会被保存或关闭。
    """

    def __init__(
        self,
        visible: bool = DEFAULT_VISIBLE,
        prog_id: str = MINITAB_PROGID,
    ):
        self._closed = False
        self._com_initialized = False
        self._lock_held = False
        _MINITAB_LOCK.acquire()
        self._lock_held = True
        try:
            if pythoncom is None or win32com is None:
                raise BridgeError("当前环境未安装 pywin32 / Minitab COM 依赖")
            self._initial_pids = list_minitab_pids()
            self.cleanup_stale_auto_saves()
            # COM 是按线程初始化的。CLI 的主线程通常已由 win32com 自动初始化，
            # 但 MCP server 等场景会在 worker 线程里调用，必须显式 CoInitialize，
            # 否则 Dispatch 会报"尚未调用 CoInitialize"。
            try:
                pythoncom.CoInitialize()
                self._com_initialized = True
            except Exception as exc:  # noqa: BLE001 - 已初始化（模式不同）时继续尝试
                log.debug("当前线程 COM 初始化被跳过：%s", exc)
            try:
                self.app = win32com.client.Dispatch(prog_id)
                self.app.UserInterface.Visible = bool(visible)
                self.project = self.app.ActiveProject
            except Exception as exc:  # noqa: BLE001 - 统一转成项目内异常
                raise BridgeError(
                    f"无法启动 Minitab（ProgID={prog_id}）：{type(exc).__name__}: {exc}"
                ) from exc

            self._spawned_pids = self._detect_spawned_pids()
            self.version = getattr(self.app, "Version", "未知")
            log.info(
                "已连接 Minitab %s（本进程启动的进程：%s）",
                self.version,
                sorted(self._spawned_pids) or "无（复用已有实例）",
            )
        except Exception:
            self._release_com()
            self._release_lock()
            raise

    def __enter__(self) -> MinitabBridge:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.shutdown()

    def _detect_spawned_pids(self, timeout: float = 3.0) -> set[int]:
        """Dispatch 后可能有约 1-3 秒延迟才出现新进程，轮询确认。"""
        deadline = time.time() + timeout
        while True:
            spawned = list_minitab_pids() - self._initial_pids
            if spawned or time.time() >= deadline:
                return spawned
            time.sleep(0.2)

    # ---------- 基础能力 ----------

    def execute(self, command: str) -> None:
        """执行 Minitab 会话命令，不读取输出。"""
        log.info("Minitab 命令：%s", command.replace("\n", " | "))
        try:
            self.project.ExecuteCommand(command)
        except Exception as exc:  # noqa: BLE001
            raise BridgeError(
                f"Minitab 命令执行失败：\n{command}\n{type(exc).__name__}: {exc}"
            ) from exc

    def last_output_text(self) -> str:
        """读取最后一条命令的全部文本输出（图片输出会被忽略）。"""
        commands = self.project.Commands
        if commands.Count == 0:
            return ""

        command = commands.Item(commands.Count)
        texts = []
        for index in range(1, command.Outputs.Count + 1):
            try:
                text = command.Outputs.Item(index).Text
            except Exception:  # noqa: BLE001 - 图片输出等无 Text 属性
                continue
            if text:
                texts.append(text)
        return "\n".join(texts)

    def run(self, command: str) -> str:
        """执行命令并返回其文本输出。"""
        self.execute(command)
        return self.last_output_text()

    # ---------- 数据输入 ----------

    def set_column(self, values: Iterable[float], column: int = 1) -> None:
        """把一列数值写入 Minitab 的 Cn 列（覆盖原有内容）。"""
        # SET 会把全部数据内嵌到 COM 命令字符串，数据量大时命令过长且
        # COM 传输开销显著。大列直接流式写临时文件，避免额外复制整列到
        # Python list，再由 Minitab READ 导入。
        try:
            row_count = len(values)  # numpy/pandas 序列可直接判断大小
        except TypeError:
            row_count = None

        if row_count is not None and row_count > MAX_SET_ROWS:
            path = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="ascii", newline="\n", suffix=".dat",
                    prefix="ai_data_", delete=False,
                ) as stream:
                    path = Path(stream.name)
                    written = 0
                    chunk: list[str] = []
                    for value in values:
                        chunk.append(repr(float(value)))
                        written += 1
                        if len(chunk) >= 10_000:
                            stream.write("\n".join(chunk) + "\n")
                            chunk.clear()
                    if chunk:
                        stream.write("\n".join(chunk) + "\n")
                if not written:
                    raise BridgeError("没有可写入 Minitab 的数值数据")
                # READ 的 FILE 子命令由 Minitab 直接读取文本文件，避开
                # SET 的超长命令限制。临时文件在同步命令返回后即可删除。
                self.execute(f'READ C{column};\nFILE "{path}".')
            except Exception as exc:  # noqa: BLE001
                if isinstance(exc, BridgeError):
                    raise
                raise BridgeError(
                    f"无法通过临时文件导入 {row_count} 行数据："
                    f"{type(exc).__name__}: {exc}"
                ) from exc
            finally:
                if path is not None:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError as exc:
                        log.warning("清理临时数据文件失败（%s）：%s", path, exc)
            return

        numbers = [float(v) for v in values]
        if not numbers:
            raise BridgeError("没有可写入 Minitab 的数值数据")

        lines = "\n".join(repr(v) for v in numbers)
        self.execute(f"SET C{column}\n{lines}\nEND")

    def set_columns(self, columns: Mapping[int, Sequence[float]]) -> None:
        """按 {列号: 数值序列} 写入多列，供后续双样本/回归等方法使用。"""
        for column, values in columns.items():
            self.set_column(values, column)

    # ---------- 分析方法 ----------

    def describe(self, column: int = 1) -> tuple[dict, str]:
        """执行 ``DESCRIBE Cn``，返回 (统计量 dict, 原始文本)。"""
        raw = self.run(f"DESCRIBE C{column}")
        return parse_describe(raw, column), raw

    def normality(self, column: int = 1) -> tuple[dict, str]:
        """执行 Anderson-Darling 正态性检验，返回 (P 值 dict, 原始文本)。"""
        target = column + 1
        self.execute(f"NORMTEST C{column};\nSPVALUE C{target}.")
        raw = self.run(f"PRINT C{target}")
        return parse_p_value(raw), raw

    # ---------- 过程能力 / 控制图（Minitab 命令 + 存储到列） ----------

    def _last_error(self) -> str:
        try:
            return str(self.app.LastError or "")
        except Exception:  # noqa: BLE001
            return ""

    def _raise_last_error(self, context: str) -> None:
        error = self._last_error()
        if error and "错误" in error:
            raise BridgeError(f"{context}执行失败：\n{error}")

    def read_table(self, print_command: str) -> list[list]:
        """执行像 ``PRINT C10-C12`` 这样的命令并解析成数值表。"""
        return parse_numeric_table(self.run(print_command))

    def capability(
        self,
        column: int = 1,
        lsl=None,
        usl=None,
        target=None,
        subgroup: int = 1,
    ) -> tuple[dict, str]:
        """过程能力分析（正常分布，``CAPA`` 命令）。

        通过 CP/CPK/PP/PPK/CPM/PPMT/SDT/SDO/STARGET 存储子命令把结果写入
        C10-C18，再 PRINT 读取，避免解析中文本地化的报告文本。
        """
        if lsl is None and usl is None:
            raise BridgeError("过程能力分析至少需要提供 LSL 或 USL 之一")

        parts = [f"CAPA C{column} {int(subgroup)}"]
        if lsl is not None:
            parts.append(f"LSPEC {float(lsl)!r}")
        if usl is not None:
            parts.append(f"USPEC {float(usl)!r}")
        if target is not None:
            parts.append(f"TARGET {float(target)!r}")
        parts.extend(
            [
                "CP C10",
                "CPK C11",
                "PP C12",
                "PPK C13",
                "CPM C14",
                "PPMT C15",
                "SDT C16",
                "SDO C17",
                "STARGET C18",
            ]
        )
        self.execute(";\n".join(parts) + ".")
        self._raise_last_error("过程能力分析")

        raw = self.run("PRINT C10-C18")
        rows = parse_numeric_table(raw)
        if not rows or len(rows[0]) < 9:
            raise BridgeError("无法读取过程能力分析结果。原始输出：\n" + (raw or "<空>"))

        keys = ("CP", "CPK", "PP", "PPK", "CPM", "PPMT", "SDT", "SDO", "STARGET")
        metrics = dict(zip(keys, rows[0]))
        return metrics, raw

    def _store_control_chart(self, command: str) -> dict:
        """执行控制图命令并把中心线/控制限/描点存储到 C20-C27。"""
        parts = [
            command,
            "TEST 1",
            "CENLINE C20 C21",
            "CONLIMITS C22 C23 C24 C25",
            "PPOINTS C26 C27",
        ]
        self.execute(";\n".join(parts) + ".")
        self._raise_last_error("控制图分析")

        center_raw_text = self.run("PRINT C20-C21")
        limit_raw_text = self.run("PRINT C22-C25")
        point_raw_text = self.run("PRINT C26-C27")
        center_rows = parse_numeric_table(center_raw_text)
        limit_rows = parse_numeric_table(limit_raw_text)
        point_rows = parse_numeric_table(point_raw_text)
        if not center_rows or not limit_rows or not point_rows:
            raise BridgeError("无法读取控制图结果（中心线/控制限/描点为空）")
        return {
            "center": center_rows[0],
            "limits": limit_rows[0],
            "points": point_rows,
            "raw_print": {
                "center": center_raw_text,
                "limits": limit_raw_text,
                "points": point_raw_text,
            },
        }

    def xbar_r(self, column: int = 1, subgroup: int = 5) -> dict:
        """Xbar-R 控制图（子组在连续行内，子组大小 = subgroup）。"""
        subgroup = int(subgroup)
        if subgroup < 2:
            raise BridgeError("Xbar-R 控制图的子组大小必须 ≥ 2")
        data = self._store_control_chart(f"XRCHART C{column} {subgroup}")
        data["subgroup"] = subgroup
        data["chart"] = "Xbar-R"
        return data

    def imr(self, column: int = 1) -> dict:
        """I-MR 控制图（单值-移动极差，子组大小为 1）。"""
        data = self._store_control_chart(f"IMRCHART C{column}")
        data["subgroup"] = 1
        data["chart"] = "I-MR"
        return data

    # ---------- 测量系统分析（Gage R&R） ----------

    # GAGERR 存储结果的固定行顺序（与 Minitab 方差分量表一致）
    GAGE_SOURCES = (
        "Total Gage R&R",
        "Repeatability",
        "Reproducibility",
        "Operator",
        "Part-to-Part",
        "Total Variation",
    )

    def gage_rr(
        self,
        parts_column: int = 1,
        opers_column: int = 2,
        response_column: int = 3,
        studyvar: float = 6.0,
    ) -> tuple[dict, str]:
        """交叉 Gage R&R（ANOVA 法，``GAGERR`` 命令）。

        结果用 SVARCOMP/SSTDEV/SSTUDYVAR/SDISTINCT 存储到 C10-C15 再读取，
        返回 ``{来源: {variance, pct_contribution, sd, study_var, pct_study_var}}``
        以及可区分类别数（``distinct_categories``）。
        """
        studyvar_text = f"{float(studyvar):g}"
        lines = [
            "GAGERR",
            f"PARTS C{parts_column}",
            f"OPERS C{opers_column}",
            f"RESPONSE C{response_column}",
            f"STUDYVAR {studyvar_text}",
            "SVARCOMP C10 C11",
            "SSTDEV C12",
            "SSTUDYVAR C13 C14",
            "SDISTINCT C15",
        ]
        self.execute(";\n".join(lines) + ".")
        self._raise_last_error("Gage R&R 分析")

        raw = self.run("PRINT C10-C15")
        rows = parse_numeric_table(raw)
        if len(rows) < len(self.GAGE_SOURCES):
            raise BridgeError("无法读取 Gage R&R 结果。原始输出：\n" + (raw or "<空>"))

        result: dict = {}
        for name, row in zip(self.GAGE_SOURCES, rows):
            values = list(row) + [None] * (6 - len(row))
            result[name] = {
                "variance": values[0],
                "pct_contribution": values[1],
                "sd": values[2],
                "study_var": values[3],
                "pct_study_var": values[4],
            }
        result["distinct_categories"] = rows[0][5] if len(rows[0]) > 5 else None
        result["studyvar"] = float(studyvar)
        return result, raw

    # ---------- DOE 设计生成 ----------

    def create_factorial_design(
        self,
        factors: int,
        runs: int | None = None,
        replicates: int = 1,
        center_points: int = 0,
        fraction: int | None = None,
        randomize: bool = True,
        randomize_base: int | None = None,
        brief: int = 3,
    ) -> dict:
        """生成 2 水平全因子/部分因子设计（``FFDESIGN`` 命令）。

        设计通过 ``DESIGN`` 子命令写入工作表，再用 ``PRINT C1-C20`` 读取。
        返回 ``{names, rows, summary_text, raw, factors}``。
        """
        factors = int(factors)
        if factors < 2:
            raise BridgeError("DOE 设计至少需要 2 个因子")

        lines = [f"FFDESIGN {factors}" + (f" {int(runs)}" if runs else "")]
        if fraction is not None:
            lines.append(f"FRACTION {int(fraction)}")
        if replicates and int(replicates) > 1:
            lines.append(f"REPS {int(replicates)}")
        if center_points:
            lines.append(f"CPBLOCK {int(center_points)}")
        if randomize:
            random_line = "RANDOMIZE"
            if randomize_base is not None:
                random_line += f" {int(randomize_base)}"
            lines.append(random_line)
        lines.append(f"BRIEF {int(brief)}")
        lines.append("DESIGN")

        self.execute(";\n".join(lines) + ".")
        self._raise_last_error("DOE 设计生成")
        summary_text = self.last_output_text()
        raw = self.run("PRINT C1-C20")
        names, rows = parse_numeric_table_with_header(raw)
        if not rows:
            raise BridgeError("DOE 设计生成失败：未读取到设计表。\n" + (raw or "<空>"))

        width = len(rows[0])
        if names:
            names = names[:width]
        else:
            names = [f"列{i + 1}" for i in range(width)]
        return {
            "names": names,
            "rows": rows,
            "summary_text": summary_text,
            "raw": raw,
            "factors": factors,
        }

    # ---------- 收尾 ----------

    def _auto_save_path(self) -> str:
        """临时项目文件路径。

        必须每次唯一：固定的文件名会被上一个尚未完全退出的 Minitab 实例锁住，
        导致 SaveAs 弹"文件已锁定"对话框并卡住。旧文件在下次初始化时清理。
        """
        from config.settings import LOGS_DIR

        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        return str(
            LOGS_DIR
            / f"minitab_auto_{os.getpid()}_{uuid.uuid4().hex[:8]}.mpx"
        )

    @staticmethod
    def cleanup_stale_auto_saves(max_age_seconds: int = 0) -> None:
        """清理上一次运行遗留的自动另存项目文件（被占用的文件跳过）。"""
        from config.settings import LOGS_DIR

        if not LOGS_DIR.exists():
            return
        deadline = time.time() - max_age_seconds
        for path in LOGS_DIR.glob("minitab_auto_*.mpx"):
            try:
                if path.stat().st_mtime < deadline:
                    path.unlink()
            except OSError:
                continue

    def _release_com(self) -> None:
        """释放本线程的 COM 初始化（与 __init__ 中的 CoInitialize 配对）。"""
        if not self._com_initialized:
            return
        self._com_initialized = False
        try:
            pythoncom.CoUninitialize()
        except Exception as exc:  # noqa: BLE001
            log.debug("CoUninitialize 失败：%s", exc)

    def _release_lock(self) -> None:
        """释放 Minitab COM 会话互斥锁（幂等）。"""
        if not self._lock_held:
            return
        self._lock_held = False
        try:
            _MINITAB_LOCK.release()
        except RuntimeError:
            pass

    def shutdown(self) -> None:
        """干净地结束本次分析启动的 Minitab 实例。

        实测（Minitab 22.4，2026-12-12）
        --------------------------------
        项目被修改后直接 ``Quit()`` 或断开 COM，Minitab 会弹一个"是否保存项目"
        的模态框；窗口隐藏时看不到它，表现为 COM 调用/解释器退出"卡死"。
        解决办法：退出前先 ``Project.SaveAs()`` 到临时文件，项目变成"已保存"，
        ``Quit()`` 后不再弹框，Minitab 会在客户端退出后自行关闭。

        用户手动打开、被复用的 Minitab 实例（``_spawned_pids`` 为空）不会被保存/关闭。
        """
        if self._closed:
            return
        self._closed = True

        try:
            if not self._spawned_pids:
                log.info("Minitab 为复用实例（非本进程启动），跳过保存与关闭")
                return

            try:
                save_path = self._auto_save_path()
                self.project.SaveAs(save_path)
                log.info("已自动另存临时项目，避免退出保存弹窗：%s", save_path)
            except Exception as exc:  # noqa: BLE001 - 另存失败时仍尝试退出
                log.warning("自动另存项目失败（退出时可能弹保存提示）：%s", exc)

            try:
                self.app.Quit()
                log.info("已请求 Minitab 退出")
            except Exception as exc:  # noqa: BLE001
                log.warning("请求 Minitab 退出失败：%s", exc)
        finally:
            self._release_com()
            self._release_lock()
