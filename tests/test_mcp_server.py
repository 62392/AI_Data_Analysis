# -*- coding: utf-8 -*-
"""MCP server 测试：工具函数 + stdio 协议往返。

工具函数测试不需要 MCP 客户端；协议测试会真的拉起 ``mcp_server.py``，
验证 tools/list 与 tools/call 的完整链路。未安装 mcp 时协议测试自动跳过。
"""
from __future__ import annotations

import asyncio
import itertools
import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

try:
    from src import mcp_server
except ImportError:  # pragma: no cover - 未安装 mcp 时只跳过 MCP 测试
    mcp_server = None

try:
    from mcp import ClientSession, StdioServerParameters  # noqa: E402
    from mcp.client.stdio import stdio_client  # noqa: E402

    MCP_AVAILABLE = True
except ImportError:  # pragma: no cover
    ClientSession = None
    StdioServerParameters = None
    stdio_client = None
    MCP_AVAILABLE = False


def _payload(text: str) -> dict:
    return json.loads(text)


def _make_excel(directory) -> Path:
    path = Path(directory) / "data.xlsx"
    pd.DataFrame(
        {
            "X": [1, 2, 3, 4, 5, 6, 7, 8],
            "Y": [2.0, 4.1, 5.9, 8.2, 9.8, 12.1, 13.9, 16.2],
            "分组": ["A", "A", "A", "A", "B", "B", "B", "B"],
            "响应": [10.1, 9.8, 10.3, 9.9, 12.2, 12.5, 11.9, 12.4],
        }
    ).to_excel(path, index=False)
    return path


def _make_doe_excel(directory) -> Path:
    rng = np.random.default_rng(5)
    rows = []
    for a, b in itertools.product([-1.0, 1.0], repeat=2):
        for _ in range(2):
            rows.append(
                (
                    a,
                    b,
                    round(20 + 3 * a - 1.5 * b + 0.8 * a * b + rng.normal(0, 0.2), 4),
                )
            )
    rows.extend([(0.0, 0.0, 20.0), (0.0, 0.0, 20.1)])
    path = Path(directory) / "doe.xlsx"
    pd.DataFrame(rows, columns=["A", "B", "响应"]).to_excel(path, index=False)
    return path


@unittest.skipUnless(mcp_server is not None, "未安装 mcp 包")
class TestQueryTools(unittest.TestCase):
    def test_workbench_info(self):
        data = _payload(mcp_server.get_workbench_info())
        self.assertTrue(data["ok"])
        self.assertEqual(data["server"], "ai-data-analysis-workbench")
        self.assertGreaterEqual(data["method_count"], 13)
        self.assertIn("minitab", data["engines"])
        self.assertIn("python", data["engines"])

    def test_list_methods(self):
        data = _payload(mcp_server.list_methods())
        self.assertTrue(data["ok"])
        labels = [method["label"] for method in data["methods"]]
        self.assertIn("DOE 试验分析", labels)
        doe = next(
            method for method in data["methods"] if method["label"] == "DOE 试验分析"
        )
        self.assertIsNone(doe["n_columns"])
        self.assertEqual(doe["column_requirement"], "3–12 列")

    def test_list_sheets_and_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            excel = _make_excel(tmp)
            sheets = _payload(mcp_server.list_sheets(str(excel)))
            self.assertTrue(sheets["ok"])
            self.assertEqual(sheets["sheets"], ["Sheet1"])

            columns = _payload(mcp_server.list_columns(str(excel), "Sheet1"))
            self.assertTrue(columns["ok"])
            names = [column["name"] for column in columns["columns"]]
            self.assertEqual(names, ["X", "Y", "分组", "响应"])
            self.assertEqual(columns["columns"][0]["valid_numeric"], 8)
            self.assertFalse(columns["columns"][2]["is_numeric"])

    def test_relative_path_uses_project_root(self):
        data = _payload(mcp_server.list_sheets("分析报告.xlsx"))
        self.assertTrue(data["ok"])
        self.assertIn("原始数据", data["sheets"])

    def test_missing_file_returns_error(self):
        data = _payload(mcp_server.list_sheets("不存在.xlsx"))
        self.assertFalse(data["ok"])
        self.assertEqual(data["error_type"], "FileNotFoundError")


@unittest.skipUnless(mcp_server is not None, "未安装 mcp 包")
class TestAnalysisTools(unittest.TestCase):
    def test_run_analysis_and_read_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            excel = _make_excel(tmp)
            out_root = Path(tmp) / "reports"
            data = _payload(
                mcp_server.run_analysis(
                    file=str(excel),
                    sheet="Sheet1",
                    columns=["X", "Y"],
                    method="相关性分析",
                    make_charts=False,
                    out_root=str(out_root),
                )
            )
            self.assertTrue(data["ok"], data)
            result = data["result"]
            self.assertEqual(result["method"], "相关性分析")
            self.assertGreater(result["metrics"]["Pearson 相关系数 r"], 0.99)
            run_dir = result["run_dir"]
            self.assertTrue((Path(run_dir) / "report.md").exists())

            report = _payload(mcp_server.read_report(run_dir))
            self.assertTrue(report["ok"])
            self.assertIn("相关性分析", report["content"])

            payload = _payload(mcp_server.get_result(run_dir))
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["result"]["method"], "相关性分析")

    def test_run_analysis_requires_columns(self):
        data = _payload(mcp_server.run_analysis(file="分析报告.xlsx", columns=[]))
        self.assertFalse(data["ok"])
        self.assertIn("columns", data["error"])

    def test_unknown_method_returns_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            excel = _make_excel(tmp)
            data = _payload(
                mcp_server.run_analysis(
                    file=str(excel),
                    sheet="Sheet1",
                    columns=["X"],
                    method="不存在的方法",
                )
            )
            self.assertFalse(data["ok"])
            self.assertIn("未知的分析方法", data["error"])

    def test_analyze_doe(self):
        with tempfile.TemporaryDirectory() as tmp:
            excel = _make_doe_excel(tmp)
            data = _payload(
                mcp_server.analyze_doe(
                    file=str(excel),
                    factors=["A", "B"],
                    response="响应",
                    make_charts=False,
                    out_root=str(Path(tmp) / "reports"),
                )
            )
            self.assertTrue(data["ok"], data)
            metrics = data["result"]["metrics"]
            self.assertIn("A", metrics["显著项"])
            self.assertIn("B", metrics["显著项"])
            self.assertGreater(metrics["R²"], 0.9)
            self.assertEqual(metrics["因子数"], 2)

    def test_analyze_doe_rejects_response_as_factor(self):
        data = _payload(
            mcp_server.analyze_doe(
                file="分析报告.xlsx",
                factors=["A", "响应"],
                response="响应",
            )
        )
        self.assertFalse(data["ok"])
        self.assertIn("响应列不能", data["error"])

    def test_generate_doe_design_validation(self):
        data = _payload(mcp_server.generate_doe_design(factors=1))
        self.assertFalse(data["ok"])
        self.assertIn("2–15", data["error"])

    def test_export_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            excel = _make_excel(tmp)
            data = _payload(
                mcp_server.run_analysis(
                    file=str(excel),
                    sheet="Sheet1",
                    columns=["X", "Y"],
                    method="相关性分析",
                    make_charts=False,
                    out_root=str(Path(tmp) / "reports"),
                )
            )
            self.assertTrue(data["ok"], data)
            run_dir = data["result"]["run_dir"]

            exported = _payload(
                mcp_server.export_report(run_dir, ["docx", "pdf"])
            )
            self.assertTrue(exported["ok"], exported)
            self.assertEqual(set(exported["exports"]), {"docx", "pdf"})
            for path in exported["exports"].values():
                self.assertTrue(Path(path).is_file())
                self.assertGreater(Path(path).stat().st_size, 1000)

            saved = json.loads(
                (Path(run_dir) / "result.json").read_text(encoding="utf-8")
            )
            self.assertEqual(set(saved["exports"]), {"docx", "pdf"})

    def test_list_recent_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, method in (
                ("20260101_000000", "方法甲"),
                ("20260102_000000", "方法乙"),
            ):
                run = root / name
                run.mkdir()
                (run / "result.json").write_text(
                    json.dumps({"method": method, "finished_at": name}),
                    encoding="utf-8",
                )
            with unittest.mock.patch.object(mcp_server, "REPORTS_DIR", root):
                data = _payload(mcp_server.list_recent_runs(limit=5))
            self.assertTrue(data["ok"])
            methods = [item["method"] for item in data["runs"]]
            self.assertIn("方法甲", methods)
            self.assertIn("方法乙", methods)

    def test_profile_data_and_smart_analyze_auto_excludes_summary_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "dirty_process.csv"
            rows = [
                {"周": f"W{i}", "氨气流量": 7.0 + 0.1 * i, "混合器速度": 60.0 - 0.8 * i, "CT": 5.5 + 0.09 * i}
                for i in range(1, 21)
            ]
            rows.append(
                {
                    "周": None,
                    "氨气流量": sum(r["氨气流量"] for r in rows),
                    "混合器速度": sum(r["混合器速度"] for r in rows),
                    "CT": sum(r["CT"] for r in rows),
                }
            )
            pd.DataFrame(rows).to_csv(csv_path, index=False, encoding="utf-8-sig")

            prof = _payload(mcp_server.profile_data(str(csv_path)))
            self.assertTrue(prof["ok"], prof)
            self.assertIsNotNone(prof["summary_row_alert"])

            smart = _payload(
                mcp_server.smart_analyze(
                    file=str(csv_path),
                    target="CT",
                    factors=["氨气流量", "混合器速度"],
                    out_root=str(Path(tmp) / "reports"),
                )
            )
            self.assertTrue(smart["ok"], smart)
            self.assertIsNotNone(smart["auto_excluded_summary_row"])
            self.assertEqual(smart["result"]["input"]["n"], 20)
            self.assertGreaterEqual(len(smart["result"]["charts"]), 2)


@unittest.skipUnless(MCP_AVAILABLE, "未安装 mcp 客户端")
class TestMCPProtocol(unittest.IsolatedAsyncioTestCase):
    async def test_tool_list_and_analysis(self):
        with tempfile.TemporaryDirectory() as tmp:
            excel = _make_excel(tmp)
            params = StdioServerParameters(
                command=sys.executable,
                args=[str(ROOT / "mcp_server.py")],
                cwd=str(ROOT),
            )
            async with asyncio.timeout(90):
                with open(os.devnull, "w", encoding="utf-8") as errlog:
                    async with stdio_client(params, errlog=errlog) as (read, write):
                        async with ClientSession(read, write) as session:
                            await session.initialize()
                            tools = await session.list_tools()
                            names = {tool.name for tool in tools.tools}
                            self.assertTrue(
                                {
                                    "list_methods",
                                    "run_analysis",
                                    "analyze_doe",
                                    "read_report",
                                    "get_result",
                                    "export_report",
                                }.issubset(names)
                            )
                            run_schema = next(
                                tool.input_schema
                                for tool in tools.tools
                                if tool.name == "run_analysis"
                            )
                            self.assertEqual(
                                run_schema["properties"]["columns"]["anyOf"][0]["type"],
                                "array",
                            )
                            self.assertEqual(
                                run_schema["properties"]["params"]["anyOf"][0]["type"],
                                "object",
                            )

                            response = await session.call_tool(
                                "run_analysis",
                                {
                                    "file": str(excel),
                                    "sheet": "Sheet1",
                                    "columns": ["X", "Y"],
                                    "method": "相关性分析",
                                    "make_charts": False,
                                    "out_root": str(Path(tmp) / "reports"),
                                },
                            )
                            data = json.loads(response.content[0].text)
                            self.assertTrue(data["ok"], data)
                            self.assertEqual(data["result"]["method"], "相关性分析")
                            self.assertFalse(response.is_error)

                            export_response = await session.call_tool(
                                "export_report",
                                {
                                    "run_dir": data["result"]["run_dir"],
                                    "formats": ["docx"],
                                },
                            )
                            exported = json.loads(export_response.content[0].text)
                            self.assertTrue(exported["ok"], exported)
                            self.assertTrue(
                                Path(exported["exports"]["docx"]).is_file()
                            )
                            self.assertFalse(export_response.is_error)


if __name__ == "__main__":
    unittest.main()
