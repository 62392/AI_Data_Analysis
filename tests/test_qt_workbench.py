# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QDialog
    from workbench_qt import DesignDialog, QtWorkbench, ScopeDialog
except ImportError:  # optional prototype dependency
    Qt = None
    QApplication = None
    QDialog = None
    QtWorkbench = None
    ScopeDialog = None
    DesignDialog = None

import pandas as pd

from src import analysis_core as core


@unittest.skipIf(QApplication is None, "PySide6 optional dependency is not installed")
class TestQtWorkbench(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_method_roles_update_and_scope_filter_applies(self):
        window = QtWorkbench()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.xlsx"
            pd.DataFrame(
                {"x": [1, 2, 3, 4], "y": [2, 4, 6, 8], "group": ["a", "a", "b", "b"]}
            ).to_excel(path, index=False)
            window.file_path = str(path)
            window.load_sheet("Sheet1")

            window.method_combo.setCurrentText("相关性分析")
            self.assertEqual(len(window.column_selectors), 2)
            self.assertNotEqual(
                window.column_selectors[0].currentData(),
                window.column_selectors[1].currentData(),
            )
            self.assertTrue(window.method_hint.text().splitlines()[0].startswith("Python"))
            self.assertEqual(window.current_step, 3)
            window._update_stepper(2)
            self.assertEqual(window.step_progress.value(), 3)
            self.assertTrue(window._step_buttons[1].isChecked())
            self.assertEqual(window._step_buttons[2].property("stepState"), "complete")

            dialog = ScopeDialog(window.df, [], window)
            dialog.add_row()
            row = dialog.rows[0]
            row["column"].setCurrentIndex(0)
            row["operator"].setCurrentText(">")
            row["value"].setText("2")
            dialog.update_preview()
            self.assertIn("2 / 4", dialog.preview_label.text())
            dialog.accept()
            self.assertEqual(len(dialog.filters), 1)
            window.row_filters = dialog.filters
            window.scope_df = window.df.loc[window.df["x"] > 2].copy()
            window.update_scope_view()
            self.assertEqual(len(window.scope_df), 2)
        window.close()

    def test_sidebar_navigation_tracks_completion_not_selection(self):
        window = QtWorkbench()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.xlsx"
            pd.DataFrame({"x": [1, 2, 3], "y": [2, 4, 6]}).to_excel(path, index=False)
            window.file_path = str(path)
            window.load_sheet("Sheet1")

            window._step_buttons[3].click()
            self.assertEqual(window.current_step, 3)
            self.assertEqual(window.step_progress.value(), 3)
            self.assertIn("先完成分析", window.status_label.text())

            window.last_result = {"run_dir": tmp}
            window._step_buttons[3].click()
            self.assertEqual(window.current_step, 4)
            self.assertEqual(window.step_progress.value(), 4)
            window._step_buttons[0].click()
            self.assertEqual(window.current_step, 1)
            self.assertEqual(window.step_progress.value(), 4)
            self.assertEqual(window._step_buttons[0].property("stepState"), "active")
        window.close()

    def test_scope_change_discards_stale_results_and_busy_state_disables_controls(self):
        window = QtWorkbench()
        frame = pd.DataFrame({"x": [1, 2, 3, 4], "y": [2, 4, 6, 8]})
        window.df = frame
        window.scope_df = frame.copy()
        window.file_path = "input.xlsx"
        window.sheet = "Sheet1"
        window.populate_selectors()
        window.last_result = {"run_dir": "reports/old"}
        window.result_view.setPlainText("旧分析结果")
        window.open_report_button.setEnabled(True)
        window.export_button.setEnabled(True)
        dialog = Mock()
        dialog.filters = [{"column": 0, "column_name": "x", "operator": ">", "value": "2"}]
        dialog.exec.return_value = QDialog.DialogCode.Accepted
        with patch("workbench_qt.ScopeDialog", return_value=dialog):
            window.open_scope()
        self.assertIsNone(window.last_result)
        self.assertEqual(window.result_view.toPlainText(), "")
        self.assertFalse(window.open_report_button.isEnabled())
        self.assertFalse(window.export_button.isEnabled())
        self.assertEqual(len(window.scope_df), 2)

        window._set_busy("正在分析…")
        self.assertFalse(window.method_combo.isEnabled())
        self.assertFalse(window.alpha_edit.isEnabled())
        self.assertFalse(window._step_buttons[2].isEnabled())
        window._set_idle("完成")
        self.assertTrue(window.method_combo.isEnabled())
        self.assertTrue(window.alpha_edit.isEnabled())
        self.assertTrue(window._step_buttons[2].isEnabled())
        window.close()

    def test_doe_dialog_defaults_and_optional_parameters(self):
        dialog = DesignDialog()
        values = dialog.values()
        self.assertEqual(values["factors"], 3)
        self.assertIsNone(values["runs"])
        self.assertIsNone(values["fraction"])
        self.assertTrue(values["randomize"])
        dialog.use_runs.setChecked(True)
        values = dialog.values()
        self.assertEqual(values["runs"], 8)
        dialog.close()

    def test_export_dialog_selects_formats(self):
        from workbench_qt import ExportDialog

        dialog = ExportDialog()
        self.assertEqual(dialog.selected_formats(), ["docx", "xlsx", "pdf"])
        dialog.formats["pdf"].setChecked(False)
        self.assertEqual(dialog.selected_formats(), ["docx", "xlsx"])
        dialog.close()

    def test_switching_from_doe_to_fixed_method_and_completing_analysis_keeps_result(self):
        window = QtWorkbench()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            excel = tmp_path / "data.xlsx"
            pd.DataFrame(
                {"A": [-1, 1, -1, 1], "B": [-1, -1, 1, 1], "响应": [10.0, 12.0, 14.0, 18.0]}
            ).to_excel(excel, index=False)
            window.file_path = str(excel)
            window.load_sheet("Sheet1")

            # 先切换到 DOE（创建 factor_list / response_combo），再切回固定列方法
            window.method_combo.setCurrentText("DOE 试验分析")
            self.assertIsNotNone(window.factor_list)
            window.method_combo.setCurrentText("相关性分析")
            self.assertIsNone(window.factor_list)
            self.assertIsNone(window.response_combo)

            # _set_busy / _set_idle 不应因旧 Qt 控件指针崩溃
            window._set_busy("测试忙碌态…")
            window._set_idle("测试就绪")

            from PySide6.QtGui import QImage

            chart_file = tmp_path / "chart.png"
            image = QImage(16, 16, QImage.Format.Format_ARGB32)
            image.fill(0)
            self.assertTrue(image.save(str(chart_file)))
            fake_result = {
                "method": "相关性分析",
                "input": {"n": 4, "row_filters": []},
                "duration_sec": 0.12,
                "metrics": {"Pearson 相关系数 r": 0.99},
                "tables": [{"title": "详细表", "columns": ["项", "值"], "rows": [["A", 1.5]]}],
                "conclusion": "测试结论",
                "interpretation": {"provider": "rules", "summary": "测试解读", "highlights": [], "advice": []},
                "charts": [str(chart_file)],
                "run_dir": str(tmp_path),
            }
            window.analysis_finished(fake_result)

            # 结果保留，不会在 _set_idle 时被误清除
            self.assertIsNotNone(window.last_result)
            self.assertEqual(window.last_result_kind, "analysis")
            self.assertTrue(window.open_report_button.isEnabled())
            self.assertTrue(window.export_button.isEnabled())
            self.assertIn("分析完成", window.status_label.text())
            rendered_html = window.result_view.toHtml()
            self.assertIn("详细表", rendered_html)
            self.assertIn("<img", rendered_html)
        window.close()

    def test_structured_param_inputs_and_typed_column_selectors(self):
        window = QtWorkbench()
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "sample.csv"
            pd.DataFrame(
                {"group": ["A", "A", "B", "B"], "value": [10.1, 10.4, 15.2, 15.8]}
            ).to_csv(csv_path, index=False, encoding="utf-8-sig")

            # 验证 _file_loaded（异步加载回调路径）与 CSV 支持
            sheets = core.list_sheets(csv_path)
            self.assertEqual(sheets, ["CSV"])
            window._file_loaded((str(csv_path), sheets, core.read_sheet(csv_path, sheets[0])))

            # ANOVA 自动按 numeric / category 匹配默认列，并显示类型标签
            window.method_combo.setCurrentText("单因素方差分析")
            self.assertEqual(window.column_selectors[0].currentData(), 1)  # value (numeric)
            self.assertEqual(window.column_selectors[1].currentData(), 0)  # group (category)
            self.assertIn("数值", window.column_selectors[0].currentText())
            self.assertIn("分类", window.column_selectors[1].currentText())

            # 过程能力分析生成结构化参数表单并实时校验
            window.method_combo.setCurrentText("过程能力分析")
            self.assertEqual(set(window.param_inputs), {"lsl", "usl", "target", "subgroup"})
            lsl_field = window.param_inputs["lsl"][0]
            lsl_field.setText("abc")
            self.assertFalse(window.run_button.isEnabled())
            self.assertIn("数字", window.validation_label.text())
            lsl_field.setText("9.5")
            self.assertTrue(window.run_button.isEnabled())
        window.close()

    def test_history_dialog_and_load_historical_result(self):
        import json
        from src import report as report_module
        from workbench_qt import HistoryDialog

        window = QtWorkbench()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "reports"
            run_dir = root / "20261219_215500"
            run_dir.mkdir(parents=True)
            payload = {
                "method": "相关性分析",
                "input": {"file": "demo.csv", "sheet": "CSV", "columns": ["X", "Y"], "n": 10},
                "duration_sec": 0.05,
                "metrics": {"Pearson 相关系数 r": 0.98},
                "conclusion": "历史结论文本",
                "interpretation": {"provider": "rules", "summary": "历史解读", "highlights": [], "advice": []},
                "charts": [],
                "tables": [],
                "finished_at": "2026-12-19T21:55:00",
            }
            (run_dir / "result.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            runs = report_module.list_recent_runs(root=root, limit=10)
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]["method"], "相关性分析")

            dialog = HistoryDialog(runs, window)
            self.assertEqual(dialog.list_widget.count(), 1)
            dialog.accept()
            self.assertEqual(dialog.selected_run_dir, str(run_dir))

            window.load_historical_result(dialog.selected_run_dir)
            self.assertEqual(window.last_result_kind, "history")
            self.assertTrue(window.open_report_button.isEnabled())
            self.assertTrue(window.export_button.isEnabled())
            self.assertIn("历史结论文本", window.result_view.toPlainText())
            self.assertEqual(window.step_progress.value(), 4)
            dialog.close()
        window.close()

    def test_smart_explore_tab_profiles_and_plans_from_intent(self):
        window = QtWorkbench()
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "smart.csv"
            pd.DataFrame(
                {
                    "序号": list(range(1, 21)),
                    "机台": ["M1"] * 10 + ["M2"] * 10,
                    "温度": [170 + i for i in range(20)],
                    "厚度": [10.0 + 0.1 * i + (1.5 if i >= 10 else 0.0) for i in range(20)],
                }
            ).to_csv(csv_path, index=False, encoding="utf-8-sig")

            window.file_path = str(csv_path)
            window.load_sheet("CSV")
            self.assertFalse(window.profile_summary_label.isHidden())
            self.assertIn("全表体检", window.profile_summary_label.text())

            # 输入自然语言意图并点击智能规划
            window.intent_edit.setText("看看温度和机台对厚度的影响，规格 9.5~14.5")
            window.apply_intent_plan()
            self.assertEqual(window.explore_target_combo.currentData(), 3)  # 厚度
            self.assertEqual(window.spec_lsl.text(), "9.5")
            self.assertEqual(window.spec_usl.text(), "14.5")
            analyses, charts = window._selected_plan_items()
            self.assertTrue(any(a["id"] == "screen_factors" for a in analyses))
            # 默认一图一文件，勾选独立分布图与运行图，而非强制拼接六合一
            chart_ids = {c["id"] for c in charts}
            self.assertIn("histogram_fit", chart_ids)
            self.assertIn("run_chart", chart_ids)
            self.assertNotIn("sixpack", chart_ids)
            self.assertTrue(window.run_plan_button.isEnabled())

            # 自定义报告输出目录
            custom_out = Path(tmp) / "my_reports"
            window.set_output_root(custom_out)
            self.assertEqual(window.output_root, custom_out.resolve())
            self.assertIn("my_reports", window.output_dir_label.text())

            # 验证在 1080p 缩放窗口尺寸下控件不会被垂直压缩遮挡
            window.resize(1366, 768)
            window.show()
            self.app.processEvents()
            self.assertGreaterEqual(window.explore_target_combo.height(), 30)
            self.assertGreaterEqual(window.explore_group_combo.height(), 30)
            self.assertGreaterEqual(window.spec_lsl.height(), 28)
            self.assertGreaterEqual(window.explore_factors_list.height(), 100)
        window.close()

    def test_manual_header_row_reloads_real_columns_and_shows_hint(self):
        window = QtWorkbench()
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "titled.csv"
            csv_path.write_text(
                "数据收集记录表,,\n序列,温度,厚度\n1,175,10.1\n2,178,10.4\n3,180,10.8\n4,182,11.0\n",
                encoding="utf-8-sig",
            )
            window.file_path = str(csv_path)
            window.load_sheet("CSV", header_row=1)
            # 第 1 行是大标题时，提示建议调为第 2 行
            self.assertIn("第 2 行", window.status_label.text())
            self.assertTrue(window.header_row_spin.isEnabled())

            # 手动切换到第 2 行作为表头后，立即加载出真实列名
            window.load_sheet("CSV", header_row=2)
            self.assertEqual(window.header_row, 2)
            self.assertEqual(window.header_row_spin.value(), 2)
            self.assertEqual(list(window.df.columns), ["序列", "温度", "厚度"])
            # 序列被识别为序号列，默认目标 Y 自动跳过第 1 列并选中非序号数值列
            self.assertIn("温度", window.explore_target_combo.currentText())
            items_text = [window.explore_target_combo.itemText(i) for i in range(window.explore_target_combo.count())]
            self.assertTrue(any("厚度" in text for text in items_text))
        window.close()

    def test_factor_quick_select_buttons_and_clean_multiline_headers(self):
        window = QtWorkbench()
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "factors.csv"
            pd.DataFrame(
                {
                    "序列": list(range(1, 13)),
                    "机台": ["M1"] * 6 + ["M2"] * 6,
                    "固定参数": [1.0] * 12,
                    "氨气\n流量": [7.0 + 0.1 * i for i in range(12)],
                    "挤出\n速度": [9800 - 10 * i for i in range(12)],
                    "CT": [5.5 + 0.08 * i for i in range(12)],
                }
            ).to_csv(csv_path, index=False, encoding="utf-8-sig")

            window.file_path = str(csv_path)
            window.load_sheet("CSV")
            # 表头换行在列表与下拉框中已清理为单行
            factor_texts = [window.explore_factors_list.item(i).text() for i in range(window.explore_factors_list.count())]
            self.assertTrue(any("氨气流量" in t and "\n" not in t for t in factor_texts))

            # 把 CT 设为目标 Y（索引 5）
            pos = window.explore_target_combo.findData(5)
            window.explore_target_combo.setCurrentIndex(pos)

            # 全选数值列：应只选 氨气流量(3)、挤出速度(4)，跳过 序列(0)、机台(1)、固定参数(2)、目标CT(5)
            window.select_numeric_factors()
            selected_num = {
                window.explore_factors_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(window.explore_factors_list.count())
                if window.explore_factors_list.item(i).isSelected()
            }
            self.assertEqual(selected_num, {3, 4})
            self.assertEqual(window.factors_count_label.text(), "已选 2 列")
            _, charts = window._selected_plan_items()
            self.assertIn("corr_r_p_bar", {c["id"] for c in charts})

            # 全选：额外纳入分类列 机台(1)，仍跳过 序列(0)、固定参数(2)、目标CT(5)
            window.select_all_factors()
            selected_all = {
                window.explore_factors_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(window.explore_factors_list.count())
                if window.explore_factors_list.item(i).isSelected()
            }
            self.assertEqual(selected_all, {1, 3, 4})
            self.assertEqual(window.factors_count_label.text(), "已选 3 列")

            # 清空
            window.clear_selected_factors()
            self.assertEqual(window.factors_count_label.text(), "已选 0 列")
        window.close()


if __name__ == "__main__":
    unittest.main()
