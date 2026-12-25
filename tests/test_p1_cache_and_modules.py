# -*- coding: utf-8 -*-
"""P1-2 & P1-3 测试：Excel/CSV 线程安全读表 LRU 缓存 + 大模块拆包向后兼容。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from src import analysis_core as core  # noqa: E402
from src import charts  # noqa: E402
from src import export  # noqa: E402
from src import methods  # noqa: E402


class TestSheetReadCache(unittest.TestCase):
    def setUp(self):
        core.clear_sheet_cache()

    def tearDown(self):
        core.clear_sheet_cache()

    def test_excel_cache_hit_miss_sheet_unification_and_header_row_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.xlsx"
            with pd.ExcelWriter(path, engine="openpyxl") as writer:
                pd.DataFrame({"A": [1, 2, 3], "B": [10, 20, 30]}).to_excel(
                    writer, sheet_name="Data", index=False
                )
                pd.DataFrame({"X": [5, 6], "Y": [7, 8]}).to_excel(
                    writer, sheet_name="Second", index=False
                )

            with mock.patch.object(
                pd, "read_excel", wraps=pd.read_excel
            ) as spy_read, mock.patch.object(
                pd, "ExcelFile", wraps=pd.ExcelFile
            ) as spy_excel:
                # 1) list_sheets 首次未命中，第二次命中
                self.assertEqual(core.list_sheets(path), ["Data", "Second"])
                self.assertEqual(core.list_sheets(path), ["Data", "Second"])
                self.assertEqual(spy_excel.call_count, 1)
                info = core.sheet_cache_info()
                self.assertEqual(info["sheet_list_misses"], 1)
                self.assertEqual(info["sheet_list_hits"], 1)

                # 2) read_sheet 首次未命中；sheet=None / 0 / "Data" 命中同一缓存条目
                df1 = core.read_sheet(path, "Data", header_row=1)
                df2 = core.read_sheet(path, None, header_row=1)
                df3 = core.read_sheet(path, 0, header_row=1)
                self.assertEqual(spy_read.call_count, 1)
                pd.testing.assert_frame_equal(df1, df2)
                pd.testing.assert_frame_equal(df1, df3)

                # 3) 切换 header_row 或 sheet → 独立键，重新读取一次后再次命中
                _ = core.read_sheet(path, "Data", header_row=2)
                _ = core.read_sheet(path, "Data", header_row=2)
                _ = core.read_sheet(path, "Second", header_row=1)
                _ = core.read_sheet(path, "Second", header_row=1)
                self.assertEqual(spy_read.call_count, 3)

                # 4) use_cache=False 绕过缓存
                _ = core.read_sheet(path, "Data", header_row=1, use_cache=False)
                self.assertEqual(spy_read.call_count, 4)

    def test_cache_deep_copy_isolation_and_mtime_invalidation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.csv"
            pd.DataFrame({"x": [1, 2, 3], "y": [4, 5, 6]}).to_csv(path, index=False)

            # 首次返回对象被调用方原地篡改，不应污染缓存
            df_miss = core.read_sheet(path)
            df_miss.iloc[0, 0] = 9999
            df_miss["injected"] = 1

            df_hit = core.read_sheet(path)
            self.assertEqual(int(df_hit.iloc[0, 0]), 1)
            self.assertNotIn("injected", df_hit.columns)
            # 命中返回对象被原地篡改，也不应污染缓存
            df_hit.iloc[0, 0] = -8888
            df_hit2 = core.read_sheet(path)
            self.assertEqual(int(df_hit2.iloc[0, 0]), 1)

            # 磁盘文件更新（修改内容与 mtime）→ 自动失效并读取新值
            old_stat = path.stat()
            pd.DataFrame({"x": [100, 200, 300, 400], "y": [1, 2, 3, 4]}).to_csv(
                path, index=False
            )
            os.utime(path, ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns + 5_000_000_000))

            df_fresh = core.read_sheet(path)
            self.assertEqual(len(df_fresh), 4)
            self.assertEqual(int(df_fresh.iloc[0, 0]), 100)

    def test_concurrent_read_sheet_is_threadsafe(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "concurrent.xlsx"
            pd.DataFrame({"v": list(range(50))}).to_excel(path, index=False)

            def _read(_i: int) -> int:
                df = core.read_sheet(path, "Sheet1")
                df["v"] = df["v"] + _i  # 每线程独立修改副本
                return int(df["v"].iloc[0])

            with ThreadPoolExecutor(max_workers=6) as pool:
                results = list(pool.map(_read, range(12)))
            self.assertEqual(results, list(range(12)))
            self.assertGreaterEqual(core.sheet_cache_info()["hits"], 6)


class TestPackageModularizationCompatibility(unittest.TestCase):
    def test_export_methods_charts_are_packages_with_intact_exports(self):
        self.assertTrue(Path(export.__file__).name == "__init__.py")
        self.assertTrue(Path(methods.__file__).name == "__init__.py")
        self.assertTrue(Path(charts.__file__).name == "__init__.py")

        # 方法注册表完整性与顺序保持不变
        expected_head = ["描述性统计", "正态性检验", "相关性分析", "回归分析", "多元线性回归"]
        self.assertEqual(list(methods.METHODS.keys())[:5], expected_head)
        self.assertIn("DOE 试验分析", methods.METHODS)

        # 所有图函数均带有线程安全包装标记
        for name in charts.__all__:
            obj = getattr(charts, name)
            if callable(obj) and (name.endswith("_figure") or name.endswith("_figures")):
                self.assertTrue(
                    getattr(obj, "_is_threadsafe_wrapped", False),
                    f"charts.{name} 缺少线程安全包装",
                )

    def test_qt_workbench_uses_extracted_ui_panel_mixins(self):
        try:
            from src.ui import ClassicPanelMixin, ExplorePanelMixin, ResultPanelMixin
            from workbench_qt import QtWorkbench
        except ImportError:
            self.skipTest("PySide6 optional dependency is not installed")

        self.assertTrue(issubclass(QtWorkbench, ExplorePanelMixin))
        self.assertTrue(issubclass(QtWorkbench, ClassicPanelMixin))
        self.assertTrue(issubclass(QtWorkbench, ResultPanelMixin))


if __name__ == "__main__":
    unittest.main()
