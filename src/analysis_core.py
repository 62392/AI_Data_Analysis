# -*- coding: utf-8 -*-
"""分析核心：Excel 读取、列解析、方法调度、结果落盘。

这一层不依赖 tkinter，也不直接解析 Minitab 文本；CLI、GUI、Agent 都调用它。
"""
from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
import logging
import math
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Sequence

import numpy as np
import pandas as pd

from config.settings import DEFAULT_ALPHA, DEFAULT_VISIBLE, REPORTS_DIR, get_engine_mode
from . import interpret as interpret_module
from . import report
from .common import clean_label, log_progress, now_iso
from .methods import METHODS, MethodSpec, get_method
from .mtb_bridge import BridgeError, MinitabBridge
from .progress import ProgressCallback, TaskCancelled, TaskProgress
from .python_bridge import PythonStatsBridge

log = logging.getLogger(__name__)


class AnalysisError(RuntimeError):
    """分析流程中的业务错误（可直接展示给用户）。"""


# 用户主动取消任务时抛出（与 ``src.progress.TaskCancelled`` 为同一类型）
AnalysisCancelled = TaskCancelled


_CSV_SHEET_NAME = "CSV"
_CSV_ENCODINGS = ("utf-8-sig", "gb18030", "gbk", "latin1")

# 线程安全的读表 LRU 缓存：按 (规范路径, mtime_ns, 文件大小, sheet, header_row) 键控，
# 磁盘文件一旦改动（mtime 或 size 变化）自动失效；命中时返回深拷贝隔离调用方修改。
_SHEET_CACHE_MAXSIZE = 16
_SHEET_LIST_CACHE_MAXSIZE = 32
_SHEET_CACHE_LOCK = threading.RLock()
_SHEET_CACHE: OrderedDict[tuple[str, int, int, str | int, int], pd.DataFrame] = OrderedDict()
_SHEET_LIST_CACHE: OrderedDict[tuple[str, int, int], tuple[str, ...]] = OrderedDict()
_SHEET_CACHE_STATS = {"hits": 0, "misses": 0, "sheet_list_hits": 0, "sheet_list_misses": 0}


def _file_cache_signature(file) -> tuple[str, int, int] | None:
    """获取文件缓存签名 (规范绝对路径, mtime_ns, size)；非路径或文件不存在时返回 None。"""
    if not isinstance(file, (str, Path)):
        return None
    try:
        resolved = Path(file).resolve()
        st = resolved.stat()
    except OSError:
        return None
    return (str(resolved), int(st.st_mtime_ns), int(st.st_size))


def clear_sheet_cache() -> None:
    """清空工作表列表与数据表读取缓存，并重置统计计数。"""
    with _SHEET_CACHE_LOCK:
        _SHEET_CACHE.clear()
        _SHEET_LIST_CACHE.clear()
        for key in _SHEET_CACHE_STATS:
            _SHEET_CACHE_STATS[key] = 0


def sheet_cache_info() -> dict[str, int]:
    """返回当前读表缓存命中/未命中统计与条目数。"""
    with _SHEET_CACHE_LOCK:
        return {
            "hits": _SHEET_CACHE_STATS["hits"],
            "misses": _SHEET_CACHE_STATS["misses"],
            "currsize": len(_SHEET_CACHE),
            "maxsize": _SHEET_CACHE_MAXSIZE,
            "sheet_list_hits": _SHEET_CACHE_STATS["sheet_list_hits"],
            "sheet_list_misses": _SHEET_CACHE_STATS["sheet_list_misses"],
            "sheet_list_currsize": len(_SHEET_LIST_CACHE),
            "sheet_list_maxsize": _SHEET_LIST_CACHE_MAXSIZE,
        }


def _cache_put(cache: OrderedDict, key, value, maxsize: int) -> None:
    if key in cache:
        cache.move_to_end(key)
    cache[key] = value
    while len(cache) > maxsize:
        cache.popitem(last=False)


def _is_csv(file) -> bool:
    return isinstance(file, (str, Path)) and Path(file).suffix.lower() == ".csv"


def _normalize_header_row(header_row: int = 1) -> int:
    try:
        value = int(header_row)
    except (TypeError, ValueError) as exc:
        raise AnalysisError(f"表头行号必须是正整数，收到：{header_row!r}") from exc
    if value < 1:
        raise AnalysisError(f"表头行号必须 ≥ 1，当前为 {value}")
    return value


def _read_csv(file, *, header_row: int = 1) -> pd.DataFrame:
    path = Path(file)
    if not path.exists():
        raise AnalysisError(f"找不到数据文件：{file}")
    header_idx = _normalize_header_row(header_row) - 1
    last_exc: Exception | None = None
    for encoding in _CSV_ENCODINGS:
        try:
            return pd.read_csv(path, encoding=encoding, header=header_idx)
        except UnicodeDecodeError as exc:
            last_exc = exc
            continue
        except Exception as exc:  # noqa: BLE001
            raise AnalysisError(f"读取 CSV 失败：{type(exc).__name__}: {exc}") from exc
    raise AnalysisError(f"读取 CSV 失败（编码无法识别）：{last_exc}")


def list_sheets(file) -> list[str]:
    if _is_csv(file):
        if not Path(file).exists():
            raise AnalysisError(f"找不到数据文件：{file}")
        return [_CSV_SHEET_NAME]
    sig = _file_cache_signature(file)
    if sig is not None:
        with _SHEET_CACHE_LOCK:
            cached = _SHEET_LIST_CACHE.get(sig)
            if cached is not None:
                _SHEET_LIST_CACHE.move_to_end(sig)
                _SHEET_CACHE_STATS["sheet_list_hits"] += 1
                return list(cached)
            _SHEET_CACHE_STATS["sheet_list_misses"] += 1
    try:
        with pd.ExcelFile(file, engine="openpyxl") as excel:
            sheets = tuple(excel.sheet_names)
    except FileNotFoundError as exc:
        raise AnalysisError(f"找不到 Excel 文件：{file}") from exc
    except Exception as exc:  # noqa: BLE001
        raise AnalysisError(f"读取 Excel 失败：{type(exc).__name__}: {exc}") from exc
    if sig is not None:
        with _SHEET_CACHE_LOCK:
            _cache_put(_SHEET_LIST_CACHE, sig, sheets, _SHEET_LIST_CACHE_MAXSIZE)
    return list(sheets)


def read_sheet(file, sheet=None, *, header_row: int = 1, use_cache: bool = True) -> pd.DataFrame:
    header_num = _normalize_header_row(header_row)
    header_idx = header_num - 1
    is_csv = _is_csv(file)
    if is_csv and sheet not in (None, "", 0, _CSV_SHEET_NAME):
        raise AnalysisError(
            f"CSV 文件只包含单一数据表（可用工作表：{_CSV_SHEET_NAME}），收到：{sheet!r}"
        )

    sig = _file_cache_signature(file) if use_cache else None
    cache_key: tuple[str, int, int, str | int, int] | None = None
    if sig is not None:
        if is_csv:
            sheet_key: str | int = _CSV_SHEET_NAME
        elif sheet is None or sheet == 0:
            with _SHEET_CACHE_LOCK:
                known_sheets = _SHEET_LIST_CACHE.get(sig)
            sheet_key = known_sheets[0] if known_sheets else 0
        elif isinstance(sheet, int):
            with _SHEET_CACHE_LOCK:
                known_sheets = _SHEET_LIST_CACHE.get(sig)
            if known_sheets and 0 <= sheet < len(known_sheets):
                sheet_key = known_sheets[sheet]
            else:
                sheet_key = sheet
        else:
            sheet_key = str(sheet)
        cache_key = (sig[0], sig[1], sig[2], sheet_key, header_num)
        with _SHEET_CACHE_LOCK:
            cached_df = _SHEET_CACHE.get(cache_key)
            if cached_df is not None:
                _SHEET_CACHE.move_to_end(cache_key)
                _SHEET_CACHE_STATS["hits"] += 1
                return cached_df.copy(deep=True)
            _SHEET_CACHE_STATS["misses"] += 1

    if is_csv:
        df = _read_csv(file, header_row=header_num)
    else:
        try:
            df = pd.read_excel(
                file,
                sheet_name=sheet if sheet is not None else 0,
                header=header_idx,
                engine="openpyxl",
            )
        except FileNotFoundError as exc:
            raise AnalysisError(f"找不到 Excel 文件：{file}") from exc
        except ValueError as exc:
            sheets = list_sheets(file)
            raise AnalysisError(
                f"工作表 {sheet!r} 不存在。可用工作表：{'、'.join(sheets)}"
            ) from exc
        except Exception as exc:  # noqa: BLE001
            raise AnalysisError(f"读取 Excel 失败：{type(exc).__name__}: {exc}") from exc

    if cache_key is not None:
        with _SHEET_CACHE_LOCK:
            _cache_put(_SHEET_CACHE, cache_key, df.copy(deep=True), _SHEET_CACHE_MAXSIZE)
    return df


def suggest_header_row(df: pd.DataFrame, current_header_row: int = 1, max_scan: int = 8) -> int | None:
    """当当前表头含大量 Unnamed 列时，从前几行中启发式建议真实表头行号（1 基）。"""
    if df.empty or df.shape[1] < 2:
        return None
    unnamed_ratio = sum(1 for col in df.columns if str(col).startswith("Unnamed:")) / df.shape[1]
    if unnamed_ratio < 0.5:
        return None
    limit = min(max_scan, len(df))
    for offset in range(limit):
        row = df.iloc[offset]
        non_null = int(row.notna().sum())
        if non_null >= max(2, int(df.shape[1] * 0.5)):
            # 表头行通常以非纯数字文本为主
            numeric_cnt = int(pd.to_numeric(row, errors="coerce").notna().sum())
            if numeric_cnt < non_null * 0.6:
                return int(current_header_row) + offset + 1
    return None


_SUMMARY_ROW_RE = re.compile(
    r"^(合计|总计|汇总|小计|总和|求和|平均|均值|total|grand\s*total|subtotal|sum|average|mean)\s*[:：]?$",
    re.IGNORECASE,
)


def _to_finite_numeric(series: pd.Series) -> pd.Series:
    """将序列安全转为数值并把 ±inf 清洗为 NaN，防止 Excel #DIV/0! 或无穷值导致统计/绘图崩溃。"""
    if pd.api.types.is_bool_dtype(series):
        return pd.Series(np.nan, index=series.index, dtype=float)
    num = pd.to_numeric(series, errors="coerce")
    if num.empty:
        return num
    arr = num.to_numpy(dtype=float, copy=False)
    if np.isinf(arr).any():
        return num.mask(~np.isfinite(arr), np.nan)
    return num


def detect_summary_rows(df: pd.DataFrame) -> dict | None:
    """检测数据表末尾是否混入 Excel 合计/汇总（SUM）行。

    返回字典 ``{"rows": [1基行号...], "sum_match_cols": int, "reason": str, "suggested_filter": dict | None}``，
    若未检测到则返回 ``None``。
    """
    if df is None or len(df) < 5 or df.shape[1] < 2:
        return None

    n_rows, n_cols = df.shape
    last_pos = n_rows - 1
    min_pos = max(4, n_rows - 3)

    # 预先抽取候选数值列数组（每列最多转换 1 次，文本列按末尾 3 行快速短路，5 万行下 <5ms）
    numeric_cols: list[tuple[int, np.ndarray]] = []
    tail_slice = slice(min_pos, last_pos + 1)
    for idx in range(n_cols):
        series = df.iloc[:, idx]
        if pd.api.types.is_bool_dtype(series):
            continue
        if pd.api.types.is_numeric_dtype(series):
            arr = series.to_numpy(dtype=float, copy=False)
            tail_vals = arr[tail_slice]
            if np.isfinite(tail_vals).any():
                numeric_cols.append((idx, arr))
        else:
            tail_num = pd.to_numeric(series.iloc[tail_slice], errors="coerce").to_numpy(dtype=float)
            if np.isfinite(tail_num).any():
                arr = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
                numeric_cols.append((idx, arr))

    matched_pos: int | None = None
    keyword_hit: tuple[int, str] | None = None
    sum_match_cols = 0
    numeric_sep_candidate: tuple[int, float] | None = None

    for pos in range(last_pos, min_pos - 1, -1):
        row = df.iloc[pos]
        if bool(row.isna().all()):
            continue

        # 1) 文本关键字识别（如“合计”“总计”“Total”）
        cur_keyword: tuple[int, str] | None = None
        for idx in range(n_cols):
            val = row.iloc[idx]
            if pd.isna(val):
                continue
            text = str(val).strip()
            if text and _SUMMARY_ROW_RE.match(text):
                cur_keyword = (idx, text)
                break

        # 2) 数值求和特征识别（即使没有写“合计”二字也能识别 =SUM(...) 行）
        cur_sum_matches = 0
        cur_sep_candidate: tuple[int, float] | None = None
        for idx, arr in numeric_cols:
            lv = float(arr[pos])
            if not np.isfinite(lv):
                continue
            prev_slice = arr[:pos]
            finite_mask = np.isfinite(prev_slice)
            valid_cnt = int(finite_mask.sum())
            if valid_cnt < 4:
                continue
            prev_vals = prev_slice[finite_mask]
            prev_sum = float(prev_vals.sum())
            if abs(prev_sum) <= 1e-9:
                continue
            rel_err = abs(lv - prev_sum) / abs(prev_sum)
            max_abs_prev = float(np.max(np.abs(prev_vals)))
            if rel_err <= 0.01 and max_abs_prev > 0 and abs(lv) > 2.5 * max_abs_prev:
                cur_sum_matches += 1
                if cur_sep_candidate is None:
                    max_prev = float(np.max(prev_vals))
                    if lv > max_prev:
                        cur_sep_candidate = (idx, max_prev)

        if cur_keyword is not None or cur_sum_matches >= 3:
            matched_pos = pos
            keyword_hit = cur_keyword
            sum_match_cols = cur_sum_matches
            numeric_sep_candidate = cur_sep_candidate
            break

    if matched_pos is None:
        return None

    pos = matched_pos
    prev = df.iloc[:pos]

    # 构造一条干净可追溯的筛选规则供一键排除
    suggested_filter: dict | None = None
    if pos == last_pos and keyword_hit is not None:
        k_idx, k_text = keyword_hit
        suggested_filter = {
            "column": k_idx,
            "column_name": str(df.columns[k_idx]),
            "operator": "不等于",
            "value": k_text,
        }
    else:
        # 优先寻找在正常数据行全部非空、而在汇总行及尾部空/备注行均为空的列
        for idx in range(df.shape[1]):
            if bool(prev.iloc[:, idx].notna().all()) and bool(df.iloc[pos:, idx].isna().all()):
                suggested_filter = {
                    "column": idx,
                    "column_name": str(df.columns[idx]),
                    "operator": "非空",
                    "value": "",
                }
                break
        if suggested_filter is None and numeric_sep_candidate is not None:
            n_idx, max_prev = numeric_sep_candidate
            tail_num = pd.to_numeric(df.iloc[pos:, n_idx], errors="coerce")
            if bool((tail_num.isna() | (tail_num > max_prev)).all()):
                suggested_filter = {
                    "column": n_idx,
                    "column_name": str(df.columns[n_idx]),
                    "operator": "<=",
                    "value": f"{max_prev:g}",
                }
        if suggested_filter is None and keyword_hit is not None:
            k_idx, k_text = keyword_hit
            suggested_filter = {
                "column": k_idx,
                "column_name": str(df.columns[k_idx]),
                "operator": "不等于",
                "value": k_text,
            }

    row_no = pos + 1
    if sum_match_cols >= 3:
        tail_note = f"（其后另有 {last_pos - pos} 行）" if pos < last_pos else ""
        reason = (
            f"检测到末尾第 {row_no} 行{tail_note}疑似 Excel 合计/汇总行（{sum_match_cols} 列数值约等于前 {pos} 行之和），"
            "若不排除会导致 Pearson 相关系数 r 虚高至 1.000。"
        )
    else:
        assert keyword_hit is not None
        reason = f"检测到末尾第 {row_no} 行包含汇总标记「{keyword_hit[1]}」，若不排除会影响统计分析结果。"

    return {
        "rows": [row_no],
        "sum_match_cols": sum_match_cols,
        "reason": reason,
        "suggested_filter": suggested_filter,
    }


def list_columns(file, sheet=None, *, header_row: int = 1) -> list[dict]:
    """列出所有列及有效数值个数，供 GUI/CLI 选择。"""
    df = read_sheet(file, sheet, header_row=header_row)
    columns = []
    for index in range(df.shape[1]):
        series = df.iloc[:, index]
        numeric = pd.to_numeric(series, errors="coerce")
        valid = int(numeric.notna().sum())
        columns.append(
            {
                "index": index,
                "name": str(df.columns[index]),
                "valid_numeric": valid,
                "total": int(len(series)),
                "is_numeric": valid > 0,
            }
        )
    return columns


def apply_row_filters(df: pd.DataFrame, filters=None) -> pd.DataFrame:
    """按列序号应用 AND 条件，返回原 DataFrame 的行子集。"""
    if not filters:
        return df
    mask = pd.Series(True, index=df.index)
    for rule in filters or []:
        try:
            index = int(rule["column"])
            operator = str(rule["operator"])
            value = str(rule.get("value", ""))
        except (KeyError, TypeError, ValueError) as exc:
            raise AnalysisError(f"无效的数据筛选条件：{rule!r}") from exc
        if not 0 <= index < df.shape[1]:
            raise AnalysisError(f"筛选列序号 {index + 1} 超出范围")
        series = df.iloc[:, index]
        if operator in ("为空", "非空"):
            current = series.isna()
            mask &= current if operator == "为空" else ~current
            continue
        if not value:
            raise AnalysisError(f"筛选条件「{df.columns[index]}」缺少比较值")

        numeric = _to_finite_numeric(series)
        numeric_value = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
        use_numeric = numeric.notna().sum() > 0 and pd.notna(numeric_value) and np.isfinite(float(numeric_value))
        left = numeric if use_numeric else series.astype("string")
        right = float(numeric_value) if use_numeric else value
        if operator == "等于":
            current = left == right
        elif operator == "不等于":
            current = left != right
        elif operator == "包含":
            current = series.astype("string").str.contains(value, regex=False, na=False)
        elif operator == ">":
            current = left > right
        elif operator == ">=":
            current = left >= right
        elif operator == "<":
            current = left < right
        elif operator == "<=":
            current = left <= right
        else:
            raise AnalysisError(f"不支持的筛选运算符：{operator}")
        mask &= current.fillna(False)
    return df.loc[mask].copy()


def _resolve_column(df: pd.DataFrame, column) -> int:
    """把列名、0 基序号或 1 基序号统一解析为 0 基列索引。"""
    if isinstance(column, (int, np.integer)) and not isinstance(column, bool):
        index = int(column)
        if 0 <= index < df.shape[1]:
            return index
        raise AnalysisError(f"列序号 {index} 超出范围（共 {df.shape[1]} 列）")

    names = list(df.columns)
    if column in names:
        return names.index(column)

    text = str(column)
    if text.isdigit():
        index = int(text) - 1
        if 0 <= index < df.shape[1]:
            return index

    raise AnalysisError(
        f"找不到列 {column!r}。当前工作表列：{'、'.join(str(n) for n in names)}"
    )


def _expand_column_kinds(kinds, n: int) -> list[str]:
    """展开列类型定义；支持单个以 ``*`` 结尾的变长前缀（如 ``("auto*", "numeric")``）。"""
    if not kinds:
        return ["numeric"] * n
    items = [str(k) for k in kinds]
    starred = [i for i, k in enumerate(items) if k.endswith("*")]
    if len(starred) == 1:
        pos = starred[0]
        base = items[pos][:-1] or "numeric"
        repeat = n - (len(items) - 1)
        if repeat < 0:
            raise AnalysisError(
                f"方法列类型定义数量 {len(items)} 与所选列数 {n} 不一致"
            )
        return items[:pos] + [base] * repeat + items[pos + 1 :]
    if len(items) != n:
        raise AnalysisError(
            f"方法列类型定义数量 {len(items)} 与所选列数 {n} 不一致"
        )
    return items


def _extract_columns(
    file,
    sheet,
    columns,
    kinds=None,
    filters=None,
    dataframe: pd.DataFrame | None = None,
    header_row: int = 1,
    align_rows: bool = True,
) -> list[tuple[str, np.ndarray]]:
    """读取所选列；``align_rows=True`` 时按行成对剔除缺失值，``False`` 时按列独立保留全部有效值。

    ``kinds`` 指定每列类型（``"numeric"`` / ``"category"`` / ``"auto"``，支持变长 ``"auto*"``），
    默认全部数值。分类列保留为字符串数组（用于方差分析、混合回归等）。
    """
    source_df = (
        dataframe
        if dataframe is not None
        else read_sheet(file, sheet, header_row=header_row)
    )
    df = apply_row_filters(source_df, filters)
    if df.empty:
        raise AnalysisError("筛选条件没有匹配的数据行")
    indices = []
    names = []
    for column in columns:
        index = _resolve_column(df, column)
        indices.append(index)
        names.append(str(df.columns[index]))

    raw_kinds = _expand_column_kinds(kinds, len(indices))
    resolved_kinds: list[str] = []
    data = {}
    for i, (index, kind) in enumerate(zip(indices, raw_kinds)):
        series = df.iloc[:, index]
        if kind == "auto":
            if pd.api.types.is_bool_dtype(series):
                eff_kind = "category"
            else:
                non_null = int(series.notna().sum())
                num_s = _to_finite_numeric(series)
                valid_num = int(num_s.notna().sum())
                eff_kind = "numeric" if (valid_num > 0 and valid_num >= non_null * 0.5) else "category"
        else:
            eff_kind = kind
        resolved_kinds.append(eff_kind)
        if eff_kind == "category":
            cat_s = series.astype("string")
            data[f"col{i}"] = cat_s.mask(cat_s.str.strip() == "", pd.NA)
        else:
            data[f"col{i}"] = _to_finite_numeric(series)

    kinds = resolved_kinds

    numeric = pd.DataFrame(data)

    empty = [
        names[i]
        for i in range(len(names))
        if int(numeric.iloc[:, i].notna().sum()) == 0
    ]
    if empty:
        raise AnalysisError(f"列 {'、'.join(repr(name) for name in empty)} 没有有效数据")

    if align_rows:
        paired = numeric.dropna(how="any")
        if paired.empty:
            raise AnalysisError(
                "所选列没有同时有效的数值行：已按行对齐剔除缺失值，但没有剩余可用数据"
            )
        resolved = []
        for i, kind in enumerate(kinds):
            column_values = paired.iloc[:, i]
            if kind == "category":
                array = column_values.astype(str).to_numpy(dtype=object)
            else:
                array = column_values.to_numpy(dtype=float)
            resolved.append((names[i], array))
        return resolved

    resolved = []
    for i, kind in enumerate(kinds):
        column_values = numeric.iloc[:, i].dropna()
        if kind == "category":
            array = column_values.astype(str).to_numpy(dtype=object)
        else:
            array = column_values.to_numpy(dtype=float)
        resolved.append((names[i], array))
    return resolved


def supported_methods() -> list[dict]:
    return [
        {
            "label": spec.label,
            "engine": spec.engine,
            "n_columns": spec.n_columns,
            "min_columns": spec.min_columns,
            "max_columns": spec.max_columns,
            "column_requirement": spec.column_requirement(),
            "description": spec.description,
            "column_roles": list(spec.column_roles),
            "params": [
                {
                    "key": key,
                    "label": label,
                    "default": (
                        None
                        if default is None
                        or (isinstance(default, float) and math.isnan(default))
                        else float(default)
                    ),
                    "required": default is None,
                    "optional": isinstance(default, float) and math.isnan(default),
                }
                for key, default, label in spec.params
            ],
        }
        for spec in METHODS.values()
    ]


@contextmanager
def stats_bridge_session(
    *,
    need_minitab: bool,
    visible: bool = DEFAULT_VISIBLE,
    bridge=None,
    keep_bridge: bool = False,
    engine_mode: str | None = None,
):
    """统一管理 Minitab COM / 纯 Python 降级桥接会话生命周期。

    Yields ``(active_bridge, engine_label)``：
    - ``need_minitab=False`` → ``(None, "Python")``
    - 外部显式传入 ``bridge`` → 复用调用方实例且退出时不关闭
    - ``engine_mode="python"`` → 直接使用 ``PythonStatsBridge``
    - ``engine_mode="auto"``（默认）→ 优先启动 Minitab COM，若不可用则自动无缝降级至 ``PythonStatsBridge``
    - ``engine_mode="minitab"`` → 严格要求 Minitab COM，失败抛 ``AnalysisError``
    """
    if not need_minitab:
        yield None, "Python"
        return

    if bridge is not None:
        label = "Python (Fallback)" if getattr(bridge, "is_python_fallback", False) else "Minitab COM"
        yield bridge, label
        return

    mode = (engine_mode or get_engine_mode()).strip().lower()
    active_bridge = None
    engine_label = "Minitab COM"
    try:
        if mode == "python":
            log_progress(log, "引擎", "已启用纯 Python 模式，使用内置统计内核执行")
            active_bridge = PythonStatsBridge(reason="configured_python_mode")
            engine_label = "Python (Fallback)"
        else:
            try:
                log_progress(log, "Minitab", "正在启动 Minitab COM 引擎…")
                active_bridge = MinitabBridge(visible=visible)
                engine_label = "Minitab COM"
            except BridgeError as exc:
                if mode == "minitab":
                    raise AnalysisError(str(exc)) from exc
                log_progress(
                    log,
                    "警告",
                    f"Minitab 不可用（{exc}），已自动无缝降级至纯 Python 统计引擎",
                    level=logging.WARNING,
                )
                active_bridge = PythonStatsBridge(reason=str(exc))
                engine_label = "Python (Fallback)"
        yield active_bridge, engine_label
    finally:
        if active_bridge is not None and not keep_bridge:
            try:
                active_bridge.shutdown()
            except Exception as exc:  # noqa: BLE001 - 清理失败不应吞掉分析结果
                log.warning("关闭统计引擎会话失败：%s", exc)


def finalize_run_result(
    result: dict,
    run_dir: Path,
    *,
    raw_text: str | None = None,
    interpret: bool = True,
    custom_interpretation: dict | None = None,
) -> dict:
    """统一完成原始日志保存、AI 解读生成、JSON/Markdown 报告落盘与路径回填。"""
    if raw_text:
        raw_path = report.save_raw(run_dir, raw_text)
        result["raw_log"] = str(raw_path)

    if interpret:
        if custom_interpretation is not None:
            interpretation = dict(custom_interpretation)
            if interpret_module._should_use_llm(None):
                try:
                    interpretation["llm_text"] = interpret_module._llm_interpretation(result)
                    interpretation["provider"] = "llm"
                except Exception as exc:  # noqa: BLE001
                    log.warning("综合分析 LLM 解读失败，已保留本地汇总：%s", exc)
            result["interpretation"] = interpretation
        else:
            log_progress(log, "解读", f"正在生成「{result.get('method', '分析')}」的统计解读与建议…")
            try:
                result["interpretation"] = interpret_module.build_interpretation(result)
            except Exception as exc:  # noqa: BLE001 - 解读失败不影响分析结果
                log.warning("生成解读失败：%s", exc)

    report.save_json(result, run_dir)
    report.save_markdown(result, run_dir)

    result["run_dir"] = str(run_dir)
    result["report_md"] = str(run_dir / "report.md")
    result["result_json"] = str(run_dir / "result.json")
    return result


def run_analysis(
    file,
    sheet,
    columns,
    method: str = "描述性统计",
    *,
    alpha: float = DEFAULT_ALPHA,
    out_root=None,
    visible: bool = DEFAULT_VISIBLE,
    bridge: MinitabBridge | None = None,
    keep_bridge: bool = False,
    make_charts: bool = True,
    params: dict | None = None,
    interpret: bool = True,
    row_filters: list[dict] | None = None,
    dataframe: pd.DataFrame | None = None,
    header_row: int = 1,
    engine_mode: str | None = None,
    progress_callback: ProgressCallback | None = None,
    cancel_event=None,
) -> dict:
    """执行一次完整分析：读数据 → 调用引擎 → 出图 → 生成报告目录。

    参数 ``progress_callback(percent, message)`` / ``cancel_event``
    ------------------------------------------------------------
    - 可选的进度回调（0–100）与 ``threading.Event``；
    - 取消为协作式：在各阶段边界检查，触发后清理报告目录并抛出 ``AnalysisCancelled``。

    参数 ``bridge`` / ``keep_bridge``
    --------------------------------
    - 由本函数创建的 Minitab 实例，默认在分析结束后调用 ``shutdown()`` 关闭
      （先自动另存再退出，避免"是否保存项目"弹窗阻塞，详见 mtb_bridge 文档）；
    - 调用方自己传入 ``bridge`` 时，本函数不会关闭它，由调用方负责；
    - 需要在一个 Minitab 会话里连续跑多次分析时，传 ``keep_bridge=True``。
    """
    spec: MethodSpec = get_method(method)
    progress = TaskProgress(progress_callback, cancel_event)
    progress.update(2, f"正在校验「{spec.label}」参数…")
    if not 0.0 < float(alpha) < 1.0:
        raise AnalysisError(f"显著性水平 α 必须在 (0, 1) 之间，当前为 {alpha}")

    column_list = list(columns) if isinstance(columns, (list, tuple)) else [columns]
    if spec.n_columns is None:
        if not spec.min_columns <= len(column_list) <= spec.max_columns:
            raise AnalysisError(
                f"方法 {spec.label} 需要 {spec.column_requirement()}，"
                f"实际选择了 {len(column_list)} 列"
            )
    elif len(column_list) != spec.n_columns:
        raise AnalysisError(
            f"方法 {spec.label} 需要 {spec.n_columns} 列，实际选择了 {len(column_list)} 列"
        )

    # 合并方法参数：注册表默认值 + 调用方覆盖值。
    # 默认值 None = 必填；NaN = 可选（未提供时为 None）；数值 = 默认值。
    method_params: dict[str, float | None] = {}
    required: dict[str, str] = {}
    for key, default, label in spec.params:
        if default is None:
            method_params[key] = None
            required[key] = label
        elif isinstance(default, float) and math.isnan(default):
            method_params[key] = None
        else:
            method_params[key] = float(default)

    for key, value in (params or {}).items():
        if key not in method_params:
            allowed = "、".join(method_params) or "无"
            raise AnalysisError(
                f"方法 {spec.label} 不支持参数 {key!r}（可用参数：{allowed}）"
            )
        try:
            method_params[key] = float(value)
        except (TypeError, ValueError) as exc:
            raise AnalysisError(f"参数 {key} 的值必须是数字，收到 {value!r}") from exc

    missing = [key for key in required if method_params[key] is None]
    if missing:
        labels = "、".join(f"{key}（{required[key]}）" for key in missing)
        raise AnalysisError(f"方法 {spec.label} 缺少必需参数：{labels}")

    header_row = _normalize_header_row(header_row)
    progress.update(5, "正在提取分析列数据…")
    resolved = _extract_columns(
        file,
        sheet,
        column_list,
        spec.column_kinds or None,
        row_filters,
        dataframe=dataframe,
        header_row=header_row,
        align_rows=spec.align_rows,
    )
    sizes = [int(arr.size) for _, arr in resolved]
    effective_n = sizes[0] if len(set(sizes)) <= 1 else int(sum(sizes))
    named_columns: dict[str, np.ndarray] = {}
    for name, values in resolved:
        key = name
        suffix = 2
        while key in named_columns:  # 表头重名时自动区分
            key = f"{name} #{suffix}"
            suffix += 1
        named_columns[key] = values

    progress.update(12, "数据准备完成，正在启动统计引擎…")
    run_dir = report.new_run_dir(out_root or REPORTS_DIR)
    ctx = {
        "alpha": float(alpha),
        "chart_dir": run_dir / "charts",
        "make_charts": make_charts,
        "params": method_params,
    }

    started_at = now_iso()
    start_time = time.perf_counter()
    col_summary = "、".join(clean_label(name) or name for name, _ in resolved)
    used_engine = "Minitab COM" if spec.engine == "minitab" else "Python"
    try:
        with stats_bridge_session(
            need_minitab=(spec.engine == "minitab"),
            visible=visible,
            bridge=bridge,
            keep_bridge=keep_bridge,
            engine_mode=engine_mode,
        ) as (engine_bridge, used_engine):
            log_progress(
                log,
                "分析",
                f"开始执行「{spec.label}」[{used_engine}] · 列：{col_summary}（n={effective_n:,}，α={float(alpha):g}）",
            )
            progress.update(25, f"正在执行「{spec.label}」[{used_engine}]…")
            payload = spec.runner(engine_bridge, named_columns, ctx)
            progress.update(80, "统计计算完成，正在整理结果…")
    except TaskCancelled:
        shutil.rmtree(run_dir, ignore_errors=True)
        log_progress(log, "取消", f"「{spec.label}」已被用户取消，已清理未完成的报告目录", level=logging.WARNING)
        raise
    except BridgeError as exc:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise AnalysisError(str(exc)) from exc
    except Exception:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise

    duration = time.perf_counter() - start_time

    result = {
        "method": spec.label,
        "method_description": spec.description,
        "engine": used_engine,
        "input": {
            "file": str(file),
            "sheet": str(sheet) if sheet is not None else "",
            "header_row": header_row,
            "columns": [name for name, _ in resolved],
            "n": effective_n,
            "row_filters": list(row_filters or []),
        },
        "alpha": float(alpha),
        "params": method_params,
        "metrics": payload.get("metrics", {}),
        "conclusion": payload.get("conclusion", ""),
        "charts": payload.get("charts", []),
        "tables": payload.get("tables", []),
        "raw_log": None,
        "started_at": started_at,
        "finished_at": now_iso(),
        "duration_sec": round(duration, 2),
    }

    progress.update(88, "正在生成统计解读与报告文件…", check=False)
    finalize_run_result(
        result,
        run_dir,
        raw_text=payload.get("raw") or None,
        interpret=interpret,
    )
    progress.update(100, f"「{spec.label}」完成", check=False)

    log_progress(
        log,
        "完成",
        f"「{spec.label}」执行完成（n={result['input']['n']:,}，图表 {len(result['charts'])} 张，耗时 {duration:.2f}s）→ {run_dir}",
    )
    return result
