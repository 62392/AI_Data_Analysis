# -*- coding: utf-8 -*-
"""DOE 试验设计生成（Minitab FFDESIGN）。

生成 2 水平全因子 / 部分因子设计，随机化运行顺序，输出可直接用于数据采集的
Excel 设计表（含标准序、运行序、中心点、区组、因子列 + 空白响应列）和
Markdown 设计说明。分析功能（FFACTORIAL / Python OLS）后续接入。
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

import pandas as pd

from config.settings import REPORTS_DIR
from . import report
from .common import now_iso
from .mtb_bridge import MinitabBridge

log = logging.getLogger(__name__)

# 设计摘要里的关键信息（Minitab 中文输出）
_SUMMARY_PATTERNS = {
    "因子数": r"因子[::]\s*(\d+)",
    "试验次数": r"试验次数[::]\s*(\d+)",
    "仿行": r"仿行[::]\s*(\d+)",
    "区组": r"区组[::]\s*(\d+)",
    "中心点": r"中心点（合计）[::]\s*(\d+)",
    "分辨度": r"分辨度[::]\s*([IVX]+)",
    "实施部分": r"实施部分[::]\s*([\d/]+)",
    "设计生成元": r"设计生成元[::]\s*(.+)",
}


def parse_design_summary(text: str) -> dict:
    """从 FFDESIGN 的会话输出中解析设计摘要。"""
    summary: dict = {}
    for key, pattern in _SUMMARY_PATTERNS.items():
        match = re.search(pattern, text or "")
        if not match:
            continue
        value = match.group(1).strip()
        if key in ("因子数", "试验次数", "仿行", "区组", "中心点"):
            try:
                summary[key] = int(value)
            except ValueError:
                summary[key] = value
        else:
            summary[key] = value
    return summary


def create_design(
    *,
    factors: int,
    runs: int | None = None,
    replicates: int = 1,
    center_points: int = 0,
    fraction: int | None = None,
    randomize: bool = True,
    randomize_base: int | None = None,
    out_root=None,
    bridge: MinitabBridge | None = None,
    visible: bool = False,
) -> dict:
    """生成 DOE 设计并落盘（Excel + 设计说明 + 原始输出）。"""
    factors = int(factors)
    if not 2 <= factors <= 15:
        raise ValueError(f"因子数必须在 2–15 之间（当前 {factors}）")
    if runs is not None and int(runs) < 2:
        raise ValueError("运行次数必须 ≥ 2")
    if not 1 <= int(replicates) <= 50:
        raise ValueError("仿行数必须在 1–50 之间")
    if not 0 <= int(center_points) <= 50:
        raise ValueError("中心点数必须在 0–50 之间")

    own_bridge = bridge is None
    if own_bridge:
        bridge = MinitabBridge(visible=visible)
    try:
        design = bridge.create_factorial_design(
            factors=factors,
            runs=int(runs) if runs is not None else None,
            replicates=int(replicates),
            center_points=int(center_points),
            fraction=int(fraction) if fraction is not None else None,
            randomize=bool(randomize),
            randomize_base=randomize_base,
        )
    finally:
        if own_bridge:
            try:
                bridge.shutdown()
            except Exception as exc:  # noqa: BLE001
                log.warning("关闭 Minitab 失败：%s", exc)

    names = list(design["names"])
    rows = [list(row) for row in design["rows"]]
    summary = parse_design_summary(design.get("summary_text", ""))
    summary.setdefault("因子数", factors)
    summary.setdefault("试验次数", len(rows))
    summary.setdefault("仿行", int(replicates))
    summary.setdefault("区组", 1)
    summary.setdefault("中心点", int(center_points))
    summary["随机化"] = "是" if randomize else "否"

    # 前 4 列固定为：标准序、运行序、中心点、区组，其后是各因子
    if len(names) > 4:
        factor_names = names[4:]
    else:
        factor_names = [f"因子{i + 1}" for i in range(max(0, len(rows[0]) - 4))]

    run_dir = report.new_run_dir(out_root or REPORTS_DIR)
    xlsx_path = run_dir / "doe_design.xlsx"
    frame = pd.DataFrame(rows, columns=names)
    frame["响应"] = None
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        frame.to_excel(writer, sheet_name="DOE设计", index=False)
        info = pd.DataFrame(
            {
                "项目": list(summary.keys()),
                "值": [str(value) for value in summary.values()],
            }
        )
        info.to_excel(writer, sheet_name="设计摘要", index=False)

    raw_path = report.save_raw(
        run_dir, str(design.get("summary_text", "")) + "\n\n" + str(design.get("raw", ""))
    )

    result = {
        "method": "DOE 试验设计生成",
        "engine": "Minitab COM（FFDESIGN）",
        "requested": {
            "factors": factors,
            "runs": runs,
            "replicates": int(replicates),
            "center_points": int(center_points),
            "fraction": fraction,
            "randomize": bool(randomize),
            "randomize_base": randomize_base,
        },
        "summary": summary,
        "factor_names": factor_names,
        "columns": names + ["响应"],
        "rows": rows,
        "xlsx_path": str(xlsx_path),
        "report_md": str(run_dir / "report.md"),
        "result_json": str(run_dir / "result.json"),
        "raw_log": str(raw_path),
        "run_dir": str(run_dir),
        "started_at": now_iso(),
    }
    report.save_json(result, run_dir)
    report.write_text(run_dir / "report.md", render_markdown(result, run_dir))
    result["finished_at"] = now_iso()
    report.save_json(result, run_dir)
    result["report_md"] = str(run_dir / "report.md")
    return result


def render_markdown(result: dict, run_dir: Path) -> str:
    """渲染 DOE 设计说明（Markdown）。"""
    summary = result.get("summary") or {}
    lines = ["# DOE 试验设计", ""]
    lines.append("## 设计摘要")
    lines.append("")
    lines.append("| 项目 | 值 |")
    lines.append("| --- | --- |")
    for key, value in summary.items():
        lines.append(f"| {key} | {value} |")
    lines.append("")
    lines.append("## 因子与水平")
    lines.append("")
    lines.append("| 因子 | 低水平（编码） | 高水平（编码） |")
    lines.append("| --- | --- | --- |")
    for name in result.get("factor_names") or []:
        lines.append(f"| {name} | -1 | +1 |")
    lines.append("")
    lines.append("## 运行表")
    lines.append("")
    columns = result.get("columns") or []
    rows = result.get("rows") or []
    if columns:
        lines.append("| " + " | ".join(str(column) for column in columns) + " |")
        lines.append("| " + " | ".join("---" for _ in columns) + " |")
        for row in rows[:40]:
            values = [str(int(value)) if float(value).is_integer() else f"{value:g}" for value in row]
            lines.append("| " + " | ".join(values + [""]) + " |")
        if len(rows) > 40:
            lines.append(f"| ... | 其余 {len(rows) - 40} 行见 Excel | | |")
    lines.append("")
    lines.append("## 使用说明")
    lines.append("")
    lines.append(
        "1. 打开 Excel 设计表，按「运行序」执行试验，把每次测量结果填入「响应」列。"
    )
    lines.append("2. 因子列的 -1 / +1 是编码水平；请按实际工艺参数对应低/高水平执行。")
    lines.append("3. 中心点行（中心点标记为 0）用于检验曲率，请不要跳过。")
    lines.append("4. 数据采集完成后，可把该 Excel 作为分析输入（DOE 分析功能后续接入）。")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("*由 AI 数据分析工作台自动生成。*")
    return "\n".join(lines)
