# -*- coding: utf-8 -*-
"""命令行入口：给 Agent / 自动化脚本调用，输出 JSON 便于程序消费。

示例
----
    python run.py --list-methods
    python run.py --file 分析报告.xlsx --list-sheets
    python run.py --file 分析报告.xlsx --sheet 原始数据 --list-columns
    python run.py --file 分析报告.xlsx --sheet 原始数据 --column "C1 数据" --method 正态性检验
    python run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method 相关性分析
    python run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method 回归分析 --json
    python run.py --file 分析报告.xlsx --sheet 原始数据 --column "C1 数据" --method 描述性统计 --export docx --export pdf
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import analysis_core as core  # noqa: E402
from src import doe  # noqa: E402
from src.common import format_metric_value, setup_logging  # noqa: E402
from src.export import export_report  # noqa: E402
from src.interpret import format_interpretation_text  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="AI 数据分析工作台命令行工具（Minitab + Python）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--file", help="数据文件路径（.xlsx/.xlsm/.csv）")
    parser.add_argument("--sheet", help="工作表名称（默认第一个）")
    parser.add_argument("--header-row", type=int, default=1, help="表头所在行号（从 1 开始，默认 1）")
    parser.add_argument(
        "--column",
        action="append",
        default=None,
        help="分析列：列名或 1 基序号；需要多列的方法可重复传入"
        "（DOE 分析：因子列在前，响应列放最后）",
    )
    parser.add_argument("--method", default="描述性统计", help="分析方法名称（见 --list-methods）")
    parser.add_argument("--alpha", type=float, default=0.05, help="显著性水平，默认 0.05")
    parser.add_argument(
        "--param",
        action="append",
        default=None,
        metavar="KEY=VALUE",
        help="方法参数，例如 --param popmean=12.5（可用参数见 --list-methods 输出）",
    )
    parser.add_argument(
        "--row-filter",
        action="append",
        default=[],
        help='行筛选 JSON，可重复，例如 --row-filter \'{"column":0,"operator":">=","value":"10"}\'（列序号从 0 开始）',
    )
    parser.add_argument("--list-methods", action="store_true", help="列出所有分析方法")
    parser.add_argument("--list-sheets", action="store_true", help="列出工作表")
    parser.add_argument("--list-columns", action="store_true", help="列出列及其有效数值个数")
    parser.add_argument("--json", action="store_true", help="只输出 JSON（Agent 模式）")
    parser.add_argument("--no-charts", action="store_true", help="不生成图表")
    parser.add_argument(
        "--no-interpret", action="store_true", help="不生成 AI 解读与建议"
    )
    parser.add_argument("--visible", action="store_true", help="显示 Minitab 窗口（默认隐藏）")
    parser.add_argument("--out-root", default=None, help="报告根目录（默认 reports/）")
    parser.add_argument(
        "--export",
        action="append",
        default=None,
        metavar="FORMAT",
        help="导出格式：docx / xlsx / pdf，可重复传入（例如 --export docx --export pdf）",
    )
    parser.add_argument(
        "--doe-design",
        action="store_true",
        help="生成 DOE 试验设计（2 水平全因子/部分因子），不读取 Excel 数据",
    )
    parser.add_argument("--factors", type=int, help="DOE 因子数（2–15）")
    parser.add_argument("--runs", type=int, help="DOE 运行次数（可选，默认全因子）")
    parser.add_argument("--reps", type=int, default=1, help="DOE 仿行数（默认 1）")
    parser.add_argument(
        "--center-points", type=int, default=0, help="DOE 中心点数（默认 0）"
    )
    parser.add_argument("--fraction", type=int, help="DOE 部分因子分数编号（可选）")
    parser.add_argument(
        "--no-randomize", action="store_true", help="DOE 设计不随机化运行顺序"
    )
    parser.add_argument("--randomize-base", type=int, help="DOE 随机化种子（可复现）")
    return parser


def _print_methods() -> None:
    print("可用分析方法：")
    for info in core.supported_methods():
        print(
            f"  - {info['label']}（{info['engine']}，"
            f"需要 {info['column_requirement']}）"
        )
        print(f"      {info['description']}")
        if info.get("params"):
            parts = []
            for item in info["params"]:
                if item.get("required"):
                    parts.append(f"{item['key']}（必填）")
                elif item.get("optional"):
                    parts.append(f"{item['key']}（可选）")
                else:
                    parts.append(f"{item['key']}={item['default']:g}")
            print(f"      参数：{'、'.join(parts)}（用 --param 传入）")


def _parse_params(items) -> dict:
    params = {}
    for item in items or []:
        if "=" not in item:
            raise ValueError(f"参数格式应为 KEY=VALUE，收到：{item!r}")
        key, value = item.split("=", 1)
        params[key.strip()] = value.strip()
    return params


def _print_human(result: dict) -> None:
    input_info = result.get("input", {})
    print("=" * 56)
    print("分析完成")
    print("=" * 56)
    print(f"方法：{result.get('method')}（{result.get('engine')}）")
    print(f"文件：{input_info.get('file')}")
    print(f"工作表：{input_info.get('sheet')}")
    print(f"分析列：{'、'.join(map(str, input_info.get('columns', [])))}")
    print(f"有效样本量：{input_info.get('n')}")
    print(f"耗时：{result.get('duration_sec')} 秒")
    method_params = result.get("params") or {}
    shown_params = {key: value for key, value in method_params.items() if value is not None}
    if shown_params:
        print("方法参数：" + "、".join(f"{key}={value:g}" for key, value in shown_params.items()))
    print("-" * 56)
    for name, value in (result.get("metrics") or {}).items():
        print(f"{name}：{format_metric_value(value)}")
    print("-" * 56)
    print("结论：" + (result.get("conclusion") or ""))
    for table in result.get("tables") or []:
        print("-" * 56)
        print(table.get("title") or "详细结果")
        columns = table.get("columns") or []
        if columns:
            print("  " + " | ".join(str(column) for column in columns))
            for row in table.get("rows") or []:
                cells = [
                    "—" if value is None or value == "" else format_metric_value(value)
                    for value in row
                ]
                print("  " + " | ".join(cells))
    interpretation_text = format_interpretation_text(result.get("interpretation") or {})
    if interpretation_text:
        print("-" * 56)
        print("AI 解读与建议：")
        print(interpretation_text)
    for chart in result.get("charts") or []:
        print("图表：" + chart)
    for fmt, path in (result.get("exports") or {}).items():
        print(f"导出（{fmt}）：{path}")
    print("报告：" + (result.get("report_md") or ""))
    print("结果 JSON：" + (result.get("result_json") or ""))


def _print_doe(result: dict) -> None:
    print("=" * 56)
    print("DOE 试验设计已生成")
    print("=" * 56)
    for key, value in (result.get("summary") or {}).items():
        print(f"{key}：{value}")
    print("因子：" + "、".join(result.get("factor_names") or []))
    print("运行表 Excel：" + str(result.get("xlsx_path")))
    for fmt, path in (result.get("exports") or {}).items():
        print(f"导出（{fmt}）：{path}")
    print("设计说明：" + str(result.get("report_md")))


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    setup_logging(console_level=logging.WARNING if args.json else logging.INFO)

    try:
        if args.list_methods:
            _print_methods()
            return 0

        if args.doe_design:
            if not args.factors:
                parser.error("--doe-design 需要 --factors 指定因子数（2–15）")
            result = doe.create_design(
                factors=args.factors,
                runs=args.runs,
                replicates=args.reps,
                center_points=args.center_points,
                fraction=args.fraction,
                randomize=not args.no_randomize,
                randomize_base=args.randomize_base,
                out_root=args.out_root,
                visible=args.visible,
            )
            if args.export:
                result["exports"] = export_report(result, formats=args.export)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
            else:
                _print_doe(result)
            return 0

        if not args.file:
            parser.error("需要 --file（或使用 --list-methods）")

        if args.list_sheets:
            sheets = core.list_sheets(args.file)
            if args.json:
                print(json.dumps(sheets, ensure_ascii=False, indent=2))
            else:
                print("工作表：")
                for name in sheets:
                    print("  - " + str(name))
            return 0

        sheet = args.sheet
        if args.list_columns:
            columns = core.list_columns(args.file, sheet, header_row=args.header_row)
            if args.json:
                print(json.dumps(columns, ensure_ascii=False, indent=2))
            else:
                print("列（序号 - 名称，有效数值/总行数）：")
                for column in columns:
                    print(
                        f"  {column['index'] + 1} - {column['name']}"
                        f"（{column['valid_numeric']}/{column['total']}）"
                    )
            return 0

        if not args.column:
            parser.error("需要 --column 指定分析列（可先用 --list-columns 查看）")

        if sheet is None:
            sheet = core.list_sheets(args.file)[0]

        result = core.run_analysis(
            file=args.file,
            sheet=sheet,
            columns=args.column,
            method=args.method,
            alpha=args.alpha,
            out_root=args.out_root,
            visible=args.visible,
            make_charts=not args.no_charts,
            params=_parse_params(args.param),
            row_filters=[json.loads(item) for item in args.row_filter],
            interpret=not args.no_interpret,
            header_row=args.header_row,
        )
        if args.export:
            result["exports"] = export_report(result, formats=args.export)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        else:
            _print_human(result)
        return 0
    except (core.AnalysisError, KeyError, ValueError, OSError, ImportError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("已取消", file=sys.stderr)
        return 130


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")

    try:
        _exit_code = main()
    except SystemExit as _exc:  # argparse 的 parser.error 会抛 SystemExit
        _exit_code = _exc.code if isinstance(_exc.code, int) else 1

    # Minitab 的"是否保存项目"弹窗可能阻塞解释器退出（隐藏窗口时不可见）。
    # shutdown() 已经通过自动另存消除了弹窗；这里再用 os._exit 兜底，
    # 确保 CLI 不会在退出阶段挂起。分析、报告、清理此时都已完成。
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os._exit(_exit_code)

