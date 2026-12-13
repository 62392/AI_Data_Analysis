# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication, QDialog
    from workbench_qt import DesignDialog, QtWorkbench, ScopeDialog
except ImportError:  # optional prototype dependency
    QApplication = None
    QDialog = None
    QtWorkbench = None
    ScopeDialog = None
    DesignDialog = None

import pandas as pd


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


if __name__ == "__main__":
    unittest.main()
