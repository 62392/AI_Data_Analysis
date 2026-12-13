# -*- coding: utf-8 -*-
"""报告导出测试：Word / Excel / PDF 三种格式与两种结果类型。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import pandas as pd
from docx import Document
from openpyxl import load_workbook

from src import analysis_core as core
from src.export import export_report, normalize_formats


def _doe_frame() -> pd.DataFrame:
    rows = []
    for a in (-1, 1):
        for b in (-1, 1):
            for c in (-1, 1):
                for replicate in range(2):
                    noise = 0.1 * (replicate + 1) * (1 if a > 0 else -1)
                    rows.append(
                        {
                            "A": a,
                            "B": b,
                            "C": c,
                            "响应": 20 + 4 * a + 2 * b - 1.5 * c + 1.2 * a * b + noise,
                        }
                    )
    rows.extend(
        [
            {"A": 0, "B": 0, "C": 0, "响应": 20.1},
            {"A": 0, "B": 0, "C": 0, "响应": 19.9},
        ]
    )
    return pd.DataFrame(rows)


def _docx_text(path: str | Path) -> str:
    document = Document(str(path))
    return "\n".join(paragraph.text for paragraph in document.paragraphs)


class TestExport(unittest.TestCase):
    def _doe_result(self, directory: str) -> dict:
        data_file = Path(directory) / "doe.xlsx"
        _doe_frame().to_excel(data_file, index=False)
        result = core.run_analysis(
            file=data_file,
            sheet="Sheet1",
            columns=["A", "B", "C", "响应"],
            method="DOE 试验分析",
            out_root=Path(directory) / "reports",
            make_charts=True,
        )
        self.assertTrue(result["tables"], "DOE 分析应产生详细表格")
        self.assertTrue(result["charts"], "DOE 分析应产生图表")
        return result

    def test_export_analysis_all_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._doe_result(tmp)
            exports = export_report(result, formats=["docx", "xlsx", "pdf"])
            self.assertEqual(set(exports), {"docx", "xlsx", "pdf"})
            for path in exports.values():
                self.assertTrue(Path(path).is_file())
                self.assertGreater(Path(path).stat().st_size, 5000)

            document = Document(exports["docx"])
            text = _docx_text(exports["docx"])
            self.assertIn("DOE 试验分析报告", text)
            self.assertIn("效应与系数", text)
            self.assertIn("结论", text)
            self.assertGreaterEqual(len(document.inline_shapes), 3)
            self.assertGreaterEqual(len(document.tables), 4)

            workbook = load_workbook(exports["xlsx"])
            self.assertTrue({"概览", "指标", "图表"} <= set(workbook.sheetnames))
            self.assertTrue(
                any("效应与系数" in name for name in workbook.sheetnames)
            )
            self.assertGreaterEqual(len(workbook["图表"]._images), 3)

            content = Path(exports["pdf"]).read_bytes()
            self.assertTrue(content.startswith(b"%PDF"))
            self.assertTrue(content.rstrip().endswith(b"%%EOF"))

            recorded = json.loads(
                (Path(result["run_dir"]) / "result.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(set(recorded["exports"]), {"docx", "xlsx", "pdf"})

    def test_export_to_custom_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._doe_result(tmp)
            out_dir = Path(tmp) / "exports"
            exports = export_report(result, formats=["pdf"], out_dir=out_dir)
            self.assertEqual(Path(exports["pdf"]).parent, out_dir.resolve())
            self.assertTrue(Path(exports["pdf"]).is_file())

    def test_normalize_formats(self):
        self.assertEqual(normalize_formats(None), ["docx", "xlsx", "pdf"])
        self.assertEqual(normalize_formats("word, excel"), ["docx", "xlsx"])
        self.assertEqual(
            normalize_formats(["pdf", "PDF", "doc"]), ["pdf", "docx"]
        )
        with self.assertRaises(ValueError):
            normalize_formats(["html"])
        with self.assertRaises(ValueError):
            normalize_formats([])

    def test_export_doe_design(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "design"
            run_dir.mkdir()
            design = {
                "method": "DOE 试验设计生成",
                "engine": "Minitab",
                "summary": {
                    "因子数": 2,
                    "试验次数": 4,
                    "仿行": 1,
                    "中心点": 0,
                    "随机化": "是",
                },
                "factor_names": ["A", "B"],
                "columns": ["标准序", "运行序", "中心点", "区段", "A", "B", "响应"],
                "rows": [
                    [1, 1, 1, 1, -1.0, -1.0, None],
                    [2, 2, 1, 1, 1.0, -1.0, None],
                    [3, 3, 1, 1, -1.0, 1.0, None],
                    [4, 4, 1, 1, 1.0, 1.0, None],
                ],
                "run_dir": str(run_dir),
            }
            (run_dir / "result.json").write_text(
                json.dumps(design, ensure_ascii=False), encoding="utf-8"
            )

            exports = export_report(
                design, formats=["docx", "xlsx", "pdf"], run_dir=run_dir
            )
            for path in exports.values():
                self.assertTrue(Path(path).is_file())
                self.assertGreater(Path(path).stat().st_size, 1000)

            text = _docx_text(exports["docx"])
            self.assertIn("DOE 试验设计报告", text)
            self.assertIn("运行表", text)
            workbook = load_workbook(exports["xlsx"])
            self.assertIn("运行表", workbook.sheetnames)
            self.assertEqual(workbook["运行表"].max_row, 5)  # 表头 + 4 行
            self.assertTrue(
                Path(exports["pdf"]).read_bytes().startswith(b"%PDF")
            )

    def test_export_without_tables_or_charts(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_file = Path(tmp) / "simple.xlsx"
            pd.DataFrame(
                {"X": [1, 2, 3, 4, 5], "Y": [2.0, 4.1, 5.9, 8.2, 9.8]}
            ).to_excel(data_file, index=False)
            result = core.run_analysis(
                file=data_file,
                sheet="Sheet1",
                columns=["X", "Y"],
                method="相关性分析",
                out_root=Path(tmp) / "reports",
                make_charts=False,
            )
            exports = export_report(result, formats=["docx", "pdf"])
            self.assertTrue(Path(exports["docx"]).is_file())
            self.assertTrue(
                Path(exports["pdf"]).read_bytes().startswith(b"%PDF")
            )


if __name__ == "__main__":
    unittest.main()
