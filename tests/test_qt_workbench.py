# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtWidgets import QApplication, QDialog
    from workbench_qt import (
        DataFramePreviewModel,
        DesignDialog,
        ElidedLabel,
        QtWorkbench,
        ScopeDialog,
    )
except ImportError:  # optional prototype dependency
    QRect = None
    Qt = None
    QApplication = None
    QDialog = None
    DataFramePreviewModel = None
    ElidedLabel = None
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

    def test_initial_window_geometry_centers_at_50_percent_area(self):
        for avail in (
            QRect(0, 0, 1920, 1040),
            QRect(0, 0, 2560, 1400),
            QRect(100, 40, 1536, 824),
        ):
            rect = QtWorkbench.compute_initial_geometry(avail)
            area_ratio = (rect.width() * rect.height()) / (avail.width() * avail.height())
            self.assertGreaterEqual(area_ratio, 0.48)
            self.assertLessEqual(area_ratio, 0.53)
            self.assertLessEqual(abs(rect.center().x() - avail.center().x()), 1)
            self.assertLessEqual(abs(rect.center().y() - avail.center().y()), 1)
            self.assertTrue(avail.contains(rect))

        # 小屏（如 1366×728）下仍完整落在可用区域内且不溢出
        small = QRect(0, 0, 1366, 728)
        rect_small = QtWorkbench.compute_initial_geometry(small)
        self.assertTrue(small.contains(rect_small))
        self.assertGreaterEqual(rect_small.width(), QtWorkbench.MIN_WINDOW_WIDTH)
        self.assertGreaterEqual(rect_small.height(), QtWorkbench.MIN_WINDOW_HEIGHT)

    def test_result_fullscreen_toggle_and_restore(self):
        window = QtWorkbench()
        window.show()
        self.app.processEvents()
        window.analysis_finished(
            {
                "method": "多因子关键原因筛查",
                "engine": "Python",
                "input": {"n": 54, "row_filters": []},
                "duration_sec": 0.25,
                "metrics": {"显著因子数": 3},
                "tables": [],
                "conclusion": "测试全屏结果展示",
                "interpretation": {"provider": "rules", "summary": "解读摘要", "highlights": [], "advice": []},
                "charts": [],
                "run_dir": str(Path.cwd()),
            }
        )
        self.assertFalse(window.is_result_fullscreen)
        self.assertFalse(window.header_frame.isHidden())
        self.assertFalse(window.preview_box.isHidden())

        window.toggle_result_fullscreen(True)
        self.app.processEvents()
        self.assertTrue(window.is_result_fullscreen)
        self.assertTrue(window.header_frame.isHidden())
        self.assertTrue(window.source_box.isHidden())
        self.assertTrue(window.sidebar_frame.isHidden())
        self.assertTrue(window.plan_box.isHidden())
        self.assertTrue(window.preview_box.isHidden())
        self.assertFalse(window.result_box.isHidden())
        self.assertFalse(window.fs_export_btn.isHidden())
        self.assertIn("退出全屏", window.result_fullscreen_btn.text())

        window.exit_result_fullscreen()
        self.app.processEvents()
        self.assertFalse(window.is_result_fullscreen)
        self.assertFalse(window.header_frame.isHidden())
        self.assertFalse(window.source_box.isHidden())
        self.assertFalse(window.sidebar_frame.isHidden())
        self.assertFalse(window.plan_box.isHidden())
        self.assertFalse(window.preview_box.isHidden())
        self.assertTrue(window.fs_export_btn.isHidden())
        self.assertIn("全屏查看", window.result_fullscreen_btn.text())
        window.close()

    def test_fast_preview_model_and_console_log_formatter(self):
        import logging
        from src.common import ConsoleProgressFormatter

        model = DataFramePreviewModel()
        df = pd.DataFrame({"氨气\n流量": [7.5, float("nan")], "机台": ["M1", "M2"]})
        model.set_dataframe(df)
        self.assertEqual(model.rowCount(), 2)
        self.assertEqual(model.columnCount(), 2)
        self.assertEqual(model.headerData(0, Qt.Orientation.Horizontal), "氨气流量")
        self.assertEqual(model.data(model.index(0, 0)), "7.5")
        self.assertEqual(model.data(model.index(1, 0)), "")
        model.clear()
        self.assertEqual(model.rowCount(), 0)

        label = ElidedLabel("C:/very/long/path/to/data_file.xlsx")
        self.assertEqual(label.text(), "C:/very/long/path/to/data_file.xlsx")

        fmt = ConsoleProgressFormatter(use_color=False)
        rec = logging.LogRecord("workbench.ui", logging.INFO, __file__, 1, "[分析] 开始执行测试", (), None)
        rec.stage = "分析"
        line = fmt.format(rec)
        self.assertIn("| [分析] 开始执行测试", line)
        self.assertNotIn("[分析] [分析]", line)

        start_bat = Path(__file__).resolve().parents[1] / "start.bat"
        self.assertTrue(start_bat.is_file())
        content = start_bat.read_text(encoding="utf-8")
        self.assertIn("workbench_qt.py", content)
        self.assertIn("65001", content)

    def test_wheel_event_does_not_alter_dropdown_or_spinbox_selection(self):
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QWheelEvent

        window = QtWorkbench()
        window.explore_target_combo.addItems(["列A", "列B", "列C"])
        window.explore_target_combo.setCurrentIndex(1)
        window.header_row_spin.setEnabled(True)
        window.header_row_spin.setValue(2)

        def _make_wheel_event():
            return QWheelEvent(
                QPointF(5, 5),
                QPointF(5, 5),
                QPoint(0, 0),
                QPoint(0, -120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )

        ev_combo = _make_wheel_event()
        QApplication.sendEvent(window.explore_target_combo, ev_combo)
        self.assertEqual(window.explore_target_combo.currentIndex(), 1)
        self.assertFalse(ev_combo.isAccepted())

        ev_spin = _make_wheel_event()
        QApplication.sendEvent(window.header_row_spin, ev_spin)
        self.assertEqual(window.header_row_spin.value(), 2)
        self.assertFalse(ev_spin.isAccepted())

        ev_method = _make_wheel_event()
        orig_method = window.method_combo.currentIndex()
        QApplication.sendEvent(window.method_combo, ev_method)
        self.assertEqual(window.method_combo.currentIndex(), orig_method)
        self.assertFalse(ev_method.isAccepted())
        window.close()

    def test_summary_row_detection_and_one_click_exclude(self):
        window = QtWorkbench()
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "with_sum.csv"
            # 模拟前 10 行正常数据 + 第 11 行末尾未标注“合计”的 SUM 行
            df = pd.DataFrame(
                {
                    "周": [f"W{i}" for i in range(1, 11)] + [None],
                    "温度": [78.0 + 0.1 * i for i in range(10)] + [784.5],
                    "流量": [7.2 + 0.05 * i for i in range(10)] + [74.25],
                    "速度": [9800 - 10 * i for i in range(10)] + [97550],
                    "CT": [5.8 + 0.02 * i for i in range(10)] + [58.9],
                }
            )
            df.to_csv(csv_path, index=False, encoding="utf-8-sig")

            window.file_path = str(csv_path)
            window.load_sheet("CSV")
            self.assertFalse(window.summary_row_banner.isHidden())
            self.assertIn("第 11 行", window.summary_row_label.text())
            self.assertEqual(len(window.scope_df), 11)

            # 一键排除后，自动加入“周 非空”筛选，恢复为 10 行且预警条消失
            window.exclude_detected_summary_row()
            self.assertEqual(len(window.scope_df), 10)
            self.assertTrue(window.summary_row_banner.isHidden())
            self.assertEqual(len(window.row_filters), 1)
            self.assertEqual(window.row_filters[0]["operator"], "非空")
        window.close()

    def test_spec_debounce_flushed_before_reading_selected_plan_items(self):
        window = QtWorkbench()
        window.df = pd.DataFrame(
            {
                "A": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12],
                "Y": [10.1, 10.2, 10.0, 9.9, 10.1, 10.3, 10.0, 9.8, 10.2, 10.1, 9.9, 10.0],
            }
        )
        window.scope_df = window.df.copy()
        window.update_scope_view()
        window.explore_target_combo.setCurrentIndex(1)  # Y
        window.clear_selected_factors()

        # 修改规格限后不等 120ms 防抖定时器，立即读取所选方案应已包含过程能力分析
        window.spec_lsl.setText("9.5")
        window.spec_usl.setText("10.5")
        analyses, _charts = window._selected_plan_items()
        self.assertTrue(any(a["id"] == "过程能力分析" for a in analyses))
        self.assertFalse(window._spec_debounce_timer.isActive())
        window.close()

    def test_preview_model_handles_numpy_scalars_and_container_cells(self):
        import numpy as np
        from src.common import fmt_num, format_metric_value

        model = DataFramePreviewModel()
        df = pd.DataFrame(
            {
                "整数列": pd.Series([1, 2], dtype="int64"),
                "浮点列": pd.Series([np.float32(1.2345678), np.float32(2.5)], dtype="float32"),
                "列表列": pd.Series([[1, 2], [3, 4]], dtype="object"),
            }
        )
        model.set_dataframe(df)
        align_right = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        align_left = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.assertEqual(model.data(model.index(0, 0), Qt.ItemDataRole.TextAlignmentRole), align_right)
        self.assertEqual(model.data(model.index(0, 0)), "1")
        self.assertEqual(model.data(model.index(0, 1)), "1.23457")
        self.assertEqual(model.data(model.index(0, 2)), "[1, 2]")
        self.assertEqual(model.data(model.index(0, 2), Qt.ItemDataRole.TextAlignmentRole), align_left)

        self.assertEqual(fmt_num(np.int64(42)), "42")
        self.assertEqual(format_metric_value(np.float32(1.5)), "1.5")

    def test_summary_row_with_trailing_note_row_detected_and_excluded(self):
        window = QtWorkbench()
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "sum_with_note.csv"
            df = pd.DataFrame(
                {
                    "周": ["W1", "W2", "W3", "W4", "W5", None, None],
                    "温度": [10.0, 11.0, 12.0, 10.0, 11.0, 54.0, None],
                    "流量": [20.0, 22.0, 21.0, 19.0, 20.0, 102.0, None],
                    "压力": [5.1, 5.2, 5.0, 5.3, 5.1, 25.7, None],
                    "备注": ["ok", "ok", "ok", "ok", "ok", "", "以上为本月数据"],
                }
            )
            df.to_csv(csv_path, index=False, encoding="utf-8-sig")

            window.file_path = str(csv_path)
            window.load_sheet("CSV")
            self.assertFalse(window.summary_row_banner.isHidden())
            self.assertIn("第 6 行", window.summary_row_label.text())

            window.exclude_detected_summary_row()
            self.assertEqual(len(window.scope_df), 5)
            self.assertTrue(window.summary_row_banner.isHidden())
        window.close()

    def test_classic_tab_supports_generic_variable_column_multiple_regression(self):
        window = QtWorkbench()
        window.df = pd.DataFrame(
            {
                "序列": list(range(1, 16)),
                "氨气流量": [7.0 + 0.1 * i for i in range(15)],
                "混合器速度": [35 + i for i in range(15)],
                "干燥温度": [78.0 + 0.05 * i for i in range(15)],
                "CT": [5.5 + 0.06 * i for i in range(15)],
            }
        )
        window.scope_df = window.df.copy()
        window.file_path = "demo.xlsx"
        window.sheet = "data"
        window.update_scope_view()

        window.method_combo.setCurrentText("多元线性回归")
        self.assertIsNotNone(window.factor_list)
        self.assertIsNotNone(window.response_combo)
        # 默认因变量应自动定位到最后一个非序号数值列 CT（索引 4）
        self.assertEqual(window.response_combo.currentData(), 4)
        self.assertFalse(window.run_button.isEnabled())
        self.assertIn("至少选择 2 个", window.validation_label.text())

        # 勾选 2 个自变量（氨气流量、混合器速度）后立即就绪
        for i in range(window.factor_list.count()):
            item = window.factor_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) in (1, 2):
                item.setSelected(True)
        self.assertTrue(window.run_button.isEnabled())
        window.close()

    def test_main_entrypoint_initializes_logging_and_launches_cleanly(self):
        import workbench_qt

        before = set(self.app.topLevelWidgets())
        with patch.object(QApplication, "exec", return_value=0), patch.object(
            workbench_qt.sys, "exit"
        ) as mock_exit:
            workbench_qt.main()
        mock_exit.assert_called_once_with(0)
        for widget in set(self.app.topLevelWidgets()) - before:
            widget.close()

    def test_result_html_zebra_toc_provider_and_chart_viewer_dialog(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QImage
        from src.ui import ChartViewerDialog, render_analysis_html

        with tempfile.TemporaryDirectory() as tmp:
            chart_path = Path(tmp) / "hist.png"
            img = QImage(320, 200, QImage.Format.Format_ARGB32)
            img.fill(0xFF0F766E)
            self.assertTrue(img.save(str(chart_path)))

            fake_result = {
                "method": "正态性检验",
                "engine": "Python",
                "input": {"n": 20, "row_filters": []},
                "duration_sec": 0.08,
                "metrics": {"均值": 10.1, "标准差": 0.4},
                "tables": [
                    {
                        "title": "分位数明细",
                        "columns": ["分位", "值"],
                        "rows": [["Q1", 9.8], ["Q2", 10.1], ["Q3", 10.4]],
                    }
                ],
                "conclusion": "数据近似正态",
                "interpretation": {"provider": "llm", "model": "deepseek-chat", "llm_text": "过程处于稳定状态"},
                "charts": [str(chart_path)],
                "run_dir": tmp,
            }
            rendered = render_analysis_html(fake_result, viewport_width=800)
            self.assertIn('bgcolor="#F4F4F0"', rendered)
            self.assertIn("#sec-metrics", rendered)
            self.assertIn("#sec-charts", rendered)
            self.assertIn("LLM 增强解读（deepseek-chat）", rendered)
            self.assertIn('href="chart://view/0"', rendered)

            viewer = ChartViewerDialog(chart_path, title="测试图表")
            viewer.set_zoom(1.5)
            self.assertIn("150%", viewer.zoom_label.text())
            viewer.fit_to_window()
            self.assertIn("适应", viewer.zoom_label.text())
            self.assertTrue(viewer.copy_to_clipboard())
            viewer.close()

            window = QtWorkbench()
            window.analysis_finished(fake_result)
            with patch.object(window, "open_chart_viewer") as mock_open:
                window._on_result_anchor_clicked(QUrl("chart://view/0"))
                mock_open.assert_called_once_with(chart_path)
            window.close()

    def test_non_destructive_stale_banner_and_shared_alpha_bar(self):
        window = QtWorkbench()
        window.df = pd.DataFrame({"X1": [1, 2, 3, 4, 5], "X2": [5, 4, 3, 2, 1], "Y": [2, 4, 6, 8, 10]})
        window.scope_df = window.df.copy()
        window.file_path = "demo.xlsx"
        window.sheet = "Sheet1"
        window.update_scope_view()

        window.analysis_finished(
            {
                "method": "相关性分析",
                "engine": "Python",
                "input": {"n": 5, "row_filters": []},
                "duration_sec": 0.02,
                "metrics": {"r": 1.0},
                "tables": [],
                "conclusion": "完全正相关",
                "interpretation": {"provider": "rules", "summary": "高度线性相关", "highlights": [], "advice": []},
                "charts": [],
                "run_dir": str(Path.cwd()),
            }
        )
        self.assertTrue(window.result_stale_banner.isHidden())

        # 修改公共参数 α 后保留上一轮结果，展示温和过期提示横幅而非清空内容
        window.alpha_edit.setText("0.01")
        self.assertIsNotNone(window.last_result)
        self.assertIn("完全正相关", window.result_view.toPlainText())
        self.assertFalse(window.result_stale_banner.isHidden())
        window.close()

    def test_factor_search_sidebar_collapse_expand_and_scoped_escape(self):
        window = QtWorkbench()
        window.df = pd.DataFrame(
            {
                "温度": [1, 2, 3, 4, 5],
                "压力": [5, 6, 7, 8, 9],
                "机台": ["A", "A", "B", "B", "A"],
                "厚度": [10.1, 10.2, 10.4, 10.5, 10.3],
            }
        )
        window.scope_df = window.df.copy()
        window.update_scope_view()

        # 因子搜索只隐藏不匹配项，不丢失已选状态
        window.select_all_factors()
        before_count = window.factors_count_label.text()
        window.explore_factor_search.setText("温度")
        visible_items = [
            window.explore_factors_list.item(i).text()
            for i in range(window.explore_factors_list.count())
            if not window.explore_factors_list.item(i).isHidden()
        ]
        self.assertEqual(len(visible_items), 1)
        self.assertIn("温度", visible_items[0])
        self.assertEqual(window.factors_count_label.text(), before_count)

        # 侧边栏折叠与恢复
        self.assertFalse(window.is_sidebar_collapsed)
        window.toggle_sidebar(True)
        self.assertTrue(window.is_sidebar_collapsed)
        self.assertEqual(window._step_buttons[0].text(), "01")
        self.assertTrue(window.workflow_title.isHidden())
        window.toggle_sidebar(False)
        self.assertFalse(window.is_sidebar_collapsed)
        self.assertIn("选择数据", window._step_buttons[0].text())

        # Esc 快捷键默认禁用，仅在窗口内展开或全屏时激活
        self.assertFalse(window._fs_exit_shortcut.isEnabled())
        window.toggle_result_expanded(True)
        self.assertTrue(window.is_result_expanded)
        self.assertTrue(window._fs_exit_shortcut.isEnabled())
        self.assertTrue(window.preview_box.isHidden())
        window.exit_result_fullscreen()
        self.assertFalse(window.is_result_expanded)
        self.assertFalse(window._fs_exit_shortcut.isEnabled())
        self.assertFalse(window.preview_box.isHidden())
        window.close()

    def test_preview_tail_mode_summary_locate_and_scope_completer(self):
        window = QtWorkbench()
        n_rows = 240
        df = pd.DataFrame(
            {
                "周": [f"W{i}" for i in range(1, n_rows)] + [None],
                "机台": (["M1", "M2"] * (n_rows // 2)),
                "温度": [78.0] * (n_rows - 1) + [78.0 * (n_rows - 1)],
                "流量": [7.0] * (n_rows - 1) + [7.0 * (n_rows - 1)],
                "速度": [100.0] * (n_rows - 1) + [100.0 * (n_rows - 1)],
            }
        )
        window.df = df
        window.scope_df = df.copy()
        window.update_scope_view()

        # 默认预览前 200 行，行号从 1 开始
        self.assertEqual(window.table_model.rowCount(), 200)
        self.assertEqual(window.table_model.headerData(0, Qt.Orientation.Vertical), "1")
        # 检测到末尾第 240 行汇总行，点击定位自动切到后 100 行且偏移行号正确
        self.assertFalse(window.summary_row_banner.isHidden())
        window.locate_detected_summary_row()
        self.assertEqual(window.preview_mode, "tail")
        self.assertEqual(window.table_model.rowCount(), 100)
        self.assertEqual(window.table_model.headerData(0, Qt.Orientation.Vertical), "141")
        self.assertEqual(window.table_model.headerData(99, Qt.Orientation.Vertical), "240")
        self.assertIsNotNone(
            window.table_model.data(window.table_model.index(99, 0), Qt.ItemDataRole.BackgroundRole)
        )

        # ScopeDialog 分类列提供 QCompleter 联想且规则区放入滚动区
        dlg = ScopeDialog(df, [{"column": 1, "operator": "等于", "value": "M1"}], window)
        self.assertEqual(dlg.rows[0]["column"].currentData(), 1)
        self.assertIsNotNone(dlg.rows[0]["value"].completer())
        self.assertIsNotNone(dlg.rules_scroll)
        dlg.close()
        window.close()

    def test_settings_dialog_history_search_delete_qsettings_and_task_guard(self):
        import json
        from PySide6.QtCore import QMimeData, QSettings, QUrl
        from src.ui import HistoryDialog, SettingsDialog

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ini_path = tmp_path / "prefs.ini"
            custom_out = tmp_path / "custom_reports"
            custom_out.mkdir()
            csv_file = tmp_path / "demo.csv"
            pd.DataFrame({"X": [1, 2, 3], "Y": [2, 4, 6]}).to_csv(csv_file, index=False)

            # SettingsDialog 写入环境并可读取
            orig_engine = os.environ.get("WORKBENCH_ENGINE_MODE")
            orig_llm = os.environ.get("WORKBENCH_LLM_ENABLED")
            try:
                settings_dlg = SettingsDialog()
                pos = settings_dlg.engine_combo.findData("python")
                settings_dlg.engine_combo.setCurrentIndex(pos)
                settings_dlg.llm_enabled.setChecked(False)
                cfg = settings_dlg.apply_to_env()
                self.assertEqual(cfg["engine_mode"], "python")
                self.assertEqual(os.environ.get("WORKBENCH_ENGINE_MODE"), "python")
                settings_dlg.close()

                # QSettings 持久化偏好、最近文件与侧边栏折叠状态
                s1 = QSettings(str(ini_path), QSettings.Format.IniFormat)
                w1 = QtWorkbench(settings=s1)
                w1.set_output_root(custom_out)
                w1._record_recent_file(csv_file)
                w1.toggle_sidebar(True)
                self.assertTrue(w1.recent_files_button.isEnabled())
                mime = QMimeData()
                mime.setUrls([QUrl.fromLocalFile(str(csv_file))])
                self.assertEqual(w1._extract_droppable_file(mime), str(csv_file))
                w1.close()

                s2 = QSettings(str(ini_path), QSettings.Format.IniFormat)
                w2 = QtWorkbench(settings=s2)
                self.assertEqual(w2.output_root, custom_out.resolve())
                self.assertTrue(w2.is_sidebar_collapsed)
                self.assertIn(str(csv_file.resolve()), w2._recent_files)

                # 任务世代守卫忽略过期 task_id 回调
                tid1 = w2._next_task_id()
                tid2 = w2._next_task_id()
                called = []
                w2._guarded(tid1, lambda v: called.append(v), "stale")
                w2._guarded(tid2, lambda v: called.append(v), "fresh")
                self.assertEqual(called, ["fresh"])
                w2.close()
            finally:
                if orig_engine is None:
                    os.environ.pop("WORKBENCH_ENGINE_MODE", None)
                else:
                    os.environ["WORKBENCH_ENGINE_MODE"] = orig_engine
                if orig_llm is None:
                    os.environ.pop("WORKBENCH_LLM_ENABLED", None)
                else:
                    os.environ["WORKBENCH_LLM_ENABLED"] = orig_llm

            # HistoryDialog 搜索过滤与删除记录
            run1 = tmp_path / "r1"
            run2 = tmp_path / "r2"
            run1.mkdir()
            run2.mkdir()
            (run1 / "result.json").write_text(json.dumps({"method": "相关性分析"}), encoding="utf-8")
            (run2 / "result.json").write_text(json.dumps({"method": "过程能力分析"}), encoding="utf-8")
            runs = [
                {"run_dir": str(run1), "name": "r1", "method": "相关性分析", "file": "alpha.csv", "conclusion": "强相关"},
                {"run_dir": str(run2), "name": "r2", "method": "过程能力分析", "file": "beta.csv", "conclusion": "Cpk=1.6"},
            ]
            hdlg = HistoryDialog(runs)
            self.assertEqual(hdlg.filter_items("beta"), 1)
            self.assertEqual(hdlg._current_run_dir(), str(run2))
            self.assertTrue(hdlg.delete_selected_run(confirm=False))
            self.assertFalse(run2.exists())
            self.assertEqual(hdlg.list_widget.count(), 1)
            hdlg.close()

    def test_soft_ui_animations_and_reduced_motion_mode(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QFocusEvent
        from src.ui import (
            SettingsDialog,
            SmoothProgressBar,
            SoftIconChip,
            SoftInputFocusAnimator,
            SoftPrimaryButton,
            animate_banner_visible,
            effective_duration,
            fade_in_widget,
            is_reduced_motion,
            pulse_status_pill,
        )

        orig_rm = os.environ.get("WORKBENCH_REDUCED_MOTION")
        try:
            os.environ["WORKBENCH_REDUCED_MOTION"] = "0"
            self.assertFalse(is_reduced_motion())
            self.assertEqual(effective_duration(300), 300)

            # SmoothProgressBar 逻辑值即时更新，支持视觉平滑插值
            bar = SmoothProgressBar(fill_color="#6366f1")
            bar.setRange(0, 100)
            bar.setValue(65)
            self.assertEqual(bar.value(), 65)

            # SoftPrimaryButton 悬停上浮与按压缩放状态可驱动且正常绘制
            btn = SoftPrimaryButton("执行")
            btn.resize(180, 44)
            btn._on_hover_changed(1.0)
            btn._on_press_changed(1.0)
            self.assertFalse(btn.grab().isNull())

            # SoftIconChip 悬停态边框平滑切换至 Detection Blue (#267dff)
            chip = SoftIconChip("✦", variant="indigo", size=36)
            chip._on_hover_t(1.0)
            self.assertIn("#267dff", chip.styleSheet().lower())

            # SoftInputFocusAnimator 聚焦切换为 Detection Blue 1.5px 外环
            window = QtWorkbench()
            window.show()
            self.app.processEvents()
            anim = SoftInputFocusAnimator(window.intent_edit)
            anim._apply(1.0)
            self.assertIn("rgba(38, 125, 255", window.intent_edit.styleSheet())
            anim._apply(0.0)
            self.assertEqual(window.intent_edit.styleSheet(), "")

            # 横幅展开/收起、结果淡入、状态胶囊脉冲均正常运行
            b_anim = animate_banner_visible(window.result_stale_banner, True, duration=20)
            self.assertFalse(window.result_stale_banner.isHidden())
            self.assertIsNotNone(b_anim)
            f_anim = fade_in_widget(window.result_view, duration=20)
            self.assertIsNotNone(f_anim)
            p_anim = pulse_status_pill(window.status_label, duration=20)
            self.assertIsNotNone(p_anim)

            # 减弱动效开关生效并同步到 SettingsDialog
            sd = SettingsDialog(window)
            sd.reduced_motion.setChecked(True)
            cfg = sd.apply_to_env()
            self.assertTrue(cfg["reduced_motion"])
            self.assertTrue(is_reduced_motion())
            self.assertEqual(effective_duration(300), 0)
            self.assertIsNone(fade_in_widget(window.result_view, duration=300))
            self.assertIsNone(pulse_status_pill(window.status_label, duration=300))
            sd.close()
            window.close()
        finally:
            if orig_rm is None:
                os.environ.pop("WORKBENCH_REDUCED_MOTION", None)
            else:
                os.environ["WORKBENCH_REDUCED_MOTION"] = orig_rm

    def test_vector_icons_step_buttons_status_pill_and_empty_states(self):
        from src.ui import (
            EmptyStateCard,
            SoftStepButton,
            SoftUIStyle,
            StatusPillLabel,
            resolve_icon_name,
            vector_icon,
            vector_pixmap,
        )

        # 矢量图标引擎覆盖旧 Unicode 映射与直接名称，输出非空 HiDPI 位图
        self.assertEqual(resolve_icon_name("⚙"), "settings")
        self.assertEqual(resolve_icon_name("✦"), "sparkles")
        self.assertEqual(resolve_icon_name("table"), "table")
        for name in ("sparkles", "workflow", "database", "sliders", "table", "settings", "expand", "maximize", "upload"):
            pm = vector_pixmap(name, "#6366f1", 16)
            self.assertFalse(pm.isNull())
            self.assertFalse(vector_icon(name, "#475569", size=14).isNull())

        window = QtWorkbench()
        window.resize(1360, 820)
        window.show()
        self.app.processEvents()
        self.assertIsInstance(QApplication.instance().style(), SoftUIStyle)
        self.assertIsInstance(window.status_label, StatusPillLabel)
        self.assertIsInstance(window._step_buttons[0], SoftStepButton)
        self.assertIsInstance(window.preview_empty_card, EmptyStateCard)
        self.assertIsInstance(window.result_empty_card, EmptyStateCard)

        # 未加载数据与未生成结果时展示空状态页
        self.assertEqual(window.preview_stack.currentIndex(), 0)
        self.assertEqual(window.result_stack.currentIndex(), 0)

        # 加载数据后自动切换到数据预览表格；展示结果后自动切换到结果浏览器
        df = pd.DataFrame({"机台": ["M1", "M2"], "温度": [175.0, 180.0], "厚度": [10.1, 10.6]})
        window.df = df
        window.scope_df = df.copy()
        window.update_scope_view()
        self.assertEqual(window.preview_stack.currentIndex(), 1)

        window.analysis_finished(
            {
                "method": "描述性统计",
                "engine": "Python",
                "input": {"n": 2, "row_filters": []},
                "duration_sec": 0.01,
                "metrics": {"均值": 10.35, "标准差": 0.35},
                "tables": [],
                "conclusion": "测试结论",
                "interpretation": {"provider": "rules", "summary": "摘要", "highlights": [], "advice": []},
                "charts": [],
                "run_dir": str(Path.cwd()),
            }
        )
        self.assertEqual(window.result_stack.currentIndex(), 1)
        window._clear_current_result()
        self.assertEqual(window.result_stack.currentIndex(), 0)
        window.close()

    def test_p0_p1_kpi_filtering_multi_chart_gallery_copy_summary_and_collapsible_spec(self):
        from PySide6.QtGui import QImage
        from src.ui import ChartViewerDialog, DropOverlay, ScopeDialog, render_analysis_html

        # 1. KPI 卡片自动跳过回归方程等长表达式，并在窄视口按 2 列折行
        long_res = {
            "method": "回归分析",
            "engine": "Python",
            "input": {"n": 25, "row_filters": []},
            "duration_sec": 0.12,
            "metrics": {
                "样本量": 25,
                "回归方程": "厚度 = -14.75923077 + 0.1456789 * 温度",
                "R²": 0.969357,
                "调整 R²": 0.968024,
                "模型 P 值": 6.537e-19,
            },
            "tables": [],
            "conclusion": "温度与厚度呈极显著正相关。",
            "interpretation": {"provider": "rules", "summary": "线性拟合优度极高", "highlights": [], "advice": []},
            "charts": [],
        }
        narrow_html = render_analysis_html(long_res, viewport_width=460)
        self.assertIn('width="50%"', narrow_html)
        self.assertIn("&lt;0.001", narrow_html)
        # 回归方程仍完整保留在下方明细表中，不会出现在 KPI 卡 50% 格内
        kpi_part, _sep, table_part = narrow_html.partition('<table class="data"')
        self.assertNotIn("回归方程", kpi_part)
        self.assertIn("回归方程", table_part)

        # 2. ChartViewerDialog 多图画廊翻页
        with tempfile.TemporaryDirectory() as tmp:
            p1 = Path(tmp) / "fit.png"
            p2 = Path(tmp) / "residual.png"
            for p, col in ((p1, 0xFF6366F1), (p2, 0xFF10B981)):
                img = QImage(200, 120, QImage.Format.Format_ARGB32)
                img.fill(col)
                self.assertTrue(img.save(str(p)))
            viewer = ChartViewerDialog(p1, chart_paths=[p1, p2], current_index=0)
            self.assertEqual(viewer.page_label.text(), "1 / 2")
            self.assertFalse(viewer.prev_btn.isEnabled())
            self.assertTrue(viewer.next_btn.isEnabled())
            self.assertTrue(viewer.show_next_chart())
            self.assertEqual(viewer.page_label.text(), "2 / 2")
            self.assertEqual(viewer.chart_path, p2)
            self.assertTrue(viewer.show_prev_chart())
            self.assertEqual(viewer.chart_path, p1)
            viewer.close()

        # 3. ScopeDialog 0 条件空态与新增/清除切换
        df = pd.DataFrame({"机台": ["M1", "M2", "M1"], "温度": [170.0, 180.0, 175.0], "厚度": [10.0, 11.2, 10.5]})
        sd = ScopeDialog(df, [])
        self.assertFalse(sd.empty_rules_card.isHidden())
        sd.add_row()
        self.assertTrue(sd.empty_rules_card.isHidden())
        sd.clear_rows()
        self.assertFalse(sd.empty_rules_card.isHidden())
        sd.close()

        # 4. 可折叠规格区、一键批量勾选、复制结论与拖放蒙层
        window = QtWorkbench()
        window.resize(1060, 660)
        window.show()
        self.app.processEvents()
        self.assertIsInstance(window.drop_overlay, DropOverlay)
        window.drop_overlay.show_for_file("demo.xlsx")
        self.assertTrue(window.drop_overlay.isVisible())
        window.drop_overlay.hide()

        self.assertFalse(window.spec_wrap.isVisible())
        window.df = df
        window.scope_df = df.copy()
        window.update_scope_view()
        window.spec_lsl.setText("9.5")
        self.assertTrue(window.spec_wrap.isVisible())

        window._batch_toggle_plan("charts", "none")
        _, charts_none = window._selected_plan_items()
        self.assertEqual(len(charts_none), 0)
        window._batch_toggle_plan("charts", "all")
        _, charts_all = window._selected_plan_items()
        self.assertEqual(len(charts_all), len(window.plan_chart_checks))
        window._batch_toggle_plan("charts", "recommended")

        window.analysis_finished(long_res)
        self.assertTrue(window.copy_summary_btn.isEnabled())
        self.assertTrue(window.copy_result_summary())
        clip_text = QApplication.clipboard().text()
        self.assertIn("回归分析", clip_text)
        self.assertIn("极显著正相关", clip_text)
        window.close()

    def test_p2_table_tsv_copy_column_profile_dialog_and_dark_mode_persistence(self):
        from PySide6.QtCore import QItemSelection, QItemSelectionModel, QSettings
        from src.ui import (
            ColumnProfileDialog,
            CopyableTableView,
            get_theme_mode,
            is_dark_theme,
            render_analysis_html,
            set_theme_mode,
        )

        orig_theme = get_theme_mode()
        try:
            set_theme_mode("light")
            with tempfile.TemporaryDirectory() as tmp:
                ini_path = Path(tmp) / "theme_prefs.ini"
                s1 = QSettings(str(ini_path), QSettings.Format.IniFormat)
                w1 = QtWorkbench(settings=s1)
                df = pd.DataFrame(
                    {
                        "机台": ["M1", "M1", "M2", "M2", "M3", "M3"],
                        "温度": [170.0, 172.5, 175.0, 178.0, 181.5, 185.0],
                        "厚度": [10.1, 10.3, 10.6, 10.9, 11.2, 11.5],
                    }
                )
                w1.df = df
                w1.scope_df = df.copy()
                w1.update_scope_view()

                # 1. CopyableTableView 选区 TSV 复制（支持不含表头 & 含表头）
                self.assertIsInstance(w1.table, CopyableTableView)
                sel = QItemSelection(w1.table_model.index(0, 0), w1.table_model.index(1, 2))
                w1.table.selectionModel().select(sel, QItemSelectionModel.SelectionFlag.ClearAndSelect)
                self.assertTrue(w1.table.copy_selection_to_clipboard(include_headers=False))
                tsv_body = QApplication.clipboard().text()
                self.assertEqual(tsv_body.splitlines()[0], "M1\t170\t10.1")
                self.assertIn("已复制 2 行 × 3 列", w1.status_label.text())

                self.assertTrue(w1.table.copy_selection_to_clipboard(include_headers=True))
                tsv_with_hdr = QApplication.clipboard().text().splitlines()
                self.assertEqual(tsv_with_hdr[0], "机台\t温度\t厚度")
                self.assertEqual(tsv_with_hdr[2], "M1\t172.5\t10.3")

                # 2. 双击列头单列体检卡片（数值列 + 分类列 + 快捷指定角色 + 摘要复制）
                num_dlg = w1.open_column_profile(2, exec_dialog=False)
                self.assertIsInstance(num_dlg, ColumnProfileDialog)
                self.assertFalse(num_dlg.grab().isNull())
                self.assertTrue(num_dlg.copy_summary())
                self.assertIn("厚度", QApplication.clipboard().text())
                num_dlg._assign("target")
                self.assertEqual(w1.explore_target_combo.currentData(), 2)
                num_dlg.close()

                cat_dlg = w1.open_column_profile(0, exec_dialog=False)
                self.assertIsInstance(cat_dlg, ColumnProfileDialog)
                self.assertFalse(cat_dlg.grab().isNull())
                cat_dlg._assign("group")
                self.assertEqual(w1.explore_group_combo.currentData(), 0)
                cat_dlg.close()

                # 3. 暗夜线场（Night Field）实时切换、HTML 深色适配与 QSettings 持久化
                self.assertFalse(is_dark_theme())
                self.assertEqual(w1.toggle_theme(), "dark")
                self.assertTrue(is_dark_theme())
                self.assertIn("#111212", w1.styleSheet().lower())

                dark_html = render_analysis_html(
                    {
                        "method": "正态性检验",
                        "engine": "Python",
                        "input": {"n": 6, "row_filters": []},
                        "duration_sec": 0.02,
                        "metrics": {"均值": 10.77, "标准差": 0.54},
                        "tables": [],
                        "conclusion": "数据近似正态",
                        "interpretation": {"provider": "rules", "summary": "分布平稳", "highlights": [], "advice": []},
                        "charts": [],
                    }
                )
                self.assertIn("#191b19", dark_html.lower())
                w1.close()

                # 恢复浅色后再从持久化 QSettings 构造新窗口，应自动恢复为深色主题
                set_theme_mode("light")
                s2 = QSettings(str(ini_path), QSettings.Format.IniFormat)
                w2 = QtWorkbench(settings=s2)
                self.assertEqual(get_theme_mode(), "dark")
                self.assertTrue(is_dark_theme())
                w2.close()
        finally:
            set_theme_mode(orig_theme)

    def test_inf_sanitization_column_profile_and_rank_deficient_regression_no_warnings(self):
        import warnings
        import numpy as np
        from src import explorer
        from src.ui import ColumnProfileDialog

        df = pd.DataFrame(
            {
                "全空": [np.nan] * 10,
                "含无穷": [1.0, 2.0, np.inf, -np.inf, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0],
                "共线副本": [2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0, 20.0],
                "响应Y": [3.1, 5.0, 7.2, 9.1, 11.2, 13.0, 15.1, 17.3, 19.0, 21.2],
            }
        )
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            window = QtWorkbench()
            window.df = df
            window.scope_df = df.copy()
            window.update_scope_view()

            # 含 ±inf 与全空列打开单列体检均不崩溃，且不产生 RuntimeWarning
            for col_i in (0, 1):
                dlg = window.open_column_profile(col_i, exec_dialog=False)
                self.assertIsInstance(dlg, ColumnProfileDialog)
                self.assertFalse(dlg.grab().isNull())
                dlg.close()

            with tempfile.TemporaryDirectory() as tmp:
                # 含 ±inf 列的单变量分析与独立图表均安全剔除无穷值（使用纯 Python 引擎避免拉起 Minitab COM）
                orig_engine = os.environ.get("WORKBENCH_ENGINE_MODE")
                os.environ["WORKBENCH_ENGINE_MODE"] = "python"
                try:
                    norm_res = core.run_analysis(
                        file="inf.csv", sheet="CSV", columns=[1], method="正态性检验",
                        out_root=tmp, dataframe=df,
                    )
                finally:
                    if orig_engine is None:
                        os.environ.pop("WORKBENCH_ENGINE_MODE", None)
                    else:
                        os.environ["WORKBENCH_ENGINE_MODE"] = orig_engine
                self.assertEqual(norm_res["input"]["n"], 8)

                chart_out = explorer.render_standalone_chart(df, {"id": "histogram_fit", "config": {"target": 1}}, tmp)
                self.assertIsNotNone(chart_out)

                # 完全共线（秩亏）多元回归应显式给出共线性诊断且不抛出 SingularMatrixWarning
                mr_res = core.run_analysis(
                    file="inf.csv", sheet="CSV", columns=[1, 2, 3], method="多元线性回归",
                    out_root=tmp, dataframe=df,
                )
                self.assertIn("共线性诊断", mr_res["metrics"])
                self.assertIn("完全线性相关", mr_res["conclusion"])
            window.close()

        bad_warnings = [w for w in caught if w.category.__name__ in {"RuntimeWarning", "SingularMatrixWarning"}]
        self.assertEqual(bad_warnings, [])

    def test_quantized_line_field_design_spec_compliance(self):
        """验证 StyleKit「量化线场」(quantized-line-field) 完整视觉与动效规范。"""
        from src.ui import (
            QUANTIZED_LIGHT_TOKENS,
            QUANTIZED_LINE_WIDTHS,
            QuantizedLineFieldWidget,
            build_stylesheet,
            get_theme_mode,
            set_theme_mode,
        )

        orig_rm = os.environ.get("WORKBENCH_REDUCED_MOTION")
        orig_theme = get_theme_mode()
        try:
            set_theme_mode("light")
            os.environ["WORKBENCH_REDUCED_MOTION"] = "0"

            # 1. 七色规范令牌完整性与几何圆角约束
            qss_light = build_stylesheet("light").lower()
            for token_hex in ("#fafaf8", "#202220", "#eeeeeb", "#2152e7", "#267dff", "#ec353e"):
                self.assertIn(token_hex, qss_light)
            self.assertEqual(QUANTIZED_LIGHT_TOKENS["night_field"], "#111212")
            self.assertIn("border-radius: 17px", qss_light)
            self.assertIn("border-radius: 12px", qss_light)
            # Detection Blue (#267dff) 严格仅用于细线/边框，绝不作为背景填充
            self.assertNotIn("background-color: #267dff", qss_light)
            self.assertNotIn("background: #267dff", qss_light)

            # 2. QuantizedLineFieldWidget 严格限定四档线宽 {1, 2, 3, 4}，悬停弹簧脉冲与减弱动效规则
            for surf in ("pale", "blue", "night"):
                field = QuantizedLineFieldWidget(surface=surf, pattern="wave", columns=14, rows=2)
                field.resize(260, 64)
                pix = field.grab()
                self.assertFalse(pix.isNull())
                self.assertTrue(field.last_widths_used)
                self.assertTrue(field.last_widths_used.issubset(set(QUANTIZED_LINE_WIDTHS)))
                field.trigger_spring_impulse()
                field._spring_t = 0.08
                field._tick()
                self.assertGreater(abs(field.spring_offset), 0.1)
                field.close()

            # 减弱动效模式下相位与弹簧脉冲严格静止
            os.environ["WORKBENCH_REDUCED_MOTION"] = "1"
            static_field = QuantizedLineFieldWidget(surface="blue", pattern="brand", columns=7, rows=2)
            static_field.resize(40, 40)
            phase_before = static_field._phase
            static_field.trigger_spring_impulse()
            static_field._tick()
            self.assertEqual(static_field._phase, phase_before)
            self.assertEqual(static_field.spring_offset, 0.0)
            static_field.close()

            # 3. 主窗口三场区区分（Studio Nav 蓝场 + 侧栏/预览淡场 + 结果暗夜场）、统一应用图标与底部坐标注脚
            window = QtWorkbench()
            self.assertFalse(window.windowIcon().isNull())
            icon_img = window.windowIcon().pixmap(32, 32).toImage()
            self.assertEqual(icon_img.pixelColor(4, 16).name().lower(), "#2152e7")
            dlg = DesignDialog(window)
            self.assertFalse(dlg.windowIcon().isNull())
            dlg.close()
            self.assertEqual(window.brand_field.surface, "blue")
            self.assertFalse(window.brand_field.drift_enabled)
            self.assertFalse(window.brand_field.hover_spring)
            self.assertEqual(window.sidebar_field.surface, "pale")
            self.assertEqual(window.preview_empty_card.line_field.surface, "pale")
            self.assertEqual(window.result_empty_card.line_field.surface, "night")
            # 四个线场均关闭鼠标划过悬停晃动动效，且左上角品牌图标保持完全静态
            for lf in (
                window.brand_field,
                window.sidebar_field,
                window.preview_empty_card.line_field,
                window.result_empty_card.line_field,
            ):
                self.assertFalse(lf.hover_spring)
                lf.enterEvent(None)
                self.assertEqual(lf.spring_offset, 0.0)
                self.assertFalse(lf._spring_active)
            brand_phase = window.brand_field._phase
            window.brand_field._tick()
            self.assertEqual(window.brand_field._phase, brand_phase)
            self.assertIn("α=0.05", window.footer_coord_label.text())
            self.assertIn("PAPER", window.footer_coord_label.text())
            window.toggle_theme()
            self.assertIn("NIGHT", window.footer_coord_label.text())
            window.close()
        finally:
            set_theme_mode(orig_theme)
            if orig_rm is None:
                os.environ.pop("WORKBENCH_REDUCED_MOTION", None)
            else:
                os.environ["WORKBENCH_REDUCED_MOTION"] = orig_rm


if __name__ == "__main__":
    unittest.main()
