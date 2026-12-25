# -*- coding: utf-8 -*-
"""工作台 PySide6 全局主题样式表。"""
from __future__ import annotations

STYLE = """
QMainWindow { background: #F1F5F9; color: #1E293B; font-family: 'Microsoft YaHei UI'; font-size: 9.5pt; }
QWidget { color: #1E293B; font-family: 'Microsoft YaHei UI'; font-size: 9.5pt; }
QWidget#appRoot { background: #F1F5F9; }
QFrame#header { background: #14263D; border-radius: 10px; }
QFrame#sidebar { background: #FFFFFF; border: 1px solid #D8E1EC; border-radius: 10px; }
QLabel#sideTitle { color: #19344F; font-size: 11pt; font-weight: 700; padding: 2px 4px 6px 4px; }
QLabel#sectionSubTitle { color: #19344F; font-size: 9.2pt; font-weight: 700; margin-top: 6px; }
QTabWidget::pane { border: 1px solid #D8E1EC; border-radius: 8px; background: #FFFFFF; top: -1px; }
QTabBar::tab { background: #E8EEF5; color: #31465B; padding: 6px 14px; border-top-left-radius: 7px; border-top-right-radius: 7px; margin-right: 4px; font-weight: 600; }
QTabBar::tab:selected { background: #0F766E; color: #FFFFFF; }
QScrollArea { background: #FFFFFF; }
QWidget#scrollCanvas { background: #FFFFFF; }
QLabel#sideInfo { color: #1E4E5F; background: #EAF4F3; border: 1px solid #CFE6E2; border-radius: 7px; padding: 7px 9px; font-size: 9pt; }
QLabel#stepStatus { color: #475D73; background: #F6F9FC; border: 1px solid #E2E9F0; border-radius: 7px; padding: 8px 9px; font-size: 9pt; }
QLabel#validationHint { color: #8A5A14; background: #FFF8E8; border: 1px solid #F2DFB1; border-radius: 6px; padding: 6px 9px; font-size: 9pt; }
QLabel#validationHint[validationState="ready"] { color: #176B62; background: #EAF6F3; border-color: #C8E7DE; }
QFrame#warningBanner { background: #FFF7ED; border: 1px solid #FDBA74; border-radius: 7px; }
QLabel#warningText { color: #9A3412; font-size: 9pt; font-weight: 600; }
QFrame#staleBanner { background: #FEFCE8; border: 1px solid #FDE047; border-radius: 7px; }
QLabel#staleText { color: #854D0E; font-size: 9pt; font-weight: 600; }
QFrame#sharedOptionsBar { background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 7px; }
QLabel#engineBadge { color: #0F625C; background: #E6F4F1; border: 1px solid #C5E4DE; border-radius: 5px; padding: 2px 7px; font-size: 8.6pt; font-weight: 600; }
QLabel#appTitle { background: transparent; color: #F8FAFC; font-size: 15.5pt; font-weight: 700; }
QLabel#appSubtitle { background: transparent; color: #B9C9DB; font-size: 9pt; }
QLabel#headerStatus { color: #E2EEF9; background: #203852; border: 1px solid #35516C; border-radius: 7px; padding: 6px 11px; font-size: 9pt; }
QPushButton#headerActionButton { background: #203852; color: #E2EEF9; border: 1px solid #3B5978; border-radius: 7px; padding: 6px 12px; font-size: 9pt; font-weight: 600; }
QPushButton#headerActionButton:hover { background: #2A4868; border-color: #54799E; }
QPushButton#headerActionButton:pressed { background: #1B3046; }
QLabel#muted { color: #64748B; font-size: 9pt; }
QGroupBox { background: #FFFFFF; border: 1px solid #D8E1EC; border-radius: 10px; margin-top: 10px; padding-top: 10px; font-weight: 700; color: #19344F; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; }
QLineEdit, QComboBox, QSpinBox { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; padding: 3px 8px; min-height: 24px; selection-background-color: #CDEFE8; }
QLineEdit#searchInput { background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px; padding: 2px 8px; min-height: 24px; font-size: 9pt; }
QLineEdit#searchInput:focus { background: #FFFFFF; border: 2px solid #2B9B91; }
QListWidget { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; padding: 3px; selection-background-color: #CDEFE8; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QListWidget:focus { border: 2px solid #2B9B91; }
QComboBox::drop-down { border: 0; width: 22px; }
QPushButton { background: #E8EEF5; color: #20364D; border: 1px solid #D4DEE9; border-radius: 6px; padding: 6px 11px; min-height: 18px; }
QPushButton:hover { background: #DCE6F1; }
QPushButton:pressed { background: #C8D8E7; padding-top: 7px; padding-bottom: 5px; }
QPushButton:focus { border: 2px solid #2B9B91; }
QPushButton:disabled { color: #93A1B0; background: #EDF1F5; }
QPushButton#sidebarToggleBtn { background: transparent; color: #53697D; border: 1px solid transparent; border-radius: 5px; padding: 2px 6px; min-height: 20px; font-size: 9pt; }
QPushButton#sidebarToggleBtn:hover { background: #EEF4F9; border-color: #D8E1EC; color: #19344F; }
QPushButton#stepButton { text-align: left; background: transparent; border: 1px solid transparent; color: #53697D; padding: 8px 9px; }
QPushButton#stepButton[compact="true"] { text-align: center; padding: 6px 2px; font-weight: 700; }
QPushButton#stepButton:hover { background: #F1F6FA; border-color: #E1E8EF; }
QPushButton#stepButton:checked { background: #E9F5F3; border-color: #C7E5E0; color: #0F625C; font-weight: 700; }
QPushButton#stepButton[stepState="complete"] { color: #0F766E; }
QPushButton#stepButton[stepState="upcoming"] { color: #8291A1; }
QPushButton#stepButton:pressed { background: #D8EAE7; }
QProgressBar#sideProgress { background: #E8EEF5; border: 0; border-radius: 5px; max-width: 10px; min-width: 10px; min-height: 196px; max-height: 196px; }
QProgressBar#sideProgress::chunk { background: #0F766E; border-radius: 5px; }
QProgressBar { background: #E8EEF5; border: 0; border-radius: 4px; min-height: 7px; max-height: 7px; }
QProgressBar::chunk { background: #0F766E; border-radius: 4px; }
QPushButton#primaryButton { background: #0F766E; color: white; border: 0; font-weight: 700; padding: 9px 14px; }
QPushButton#primaryButton:hover { background: #0B5D57; }
QPushButton#secondaryButton { background: #FFFFFF; }
QPushButton#cancelTaskButton { background: #FFF5F5; color: #B42318; border: 1px solid #F4C7C3; padding: 3px 11px; min-height: 20px; font-size: 9pt; }
QPushButton#cancelTaskButton:hover { background: #FEE4E2; border-color: #E8A39C; }
QPushButton#cancelTaskButton:disabled { color: #C9928C; background: #FBF1F0; }
QPushButton#miniButton { background: #FFFFFF; padding: 3px 9px; min-height: 22px; font-size: 9pt; border-radius: 5px; }
QPushButton#miniButton:hover { background: #F1F6FA; border-color: #B7C7D8; }
QPushButton#miniButton:checked { background: #E6F4F1; color: #0F625C; border-color: #9ED5CB; font-weight: 700; }
QPushButton#miniAccentButton { background: #0F766E; color: #FFFFFF; border: 0; font-weight: 700; padding: 4px 11px; min-height: 22px; font-size: 9pt; border-radius: 5px; }
QPushButton#miniAccentButton:hover { background: #0B5D57; }
QTableView { background: #FFFFFF; alternate-background-color: #F7FAFD; border: 1px solid #D8E1EC; border-radius: 6px; gridline-color: #E8EEF4; selection-background-color: #CDEFE8; selection-color: #123B37; font-size: 9pt; }
QListWidget::item { padding: 5px 6px; border-radius: 4px; }
QListWidget::item:selected { background: #DDF1EE; color: #123B37; font-weight: 600; }
QCheckBox { spacing: 7px; font-size: 9.2pt; }
QCheckBox::indicator { width: 16px; height: 16px; }
QCheckBox::indicator:checked { background: #0F766E; border: 1px solid #0F766E; border-radius: 4px; }
QCheckBox::indicator:unchecked { background: #FFFFFF; border: 1px solid #A9B7C5; border-radius: 4px; }
QHeaderView::section { background: #EAF0F6; color: #31465B; padding: 6px 8px; border: 0; border-right: 1px solid #D8E1EC; font-weight: 700; font-size: 9pt; }
QTextBrowser { background: #FCFDFE; border: 1px solid #E2E8F0; border-radius: 6px; padding: 10px 12px; }
QSplitter::handle { background: #E3EAF2; width: 5px; height: 5px; }
QScrollBar:vertical { background: #F1F5F9; width: 9px; margin: 0; border-radius: 4px; }
QScrollBar::handle:vertical { background: #CBD5E1; min-height: 28px; border-radius: 4px; }
QScrollBar::handle:vertical:hover { background: #94A3B8; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: #F1F5F9; height: 9px; margin: 0; border-radius: 4px; }
QScrollBar::handle:horizontal { background: #CBD5E1; min-width: 28px; border-radius: 4px; }
QScrollBar::handle:horizontal:hover { background: #94A3B8; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
"""
