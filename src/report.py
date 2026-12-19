# -*- coding: utf-8 -*-
"""报告模块：把一次分析的结果落盘为 JSON + Markdown（可扩展 docx/xlsx）。

每次分析生成独立目录：
    reports/20261212_230500/
        result.json
        report.md
        minitab_output.txt     # 原始输出，便于追溯
        charts/*.png
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from config.settings import REPORTS_DIR
from .common import format_metric_value, now_iso, now_stamp

log = logging.getLogger(__name__)


def new_run_dir(root=None) -> Path:
    """创建本次分析的时间戳目录（重名时自动加后缀）。"""
    base = Path(root) if root else REPORTS_DIR
    base.mkdir(parents=True, exist_ok=True)
    stamp = now_stamp()
    run_dir = base / stamp
    index = 1
    while run_dir.exists():
        run_dir = base / f"{stamp}_{index}"
        index += 1
    (run_dir / "charts").mkdir(parents=True, exist_ok=True)
    return run_dir


def save_raw(run_dir: Path, text: str, filename: str = "minitab_output.txt") -> Path:
    path = Path(run_dir) / filename
    path.write_text(text or "", encoding="utf-8")
    return path


def save_json(result: dict, run_dir: Path) -> Path:
    path = Path(run_dir) / "result.json"
    payload = dict(result)
    payload.pop("run_dir", None)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    return path


def _chart_relative_path(chart_path: str, run_dir: Path) -> str:
    try:
        rel = os.path.relpath(str(chart_path), str(run_dir))
    except ValueError:
        rel = str(chart_path)
    return rel.replace("\\", "/")


def render_markdown(result: dict, run_dir: Path) -> str:
    input_info = result.get("input", {})
    lines = [f"# {result.get('method', '数据分析')}报告", ""]

    lines.append("## 分析对象")
    lines.append("")
    lines.append(f"- 文件：`{input_info.get('file', '')}`")
    lines.append(f"- 工作表：`{input_info.get('sheet', '')}`")
    columns = input_info.get("columns") or []
    if columns:
        lines.append(f"- 分析列：{'、'.join(str(c) for c in columns)}")
    if input_info.get("n") is not None:
        lines.append(f"- 有效样本量：{input_info['n']}")
    row_filters = input_info.get("row_filters") or []
    if row_filters:
        rendered_filters = []
        for rule in row_filters:
            column = rule.get("column_name") or f"第{int(rule.get('column', 0)) + 1}列"
            value = rule.get("value")
            rendered_filters.append(
                f"{column} {rule.get('operator', '')}"
                + (f" {value}" if value not in (None, "") else "")
            )
        lines.append(f"- 数据筛选（AND）：{'；'.join(rendered_filters)}")
    lines.append(f"- 分析引擎：{result.get('engine', '')}")
    lines.append(f"- 显著性水平 α：{result.get('alpha', '')}")
    method_params = result.get("params") or {}
    rendered_params = [
        f"{key} = {value}" for key, value in method_params.items() if value is not None
    ]
    if rendered_params:
        lines.append(f"- 方法参数：{'、'.join(rendered_params)}")
    lines.append(f"- 生成时间：{result.get('finished_at') or now_iso()}")
    lines.append("")

    metrics = result.get("metrics") or {}
    if metrics:
        lines.append("## 统计结果")
        lines.append("")
        lines.append("| 指标 | 数值 |")
        lines.append("| --- | --- |")
        for name, value in metrics.items():
            lines.append(f"| {name} | {format_metric_value(value)} |")
        lines.append("")

    if result.get("conclusion"):
        lines.append("## 结论")
        lines.append("")
        lines.append(result["conclusion"])
        lines.append("")

    tables = result.get("tables") or []
    if tables:
        lines.append("## 详细结果")
        lines.append("")
        for table in tables:
            title = table.get("title") or ""
            columns = table.get("columns") or []
            rows = table.get("rows") or []
            if title:
                lines.append(f"### {title}")
                lines.append("")
            if columns:
                lines.append("| " + " | ".join(str(column) for column in columns) + " |")
                lines.append("| " + " | ".join("---" for _ in columns) + " |")
                for row in rows:
                    cells = [
                        "—" if value is None or value == "" else format_metric_value(value)
                        for value in row
                    ]
                    lines.append("| " + " | ".join(cells) + " |")
                lines.append("")

    interpretation = result.get("interpretation") or {}
    if interpretation:
        lines.append("## AI 解读与建议")
        lines.append("")
        if interpretation.get("llm_text"):
            lines.append(str(interpretation["llm_text"]))
            source = "LLM 增强"
        else:
            lines.append(str(interpretation.get("summary") or ""))
            highlights = interpretation.get("highlights") or []
            if highlights:
                lines.append("")
                lines.append("**关键要点**")
                lines.append("")
                lines.extend(f"- {item}" for item in highlights)
            advice = interpretation.get("advice") or []
            if advice:
                lines.append("")
                lines.append("**建议**")
                lines.append("")
                lines.extend(f"- {item}" for item in advice)
            source = "本地规则引擎（离线）"
        lines.append("")
        lines.append(f"*解读来源：{source}。*")
        lines.append("")

    charts = result.get("charts") or []
    if charts:
        lines.append("## 图表")
        lines.append("")
        for chart in charts:
            rel = _chart_relative_path(chart, run_dir)
            title = Path(chart).stem
            lines.append(f"![{title}]({rel})")
            lines.append("")

    raw_log = result.get("raw_log")
    if raw_log:
        rel = _chart_relative_path(raw_log, run_dir)
        lines.append("## 原始输出")
        lines.append("")
        lines.append(f"见 [{rel}]({rel})（Minitab 会话命令的完整文本输出，用于追溯）。")
        lines.append("")

    lines.append("---")
    lines.append("")
    lines.append("*由 AI 数据分析工作台 v2 自动生成。*")
    lines.append("")
    return "\n".join(lines)


def save_markdown(result: dict, run_dir: Path) -> Path:
    path = Path(run_dir) / "report.md"
    path.write_text(render_markdown(result, run_dir), encoding="utf-8")
    return path


def write_text(path, text: str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def load_run_result(run_dir: str | Path) -> dict:
    """读取报告目录中的 result.json，并补齐 run_dir 字段。"""
    path = Path(run_dir).expanduser().resolve()
    result_file = path / "result.json"
    if not result_file.is_file():
        raise FileNotFoundError(f"目录中没有 result.json：{path}")
    data = json.loads(result_file.read_text(encoding="utf-8"))
    data["run_dir"] = str(path)
    return data


def list_recent_runs(root=None, limit: int = 20) -> list[dict]:
    """按修改时间倒序列出最近的分析 / DOE 报告目录摘要。"""
    base = Path(root) if root else REPORTS_DIR
    limit = max(1, min(int(limit), 100))
    runs: list[dict] = []
    if not base.exists():
        return runs
    candidates = sorted(
        (path for path in base.iterdir() if path.is_dir()),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in candidates[:limit]:
        info: dict = {"run_dir": str(path), "name": path.name}
        result_file = path / "result.json"
        if result_file.is_file():
            try:
                data = json.loads(result_file.read_text(encoding="utf-8"))
                info.update(
                    {
                        "method": data.get("method"),
                        "finished_at": data.get("finished_at") or data.get("started_at"),
                        "conclusion": data.get("conclusion"),
                        "file": (data.get("input") or {}).get("file"),
                        "n": (data.get("input") or {}).get("n"),
                    }
                )
            except Exception:  # noqa: BLE001 - 损坏的结果文件跳过即可
                pass
        runs.append(info)
    return runs
