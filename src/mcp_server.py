# -*- coding: utf-8 -*-
"""本地 MCP server：把 AI 数据分析工作台的能力暴露给 Agent。

启动（stdio，由 MCP 客户端拉起）：
    .venv\\Scripts\\python.exe mcp_server.py

设计约定
--------
- 所有工具返回 JSON 文本：成功 ``{"ok": true, ...}``，失败
  ``{"ok": false, "error": ..., "error_type": ...}``；
- stdout 专用于 MCP 协议，日志只写 ``logs/workbench.log`` 和 stderr；
- 相对路径按项目根目录解析，Agent 不必关心服务进程的当前目录；
- 每次分析仍复用 ``analysis_core.run_analysis``，自动落盘 JSON + Markdown + 图表。
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from config.settings import BASE_DIR, REPORTS_DIR
from . import analysis_core as core
from . import doe
from . import explorer
from . import planner
from . import report as report_module
from .common import setup_logging
from .export import export_report as _export_report

log = logging.getLogger(__name__)

SERVER_NAME = "ai-data-analysis-workbench"
SERVER_VERSION = "2.3.0"

USAGE_GUIDE = """\
# AI 数据分析工作台 MCP 使用指南

## 推荐流程
1. `list_sheets(file)` 查看工作表。
2. `profile_data(file, sheet, header_row)` 执行全表体检（列类型、偏态、表头行建议与末尾汇总行预警）。
3. `smart_analyze(file, intent=..., ...)` 按变量或自然语言意图一键完成智能规划、多方法执行与自由出图；
   或调用 `list_methods()` + `run_analysis(...)` 执行单一方法（含「多元线性回归」VIF 共线性诊断）。
4. `read_report(run_dir)` 读取中文报告全文；`get_result(run_dir)` 读取结构化 JSON。
5. `export_report(run_dir, formats=["docx","xlsx","pdf"])` 导出 Word/Excel/PDF。

## DOE 流程
1. `generate_doe_design(...)` 生成设计 Excel（含空白「响应」列）。
2. 采集数据后调用 `analyze_doe(file, factors=[...], response="响应")`。
3. 因子列可以是 -1/+1/0 编码值，也可以是两水平原始值（如 20/40）。

## 约定
- 列可以传列名或 1 基序号；多列方法的顺序由方法定义决定
  （例如单因素 ANOVA：响应列在前、分组列在后）。
- 相对路径按项目根目录解析；报告默认写到 `reports/<时间戳>/`。
- 所有工具返回 JSON；成功 `{"ok": true, ...}`，失败 `{"ok": false, "error": ...}`。
- Minitab 引擎的方法会启动本机 Minitab，单次约 5–12 秒；Python 方法通常 1–2 秒。
"""

server = MCPServer(
    name=SERVER_NAME,
    title="AI 数据分析工作台",
    description="本地 Excel + Minitab / Python 统计分析：分析、DOE、图表与中文报告。",
    instructions=USAGE_GUIDE,
    version=SERVER_VERSION,
)


# ---------------------------------------------------------------------------
# 辅助函数
# ---------------------------------------------------------------------------
def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def _ok(**payload: Any) -> str:
    return _json({"ok": True, **payload})


def _error(exc: Exception) -> str:
    message = str(exc) or type(exc).__name__
    log.warning("MCP 工具返回错误：%s", message)
    return _json({"ok": False, "error": message, "error_type": type(exc).__name__})


def _resolve_file(file: str) -> Path:
    """相对路径按项目根目录解析，并确认文件存在。"""
    path = Path(file).expanduser()
    if not path.is_absolute():
        path = BASE_DIR / path
    path = path.resolve()
    if not path.exists():
        raise FileNotFoundError(f"找不到文件：{path}")
    if not path.is_file():
        raise ValueError(f"不是文件：{path}")
    return path


def _resolve_run_dir(run_dir: str) -> Path:
    path = Path(run_dir).expanduser()
    if not path.is_absolute():
        path = BASE_DIR / path
    path = path.resolve()
    if not path.is_dir():
        raise FileNotFoundError(f"找不到报告目录：{path}")
    return path


def _first_sheet(path: Path, sheet: str | None) -> str | None:
    if sheet:
        return sheet
    sheets = core.list_sheets(path)
    return sheets[0] if sheets else None


def _resolve_out_root(out_root: str | None) -> str | None:
    if not out_root:
        return None
    path = Path(out_root).expanduser()
    if not path.is_absolute():
        path = BASE_DIR / path
    return str(path)


# ---------------------------------------------------------------------------
# 查询类工具
# ---------------------------------------------------------------------------
@server.tool(
    description="返回工作台版本、项目路径、报告目录、可用方法数量和运行约定。"
)
def get_workbench_info() -> str:
    """工作台环境信息。"""
    try:
        methods = core.supported_methods()
        return _ok(
            server=SERVER_NAME,
            version=SERVER_VERSION,
            project_dir=str(BASE_DIR),
            reports_dir=str(REPORTS_DIR),
            method_count=len(methods),
            engines=sorted({method["engine"] for method in methods}),
            notes=[
                "Minitab 引擎的方法需要本机安装 Minitab 22 并注册 COM（Mtb.Application）。",
                "每次分析写入 reports/<时间戳>/：result.json、report.md 和 charts/。",
                "相对路径按项目根目录解析。",
            ],
        )
    except Exception as exc:  # noqa: BLE001 - 工具错误以 JSON 返回
        return _error(exc)


@server.tool(
    description="列出所有统计分析方法：名称、引擎、所需列数、参数说明和默认值。"
)
def list_methods() -> str:
    """列出方法注册表。"""
    try:
        return _ok(methods=core.supported_methods())
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@server.tool(description="列出 Excel 文件中的工作表名称。file 可为相对项目根目录的路径。")
def list_sheets(file: str) -> str:
    """列出工作表。"""
    try:
        path = _resolve_file(file)
        return _ok(file=str(path), sheets=core.list_sheets(path))
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@server.tool(
    description="列出工作表各列：序号、名称、有效数值个数、总行数和是否为数值列。"
)
def list_columns(file: str, sheet: str | None = None, header_row: int = 1) -> str:
    """列出列信息。"""
    try:
        path = _resolve_file(file)
        resolved_sheet = _first_sheet(path, sheet)
        columns = core.list_columns(path, resolved_sheet, header_row=int(header_row))
        return _ok(file=str(path), sheet=resolved_sheet or "", header_row=int(header_row), columns=columns)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@server.tool(
    description=(
        "对数据表执行全表体检：识别每列类型（数值/分类/序号/时间）、缺失率、偏度、"
        "离群点个数和快速正态性初筛，辅助决定合适的统计方法与图表。"
    )
)
def profile_data(file: str, sheet: str | None = None, header_row: int = 1) -> str:
    """全表列画像与数据体检。"""
    try:
        path = _resolve_file(file)
        resolved_sheet = _first_sheet(path, sheet)
        df = core.read_sheet(path, resolved_sheet, header_row=int(header_row))
        profiles = planner.profile_dataframe(df)
        return _ok(
            file=str(path),
            sheet=resolved_sheet or "",
            header_row=int(header_row),
            suggested_header_row=core.suggest_header_row(df, current_header_row=int(header_row)),
            summary_row_alert=core.detect_summary_rows(df),
            rows=int(len(df)),
            columns=profiles,
        )
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@server.tool(
    description=(
        "一键执行多因子关键原因筛查（Y-X Screening）：给定目标数值列 target 和多个候选因子列 factors"
        "（可混合数值列和分类列，省略 factors 时自动筛查其余全部非序号列），"
        "按显著性与效应量排序输出排序表、关键因子排序图和报告。"
    )
)
def screen_factors(
    file: str,
    target: str,
    factors: list[str] | None = None,
    sheet: str | None = None,
    alpha: float = 0.05,
    make_charts: bool = True,
    out_root: str | None = None,
    header_row: int = 1,
) -> str:
    """多因子关键原因筛查。"""
    try:
        path = _resolve_file(file)
        resolved_sheet = _first_sheet(path, sheet)
        df = core.read_sheet(path, resolved_sheet, header_row=int(header_row))
        target_idx = core._resolve_column(df, target)
        if factors:
            factor_indices = [core._resolve_column(df, col) for col in factors]
        else:
            profiles = planner.profile_dataframe(df, alpha=float(alpha))
            factor_indices = [
                p["index"]
                for p in profiles
                if p["index"] != target_idx and p["kind"] in ("numeric", "category")
            ]
        if not factor_indices:
            raise ValueError("没有可供筛查的候选因子列")
        result = explorer.execute_plan(
            df,
            selected_analyses=[
                {
                    "id": "screen_factors",
                    "label": "多因子关键原因筛查（Y-X Screening）",
                    "kind": "screening",
                    "engine": "python",
                    "columns": [target_idx] + factor_indices,
                }
            ],
            selected_charts=[],
            target_col=target_idx,
            file=path,
            sheet=resolved_sheet or "",
            alpha=float(alpha),
            out_root=_resolve_out_root(out_root),
            interpret=True,
            header_row=int(header_row),
        )
        if not make_charts:
            result["charts"] = []
        return _ok(result=result)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@server.tool(
    description=(
        "智能综合分析（与桌面工作台「智能探索」同源）：根据自然语言意图 intent 或指定的 target / factors / group / 规格限，"
        "自动检测并可选剔除末尾 Excel 汇总行，推荐并执行统计方法（如多因子筛查 + 多元线性回归 VIF 诊断 + 假设检验）与独立图表。"
    )
)
def smart_analyze(
    file: str,
    intent: str = "",
    target: str | int | None = None,
    factors: list[str | int] | None = None,
    group: str | int | None = None,
    lsl: float | None = None,
    usl: float | None = None,
    target_value: float | None = None,
    subgroup: int | None = None,
    sheet: str | None = None,
    header_row: int = 1,
    alpha: float = 0.05,
    auto_exclude_summary_row: bool = True,
    allow_minitab: bool = False,
    out_root: str | None = None,
) -> str:
    """变量/意图驱动的智能综合分析入口。"""
    try:
        path = _resolve_file(file)
        resolved_sheet = _first_sheet(path, sheet)
        df = core.read_sheet(path, resolved_sheet, header_row=int(header_row))

        row_filters: list[dict] = []
        excluded_summary_alert: dict | None = None
        summary_alert = core.detect_summary_rows(df)
        if auto_exclude_summary_row and summary_alert and summary_alert.get("suggested_filter"):
            row_filters.append(dict(summary_alert["suggested_filter"]))
            excluded_summary_alert = summary_alert
        scoped_df = core.apply_row_filters(df, row_filters)

        target_idx = core._resolve_column(scoped_df, target) if target is not None else None
        factor_indices = [core._resolve_column(scoped_df, c) for c in factors] if factors is not None else None
        group_idx = core._resolve_column(scoped_df, group) if group is not None else None
        specs = {
            k: v
            for k, v in (
                ("lsl", lsl),
                ("usl", usl),
                ("target", target_value),
                ("subgroup", subgroup),
            )
            if v is not None
        }

        plan = planner.recommend_plan(
            scoped_df,
            target_col=target_idx,
            factor_cols=factor_indices,
            group_col=group_idx,
            intent_text=intent,
            specs=specs,
            alpha=float(alpha),
        )
        selected_analyses = [
            item
            for item in (plan.get("analyses") or [])
            if item.get("recommended") and (allow_minitab or item.get("engine") != "minitab")
        ]
        selected_charts = [item for item in (plan.get("charts") or []) if item.get("recommended")]
        if not selected_analyses and not selected_charts:
            raise ValueError("未能从当前参数或意图中匹配到可执行的推荐分析项，请指定 target 或补充 intent 描述")

        result = explorer.execute_plan(
            df,
            selected_analyses=selected_analyses,
            selected_charts=selected_charts,
            target_col=plan.get("target_col"),
            file=path,
            sheet=resolved_sheet or "",
            alpha=float(alpha),
            row_filters=row_filters,
            out_root=_resolve_out_root(out_root),
            interpret=True,
            intent_text=intent,
            header_row=int(header_row),
        )
        return _ok(
            plan_reasons=plan.get("reasons") or [],
            auto_excluded_summary_row=excluded_summary_alert,
            result=result,
        )
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


# ---------------------------------------------------------------------------
# 分析类工具
# ---------------------------------------------------------------------------
@server.tool(
    description=(
        "执行一次统计分析。columns 为列名或 1 基序号列表，顺序按方法要求；"
        "params 为方法参数字典（如 {\"lsl\": 44, \"usl\": 56}）。"
        "row_filters 可传多个行筛选条件（列序号从 0 开始，条件按 AND 合并）。"
        "返回 metrics、conclusion、tables、charts、interpretation 和报告路径。"
        "DOE 分析请优先使用 analyze_doe。"
    )
)
def run_analysis(
    file: str,
    sheet: str | None = None,
    columns: list[str] | None = None,
    method: str = "描述性统计",
    alpha: float = 0.05,
    params: dict[str, float | str] | None = None,
    row_filters: list[dict] | None = None,
    interpret: bool = True,
    make_charts: bool = True,
    visible: bool = False,
    out_root: str | None = None,
    header_row: int = 1,
) -> str:
    """执行分析并返回完整结果。"""
    try:
        if not columns:
            raise ValueError("需要提供 columns（至少一列）")
        path = _resolve_file(file)
        resolved_sheet = _first_sheet(path, sheet)
        result = core.run_analysis(
            file=path,
            sheet=resolved_sheet,
            columns=list(columns),
            method=method,
            alpha=float(alpha),
            out_root=_resolve_out_root(out_root),
            visible=bool(visible),
            make_charts=bool(make_charts),
            params=params or {},
            row_filters=row_filters or [],
            interpret=bool(interpret),
            header_row=int(header_row),
        )
        return _ok(result=result)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@server.tool(
    description=(
        "生成 2 水平全因子/部分因子 DOE 设计，输出可直接填写响应值的 Excel 运行表、"
        "设计说明和原始输出。include_rows=true 时在响应中附带全部运行行。"
    )
)
def generate_doe_design(
    factors: int,
    runs: int | None = None,
    replicates: int = 1,
    center_points: int = 0,
    fraction: int | None = None,
    randomize: bool = True,
    randomize_base: int | None = None,
    include_rows: bool = False,
    out_root: str | None = None,
) -> str:
    """生成 DOE 设计。"""
    try:
        result = doe.create_design(
            factors=int(factors),
            runs=int(runs) if runs is not None else None,
            replicates=int(replicates),
            center_points=int(center_points),
            fraction=int(fraction) if fraction is not None else None,
            randomize=bool(randomize),
            randomize_base=int(randomize_base) if randomize_base is not None else None,
            out_root=_resolve_out_root(out_root),
        )
        payload = {
            key: result.get(key)
            for key in (
                "method",
                "engine",
                "summary",
                "factor_names",
                "columns",
                "xlsx_path",
                "report_md",
                "result_json",
                "raw_log",
                "run_dir",
                "started_at",
                "finished_at",
            )
        }
        if include_rows:
            payload["rows"] = result.get("rows")
        return _ok(**payload)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@server.tool(
    description=(
        "分析 DOE 设计表：factors 为因子列（至少 2 个），response 为响应列。"
        "自动编码 ±1/0 或两水平原始值，返回效应、ANOVA、曲率/失拟检验和图表。"
    )
)
def analyze_doe(
    file: str,
    factors: list[str],
    response: str,
    sheet: str | None = None,
    alpha: float = 0.05,
    make_charts: bool = True,
    out_root: str | None = None,
) -> str:
    """DOE 数据分析便捷入口。"""
    try:
        if not factors or len(factors) < 2:
            raise ValueError("DOE 分析至少需要 2 个因子列")
        if response in factors:
            raise ValueError("响应列不能同时作为因子列")
        path = _resolve_file(file)
        resolved_sheet = _first_sheet(path, sheet)
        result = core.run_analysis(
            file=path,
            sheet=resolved_sheet,
            columns=list(factors) + [response],
            method="DOE 试验分析",
            alpha=float(alpha),
            make_charts=bool(make_charts),
            out_root=_resolve_out_root(out_root),
        )
        return _ok(result=result)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


# ---------------------------------------------------------------------------
# 结果读取工具
# ---------------------------------------------------------------------------
@server.tool(
    description="读取一次分析的 Markdown 报告全文。run_dir 为结果目录（含 report.md）。"
)
def read_report(run_dir: str) -> str:
    """读取 report.md。"""
    try:
        path = _resolve_run_dir(run_dir)
        report_file = path / "report.md"
        if not report_file.exists():
            raise FileNotFoundError(f"目录中没有 report.md：{path}")
        return _ok(
            run_dir=str(path),
            content=report_file.read_text(encoding="utf-8"),
        )
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@server.tool(
    description=(
        "读取一次分析的结构化结果 result.json"
        "（含 metrics、conclusion、tables、charts、interpretation）。"
    )
)
def get_result(run_dir: str) -> str:
    """读取 result.json。"""
    try:
        path = _resolve_run_dir(run_dir)
        result_file = path / "result.json"
        if not result_file.exists():
            raise FileNotFoundError(f"目录中没有 result.json：{path}")
        data = json.loads(result_file.read_text(encoding="utf-8"))
        return _ok(run_dir=str(path), result=data)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@server.tool(
    description=(
        "把一次分析或 DOE 设计的结果导出为 Word（docx）/ Excel（xlsx）/ PDF。"
        "formats 默认全部；run_dir 为包含 result.json 的报告目录。"
        "返回各格式的文件路径，并回写到 result.json 的 exports 字段。"
    )
)
def export_report(run_dir: str, formats: list[str] | None = None) -> str:
    """导出 Word/Excel/PDF 报告。"""
    try:
        path = _resolve_run_dir(run_dir)
        result_file = path / "result.json"
        if not result_file.exists():
            raise FileNotFoundError(f"目录中没有 result.json：{path}")
        data = json.loads(result_file.read_text(encoding="utf-8"))
        data["run_dir"] = str(path)
        exports = _export_report(data, formats=formats, run_dir=path)
        return _ok(run_dir=str(path), exports=exports)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@server.tool(
    description="列出最近的分析/DOE 报告目录（按时间倒序），用于查找之前的结果。"
)
def list_recent_runs(limit: int = 10) -> str:
    """列出最近报告。"""
    try:
        limit = max(1, min(int(limit), 50))
        runs = report_module.list_recent_runs(REPORTS_DIR, limit=limit)
        return _ok(limit=limit, runs=runs)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


# ---------------------------------------------------------------------------
# MCP Prompt / Resource
# ---------------------------------------------------------------------------
@server.prompt(
    title="自然语言数据分析",
    description="根据用户的问题和数据文件，规划并执行一次完整分析。",
)
def analyze_with_natural_language(question: str, file: str, sheet: str = "") -> str:
    """生成给 Agent 的分析规划提示词。"""
    sheet_text = sheet or "（未指定，先调用 list_sheets 查看）"
    return f"""你是 AI 数据分析工作台的助手。用户问题：

「{question}」

数据文件：{file}
工作表：{sheet_text}

请按以下步骤工作：
1. 调用 list_sheets / list_columns 了解数据结构，确认列名和数值列；
2. 调用 list_methods 选择最合适的统计方法，注意方法的列数和参数要求；
3. 调用 run_analysis 执行分析（或 analyze_doe 做 DOE 分析）；
4. 根据返回的 metrics、conclusion 和 interpretation，用中文回答用户问题；
5. 需要完整报告时调用 read_report，需要结构化数据时调用 get_result；
6. 需要 Word/Excel/PDF 文件时调用 export_report(run_dir, formats=[...])。
不要编造结果；如果数据不满足方法要求，先说明原因并建议替代方案。
"""


@server.resource(
    "workbench://guide",
    title="MCP 使用指南",
    description="工具清单、推荐工作流和路径约定。",
    mime_type="text/markdown",
)
def usage_guide() -> str:
    """返回使用指南。"""
    return USAGE_GUIDE


def main() -> None:
    """启动 stdio MCP server。"""
    setup_logging()
    log.info("启动 MCP server（stdio）：%s v%s", SERVER_NAME, SERVER_VERSION)
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
