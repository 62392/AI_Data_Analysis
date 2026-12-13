# -*- coding: utf-8 -*-
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from src import analysis_core as core


class TestRowFilters(unittest.TestCase):
    def test_multiple_filters_are_combined_with_and(self):
        frame = pd.DataFrame(
            {"value": [1, 2, 3, 4], "group": ["a", "b-1", "b-2", "a"]}
        )
        filtered = core.apply_row_filters(
            frame,
            [
                {"column": 0, "operator": ">=", "value": "2"},
                {"column": 1, "operator": "包含", "value": "b"},
            ],
        )
        self.assertEqual(filtered["value"].tolist(), [2, 3])

    def test_empty_and_invalid_filters(self):
        frame = pd.DataFrame({"x": [1, 2]})
        self.assertEqual(len(core.apply_row_filters(frame)), 2)
        with self.assertRaises(core.AnalysisError):
            core.apply_row_filters(frame, [{"column": 0, "operator": ">="}])
        with self.assertRaises(core.AnalysisError):
            core.apply_row_filters(frame, [{"column": 3, "operator": "等于", "value": "1"}])

    def test_filtered_analysis_records_scope_in_results_and_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scope.xlsx"
            pd.DataFrame(
                {"time": [1, 2, 3, 4, 5], "response": [3, 5, 7, 9, 11]}
            ).to_excel(path, index=False)
            result = core.run_analysis(
                file=path,
                sheet="Sheet1",
                columns=[0, 1],
                method="相关性分析",
                row_filters=[
                    {"column": 0, "column_name": "time", "operator": ">=", "value": "3"}
                ],
                out_root=Path(tmp) / "reports",
                make_charts=False,
                interpret=False,
            )
            self.assertEqual(result["input"]["n"], 3)
            report = Path(result["report_md"]).read_text(encoding="utf-8")
            self.assertIn("time >= 3", report)


if __name__ == "__main__":
    unittest.main()
