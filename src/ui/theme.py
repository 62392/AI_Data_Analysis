# -*- coding: utf-8 -*-
"""工作台 PySide6 全局主题样式表 — StyleKit「柔和界面风」(soft-ui) 浅色 / 深色双主题系统。"""
from __future__ import annotations

import os

SOFT_UI_TOKENS: dict[str, str] = {
    "mode": "light",
    "indigo": "#6366f1",
    "indigo_hover": "#4f46e5",
    "indigo_pressed": "#4338ca",
    "indigo_tint": "#eef2ff",
    "indigo_tint_hover": "#e0e7ff",
    "indigo_border": "#c7d2fe",
    "indigo_border_hover": "#a5b4fc",
    "indigo_text": "#4338ca",
    "indigo_text_strong": "#3730a3",
    "mist": "#f1f5f9",
    "surface_subtle": "#f8fafc",
    "surface_hover": "#eef3f9",
    "cloud": "#ffffff",
    "card_border": "#e6ecf4",
    "hairline": "#e2e8f0",
    "hairline_strong": "#dbe3ee",
    "hairline_soft": "#eaeff6",
    "input_bg": "#f4f7fb",
    "input_disabled": "#f1f5f9",
    "btn_bg": "#f4f7fb",
    "btn_disabled": "#cbd5e1",
    "blossom": "#ec4899",
    "blossom_tint": "#fdf2f8",
    "blossom_tint_hover": "#fce7f3",
    "blossom_border": "#fbcfe8",
    "blossom_text": "#be185d",
    "mint": "#10b981",
    "mint_tint": "#ecfdf5",
    "mint_border": "#bbf7d0",
    "mint_text": "#065f46",
    "mint_text_bright": "#047857",
    "amber": "#f59e0b",
    "amber_tint": "#fffbeb",
    "amber_border": "#fde68a",
    "amber_text": "#92400e",
    "amber_hint": "#b45309",
    "text": "#0f172a",
    "text_secondary": "#334155",
    "text_body": "#1e293b",
    "muted": "#64748b",
    "muted_soft": "#94a3b8",
    "scroll_handle": "#cbd5e1",
    "scroll_hover": "#94a3b8",
    "tab_hover_bg": "rgba(255, 255, 255, 0.75)",
    "step_hover_bg": "rgba(255, 255, 255, 0.80)",
    "focus_ring": "rgba(99, 102, 241, 0.72)",
    "focus_ring_soft": "rgba(99, 102, 241, 0.55)",
    "splitter_hover": "rgba(99, 102, 241, 0.45)",
    "selection_bg": "#eef2ff",
    "selection_fg": "#3730a3",
    "table_alt": "#f8fafc",
    "table_hover": "#f1f5f9",
    "table_grid": "#f1f5f9",
    "progress_track": "#e8eef5",
    "side_progress_track": "#e2e8f0",
    "dashed_border": "#cbd5e1",
}

DARK_UI_TOKENS: dict[str, str] = {
    "mode": "dark",
    "indigo": "#6366f1",
    "indigo_hover": "#818cf8",
    "indigo_pressed": "#4f46e5",
    "indigo_tint": "#242c54",
    "indigo_tint_hover": "#2d3768",
    "indigo_border": "#3f4b86",
    "indigo_border_hover": "#6366f1",
    "indigo_text": "#a5b4fc",
    "indigo_text_strong": "#c7d2fe",
    "mist": "#0f172a",
    "surface_subtle": "#162033",
    "surface_hover": "#26344c",
    "cloud": "#1e293b",
    "card_border": "#31415a",
    "hairline": "#334155",
    "hairline_strong": "#3b4c68",
    "hairline_soft": "#263449",
    "input_bg": "#111a2c",
    "input_disabled": "#162033",
    "btn_bg": "#243249",
    "btn_disabled": "#334155",
    "blossom": "#f472b6",
    "blossom_tint": "#3b1b30",
    "blossom_tint_hover": "#4c223d",
    "blossom_border": "#6e2e54",
    "blossom_text": "#f9a8d4",
    "mint": "#10b981",
    "mint_tint": "#11322a",
    "mint_border": "#1f5a4b",
    "mint_text": "#6ee7b7",
    "mint_text_bright": "#34d399",
    "amber": "#f59e0b",
    "amber_tint": "#332610",
    "amber_border": "#61481c",
    "amber_text": "#fcd34d",
    "amber_hint": "#fbbf24",
    "text": "#f1f5f9",
    "text_secondary": "#cbd5e1",
    "text_body": "#e2e8f0",
    "muted": "#94a3b8",
    "muted_soft": "#64748b",
    "scroll_handle": "#475569",
    "scroll_hover": "#64748b",
    "tab_hover_bg": "rgba(51, 65, 85, 0.72)",
    "step_hover_bg": "rgba(30, 41, 59, 0.85)",
    "focus_ring": "rgba(129, 140, 248, 0.85)",
    "focus_ring_soft": "rgba(129, 140, 248, 0.65)",
    "splitter_hover": "rgba(129, 140, 248, 0.55)",
    "selection_bg": "#283363",
    "selection_fg": "#e0e7ff",
    "table_alt": "#182336",
    "table_hover": "#25344d",
    "table_grid": "#263449",
    "progress_track": "#263449",
    "side_progress_track": "#2b3a52",
    "dashed_border": "#475569",
}

_CURRENT_THEME_MODE: str | None = None


def get_theme_mode() -> str:
    """获取当前工作台主题模式（light / dark）。"""
    global _CURRENT_THEME_MODE
    if _CURRENT_THEME_MODE in {"light", "dark"}:
        return _CURRENT_THEME_MODE
    env_val = os.environ.get("WORKBENCH_THEME", "light").strip().lower()
    return "dark" if env_val == "dark" else "light"


def set_theme_mode(mode: str) -> str:
    """切换全局主题模式并同步至 WORKBENCH_THEME 环境变量。"""
    global _CURRENT_THEME_MODE
    normalized = "dark" if str(mode or "").strip().lower() == "dark" else "light"
    _CURRENT_THEME_MODE = normalized
    os.environ["WORKBENCH_THEME"] = normalized
    return normalized


def is_dark_theme(mode: str | None = None) -> bool:
    target = mode if mode in {"light", "dark"} else get_theme_mode()
    return target == "dark"


def theme_tokens(mode: str | None = None) -> dict[str, str]:
    return DARK_UI_TOKENS if is_dark_theme(mode) else SOFT_UI_TOKENS


def build_stylesheet(mode: str | None = None) -> str:
    """按指定主题（light / dark）生成完整的 Soft UI Qt 样式表。"""
    t = theme_tokens(mode)
    return f"""
QMainWindow {{
    background-color: {t["mist"]};
    color: {t["text"]};
    font-family: 'Microsoft YaHei UI', 'Segoe UI';
    font-size: 9.4pt;
}}
QDialog {{
    background-color: {t["mist"]};
    color: {t["text"]};
    font-family: 'Microsoft YaHei UI', 'Segoe UI';
    font-size: 9.4pt;
}}
QWidget {{
    color: {t["text"]};
    font-family: 'Microsoft YaHei UI', 'Segoe UI';
    font-size: 9.4pt;
}}
QWidget#appRoot {{
    background-color: {t["mist"]};
}}
QWidget#cardShell {{
    background-color: transparent;
}}

/* 顶部透明标题栏 & 左侧透明导航栏 */
QFrame#header {{
    background-color: transparent;
    border: none;
}}
QFrame#sidebar {{
    background-color: transparent;
    border: none;
}}

/* 一体化主卡片 */
QFrame#workspaceCard,
QFrame#softCard {{
    background-color: {t["cloud"]};
    border: 1px solid {t["card_border"]};
    border-radius: 22px;
}}

/* 工作区内部无缝区块 */
QFrame#sourceRibbon {{
    background-color: {t["surface_subtle"]};
    border: none;
    border-top-left-radius: 21px;
    border-top-right-radius: 21px;
    border-bottom: 1px solid {t["hairline_soft"]};
}}
QFrame#workspacePane {{
    background-color: transparent;
    border: none;
}}

/* Typography */
QLabel#appTitle {{
    background: transparent;
    color: {t["text"]};
    font-size: 14pt;
    font-weight: 700;
}}
QLabel#appSubtitle {{
    background: transparent;
    color: {t["muted"]};
    font-size: 8.6pt;
    font-weight: 400;
}}
QLabel#cardTitle,
QLabel#sideTitle {{
    background: transparent;
    color: {t["text"]};
    font-size: 10.4pt;
    font-weight: 700;
    padding: 0;
}}
QLabel#sectionSubTitle {{
    background: transparent;
    color: {t["text_secondary"]};
    font-size: 9pt;
    font-weight: 600;
    margin-top: 6px;
}}
QLabel#microCaption {{
    background: transparent;
    color: {t["muted_soft"]};
    font-size: 8pt;
    font-weight: 600;
}}
QLabel#muted {{
    background: transparent;
    color: {t["muted"]};
    font-size: 8.7pt;
}}
QLabel#fieldLabel {{
    background: transparent;
    color: {t["text_secondary"]};
    font-size: 8.7pt;
    font-weight: 600;
}}

/* Header Status & Action Pill */
QLabel#headerStatus {{
    color: {t["indigo_text"]};
    background-color: {t["cloud"]};
    border: 1px solid {t["hairline"]};
    border-radius: 16px;
    padding: 5px 14px 5px 12px;
    min-height: 20px;
    font-size: 8.8pt;
    font-weight: 500;
}}
QPushButton#headerActionButton {{
    background-color: {t["cloud"]};
    color: {t["text_secondary"]};
    border: 1px solid {t["hairline"]};
    border-radius: 16px;
    padding: 6px 14px;
    min-height: 20px;
    font-size: 8.9pt;
    font-weight: 600;
}}
QPushButton#headerActionButton:hover {{
    background-color: {t["indigo_tint"]};
    border-color: {t["indigo_border"]};
    color: {t["indigo_text"]};
}}
QPushButton#headerActionButton:pressed {{
    background-color: {t["indigo_tint_hover"]};
    border-color: {t["indigo_border_hover"]};
    color: {t["indigo_text_strong"]};
}}
QPushButton#themeToggleButton {{
    background-color: {t["cloud"]};
    color: {t["text_secondary"]};
    border: 1px solid {t["hairline"]};
    border-radius: 16px;
    padding: 0;
    min-height: 32px;
    min-width: 32px;
}}
QPushButton#themeToggleButton:hover {{
    background-color: {t["indigo_tint"]};
    border-color: {t["indigo_border"]};
    color: {t["indigo_text"]};
}}

/* Soft Icon Chips */
QLabel#iconChip {{
    border: none;
    font-weight: 700;
}}
QLabel#iconChip[chipVariant="indigo"] {{
    background-color: {t["indigo_tint"]};
    color: {t["indigo"]};
}}
QLabel#iconChip[chipVariant="mint"] {{
    background-color: {t["mint_tint"]};
    color: {t["mint"]};
}}
QLabel#iconChip[chipVariant="amber"] {{
    background-color: {t["amber_tint"]};
    color: {t["amber"]};
}}
QLabel#iconChip[chipVariant="blossom"] {{
    background-color: {t["blossom_tint"]};
    color: {t["blossom"]};
}}

/* Segmented Control Pill Tabs */
QTabWidget::pane {{
    border: none;
    background-color: transparent;
    margin-top: 8px;
}}
QTabWidget::tab-bar {{
    alignment: left;
}}
QTabBar {{
    background-color: {t["mist"]};
    border: 1px solid {t["card_border"]};
    border-radius: 14px;
    padding: 3px;
}}
QTabBar::tab {{
    background-color: transparent;
    color: {t["muted"]};
    border: none;
    border-radius: 11px;
    padding: 5px 16px;
    min-height: 20px;
    margin: 2px;
    font-weight: 600;
    font-size: 8.9pt;
}}
QTabBar::tab:hover:!selected {{
    background-color: {t["tab_hover_bg"]};
    color: {t["text"]};
}}
QTabBar::tab:selected {{
    background-color: {t["indigo"]};
    color: #ffffff;
}}

/* Scroll Areas */
QScrollArea {{
    background-color: transparent;
    border: none;
}}
QWidget#scrollCanvas {{
    background-color: transparent;
}}

/* Semantic Banners & Status Cards */
QLabel#sideInfo {{
    color: {t["mint_text"]};
    background-color: {t["mint_tint"]};
    border: 1px solid {t["mint_border"]};
    border-radius: 12px;
    padding: 7px 12px;
    min-height: 18px;
    font-size: 8.7pt;
    font-weight: 500;
}}
QFrame#sideMetaCard {{
    background-color: {t["cloud"]};
    border: 1px solid {t["hairline"]};
    border-radius: 16px;
}}
QLabel#sideRailInfo {{
    color: {t["mint_text_bright"]};
    background-color: {t["cloud"]};
    border: 1px solid {t["hairline"]};
    border-radius: 14px;
    padding: 9px 12px;
    font-size: 8.6pt;
    font-weight: 600;
}}
QLabel#stepStatus {{
    color: {t["text_secondary"]};
    background-color: {t["cloud"]};
    border: 1px solid {t["hairline"]};
    border-radius: 14px;
    padding: 10px 12px;
    font-size: 8.6pt;
    line-height: 1.45;
}}
QLabel#planReasonBox {{
    color: {t["text_secondary"]};
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["card_border"]};
    border-radius: 12px;
    padding: 9px 12px;
    font-size: 8.6pt;
}}
QLabel#validationHint {{
    color: {t["amber_hint"]};
    background-color: {t["amber_tint"]};
    border: 1px solid {t["amber_border"]};
    border-radius: 12px;
    padding: 7px 12px;
    font-size: 8.7pt;
    font-weight: 500;
}}
QLabel#validationHint[validationState="ready"] {{
    color: {t["mint_text"]};
    background-color: {t["mint_tint"]};
    border: 1px solid {t["mint_border"]};
}}
QFrame#warningBanner {{
    background-color: {t["amber_tint"]};
    border: 1px solid {t["amber_border"]};
    border-radius: 12px;
}}
QLabel#warningText {{
    color: {t["amber_text"]};
    font-size: 8.7pt;
    font-weight: 600;
    background: transparent;
}}
QFrame#staleBanner {{
    background-color: {t["amber_tint"]};
    border: 1px solid {t["amber_border"]};
    border-radius: 12px;
}}
QLabel#staleText {{
    color: {t["amber_text"]};
    font-size: 8.7pt;
    font-weight: 600;
    background: transparent;
}}
QFrame#sharedOptionsBar {{
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["hairline_soft"]};
    border-radius: 14px;
}}
QLabel#engineBadge {{
    color: {t["indigo_text"]};
    background-color: {t["indigo_tint"]};
    border: 1px solid {t["indigo_border"]};
    border-radius: 10px;
    padding: 3px 9px;
    font-size: 8.3pt;
    font-weight: 600;
}}

/* Column Profile KPI Tile */
QFrame#profileKpiTile {{
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["hairline"]};
    border-radius: 12px;
}}
QLabel#profileKpiLabel {{
    background: transparent;
    color: {t["muted"]};
    font-size: 8pt;
    font-weight: 600;
}}
QLabel#profileKpiValue {{
    background: transparent;
    color: {t["text"]};
    font-size: 11pt;
    font-weight: 700;
}}

/* Empty State Dropzone / Placeholder Card */
QFrame#emptyStateCard {{
    background-color: {t["surface_subtle"]};
    border: 1.5px dashed {t["dashed_border"]};
    border-radius: 16px;
}}
QFrame#emptyStateCard[emptyTone="subtle"] {{
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["hairline_soft"]};
    border-radius: 16px;
}}
QLabel#emptyTitle {{
    background: transparent;
    color: {t["text"]};
    font-size: 10pt;
    font-weight: 600;
}}
QLabel#emptyDesc {{
    background: transparent;
    color: {t["muted"]};
    font-size: 8.7pt;
}}
QLabel#formatPill {{
    background-color: {t["cloud"]};
    color: {t["muted"]};
    border: 1px solid {t["hairline"]};
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 8pt;
    font-weight: 600;
}}

/* Soft Inputs */
QLineEdit,
QComboBox,
QSpinBox {{
    background-color: {t["input_bg"]};
    color: {t["text"]};
    border: 1.5px solid {t["hairline"]};
    border-radius: 12px;
    padding: 4px 12px;
    min-height: 26px;
    selection-background-color: {t["indigo_tint_hover"]};
    selection-color: {t["indigo_text_strong"]};
}}
QComboBox {{
    padding-right: 28px;
}}
QSpinBox {{
    padding-right: 24px;
}}
QFrame#sourceRibbon QComboBox,
QFrame#sourceRibbon QSpinBox {{
    background-color: {t["cloud"]};
    border: 1px solid {t["hairline_strong"]};
}}
QFrame#sourceRibbon QComboBox:hover,
QFrame#sourceRibbon QSpinBox:hover {{
    background-color: {t["cloud"]};
    border-color: {t["indigo_border_hover"]};
}}
QLineEdit#alphaInput {{
    background-color: {t["cloud"]};
    border: 1px solid {t["hairline_strong"]};
    border-radius: 9px;
    padding: 2px 8px;
    min-height: 22px;
    font-weight: 600;
}}
QLineEdit#alphaInput:hover {{
    border-color: {t["indigo_border_hover"]};
}}
QLineEdit#alphaInput:focus {{
    background-color: {t["cloud"]};
    border: 1.5px solid {t["indigo"]};
}}
QLineEdit:hover,
QComboBox:hover,
QSpinBox:hover {{
    background-color: {t["surface_hover"]};
    border-color: {t["hairline_strong"]};
}}
QLineEdit:focus,
QComboBox:focus,
QSpinBox:focus {{
    background-color: {t["cloud"]};
    border: 1.5px solid {t["focus_ring"]};
}}
QLineEdit:disabled,
QComboBox:disabled,
QSpinBox:disabled {{
    background-color: {t["input_disabled"]};
    border-color: {t["hairline_soft"]};
    color: {t["muted_soft"]};
}}
QLineEdit#searchInput {{
    background-color: {t["input_bg"]};
    border: 1px solid {t["hairline"]};
    border-radius: 11px;
    padding: 3px 12px;
    min-height: 24px;
    font-size: 8.8pt;
}}
QLineEdit#searchInput:focus {{
    background-color: {t["cloud"]};
    border: 1.5px solid {t["focus_ring"]};
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    border: none;
    background: transparent;
    width: 26px;
}}
QComboBox::down-arrow {{
    image: none;
    width: 0;
    height: 0;
}}
QComboBox QAbstractItemView {{
    background-color: {t["cloud"]};
    color: {t["text"]};
    border: 1px solid {t["hairline_strong"]};
    border-radius: 12px;
    padding: 5px;
    selection-background-color: {t["selection_bg"]};
    selection-color: {t["selection_fg"]};
    outline: none;
}}
QSpinBox::up-button,
QSpinBox::down-button {{
    border: none;
    background: transparent;
    width: 20px;
    border-radius: 5px;
}}
QSpinBox::up-button:hover,
QSpinBox::down-button:hover {{
    background-color: {t["indigo_tint"]};
}}
QSpinBox::up-arrow,
QSpinBox::down-arrow {{
    image: none;
    width: 0;
    height: 0;
}}

/* Soft ListWidget */
QListWidget {{
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["hairline"]};
    border-radius: 14px;
    padding: 5px;
    outline: none;
}}
QListWidget:focus {{
    background-color: {t["cloud"]};
    border: 1.5px solid {t["focus_ring_soft"]};
}}
QListWidget::item {{
    padding: 6px 10px;
    border-radius: 10px;
    margin-bottom: 2px;
}}
QListWidget::item:hover {{
    background-color: {t["cloud"]};
}}
QListWidget::item:selected {{
    background-color: {t["selection_bg"]};
    color: {t["selection_fg"]};
    font-weight: 600;
}}

/* Soft Buttons */
QPushButton {{
    background-color: {t["btn_bg"]};
    color: {t["text_secondary"]};
    border: 1px solid {t["hairline"]};
    border-radius: 12px;
    padding: 6px 13px;
    min-height: 20px;
    font-weight: 500;
}}
QPushButton::menu-indicator {{
    subcontrol-origin: padding;
    subcontrol-position: right center;
    right: 8px;
    width: 10px;
    height: 10px;
}}
QFrame#sourceRibbon QPushButton {{
    background-color: {t["cloud"]};
    border: 1px solid {t["hairline_strong"]};
    color: {t["text_secondary"]};
    padding: 5px 10px;
}}
QFrame#sourceRibbon QPushButton:hover {{
    background-color: {t["indigo_tint"]};
    border-color: {t["indigo_border"]};
    color: {t["indigo_text"]};
}}
QFrame#sourceRibbon QPushButton:pressed {{
    background-color: {t["indigo_tint_hover"]};
    border-color: {t["indigo_border_hover"]};
}}
QFrame#sourceRibbon QPushButton:disabled {{
    background-color: {t["input_disabled"]};
    border-color: {t["hairline_soft"]};
    color: {t["muted_soft"]};
}}
QPushButton:hover {{
    background-color: {t["indigo_tint"]};
    border-color: {t["indigo_border"]};
    color: {t["indigo_text"]};
}}
QPushButton:pressed {{
    background-color: {t["indigo_tint_hover"]};
    border-color: {t["indigo_border_hover"]};
    color: {t["indigo_text_strong"]};
}}
QPushButton:focus {{
    outline: none;
}}
QPushButton:disabled {{
    color: {t["muted_soft"]};
    background-color: {t["input_disabled"]};
    border-color: {t["hairline_soft"]};
}}

/* Primary Soft Button */
QPushButton#primaryButton {{
    background-color: {t["indigo"]};
    color: #ffffff;
    border: none;
    border-radius: 14px;
    font-weight: 600;
    font-size: 9.6pt;
    padding: 9px 20px;
    min-height: 22px;
}}
QPushButton#primaryButton:hover {{
    background-color: {t["indigo_hover"]};
    color: #ffffff;
}}
QPushButton#primaryButton:pressed {{
    background-color: {t["indigo_pressed"]};
    color: #ffffff;
}}
QPushButton#primaryButton:disabled {{
    background-color: {t["btn_disabled"]};
    color: {t["muted"]};
}}

/* Dialog ButtonBox */
QDialogButtonBox QPushButton {{
    min-height: 22px;
    padding: 7px 16px;
    border-radius: 11px;
    font-size: 9pt;
    font-weight: 600;
}}
QDialogButtonBox QPushButton#primaryButton {{
    min-height: 22px;
    padding: 7px 18px;
    border-radius: 11px;
    font-size: 9pt;
}}

QPushButton#secondaryButton,
QFrame#sourceRibbon QPushButton#secondaryButton {{
    background-color: {t["indigo_tint"]};
    color: {t["indigo_text"]};
    border: 1px solid {t["indigo_border"]};
    border-radius: 12px;
    font-weight: 600;
    padding: 5px 12px;
}}
QPushButton#secondaryButton:hover,
QFrame#sourceRibbon QPushButton#secondaryButton:hover {{
    background-color: {t["indigo_tint_hover"]};
    border-color: {t["indigo_border_hover"]};
    color: {t["indigo_text_strong"]};
}}
QPushButton#secondaryButton:pressed,
QFrame#sourceRibbon QPushButton#secondaryButton:pressed {{
    background-color: {t["indigo_border"]};
}}
QPushButton#secondaryButton:disabled,
QFrame#sourceRibbon QPushButton#secondaryButton:disabled {{
    background-color: {t["input_disabled"]};
    border-color: {t["hairline_soft"]};
    color: {t["muted_soft"]};
}}

/* Blossom Soft Cancel Button */
QPushButton#cancelTaskButton {{
    background-color: {t["blossom_tint"]};
    color: {t["blossom_text"]};
    border: 1px solid {t["blossom_border"]};
    border-radius: 11px;
    padding: 5px 13px;
    min-height: 20px;
    font-size: 8.7pt;
    font-weight: 600;
}}
QPushButton#cancelTaskButton:hover {{
    background-color: {t["blossom_tint_hover"]};
    border-color: {t["blossom"]};
}}
QPushButton#cancelTaskButton:disabled {{
    color: {t["muted_soft"]};
    background-color: {t["input_disabled"]};
    border-color: {t["hairline_soft"]};
}}

/* Collapsible Section Toggle Button */
QPushButton#sectionToggleBtn {{
    text-align: left;
    background-color: {t["surface_subtle"]};
    color: {t["text_secondary"]};
    border: 1px solid {t["card_border"]};
    border-radius: 10px;
    padding: 5px 10px;
    min-height: 20px;
    font-size: 8.6pt;
    font-weight: 600;
}}
QPushButton#sectionToggleBtn:hover {{
    background-color: {t["indigo_tint"]};
    border-color: {t["indigo_border"]};
    color: {t["indigo_text"]};
}}

/* Chart Viewer Canvas */
QScrollArea#chartCanvas {{
    background-color: {t["mist"]};
    border: 1px solid {t["hairline"]};
    border-radius: 14px;
}}
QLabel#chartImageMount {{
    background-color: #ffffff;
    border: 1px solid {t["hairline_strong"]};
    border-radius: 8px;
    padding: 6px;
}}

/* Compact Soft Pill Buttons */
QPushButton#miniButton {{
    background-color: {t["surface_subtle"]};
    color: {t["text_secondary"]};
    border: 1px solid {t["hairline"]};
    border-radius: 10px;
    padding: 3px 10px;
    min-height: 19px;
    font-size: 8.4pt;
    font-weight: 500;
}}
QPushButton#miniButton:hover {{
    background-color: {t["indigo_tint"]};
    border-color: {t["indigo_border"]};
    color: {t["indigo_text"]};
}}
QPushButton#miniButton:checked {{
    background-color: {t["indigo_tint"]};
    border-color: {t["indigo_border"]};
    color: {t["indigo_text"]};
    font-weight: 600;
}}
QPushButton#miniButton:disabled {{
    color: {t["muted_soft"]};
    background-color: {t["input_disabled"]};
    border-color: {t["hairline_soft"]};
}}
QPushButton#miniAccentButton {{
    background-color: {t["indigo"]};
    color: #ffffff;
    border: 1px solid {t["indigo_pressed"]};
    border-radius: 10px;
    font-weight: 600;
    padding: 4px 12px;
    min-height: 19px;
    font-size: 8.5pt;
}}
QPushButton#miniAccentButton:hover {{
    background-color: {t["indigo_hover"]};
}}

/* 左侧步骤导航 */
QPushButton#sidebarToggleBtn {{
    background-color: {t["cloud"]};
    color: {t["muted"]};
    border: 1px solid {t["hairline"]};
    border-radius: 13px;
    padding: 0;
    min-height: 26px;
}}
QPushButton#sidebarToggleBtn:hover {{
    background-color: {t["indigo_tint"]};
    border-color: {t["indigo_border"]};
    color: {t["indigo_text"]};
}}
QPushButton#stepButton {{
    text-align: left;
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 13px;
    color: {t["muted"]};
    padding: 8px 10px;
    font-weight: 500;
}}
QPushButton#stepButton[compact="true"] {{
    text-align: center;
    padding: 8px 2px;
    font-weight: 700;
}}
QPushButton#stepButton:hover {{
    background-color: {t["step_hover_bg"]};
    border-color: {t["hairline"]};
    color: {t["text"]};
}}
QPushButton#stepButton:checked {{
    background-color: {t["cloud"]};
    border: 1px solid {t["hairline_strong"]};
    color: {t["indigo_text"]};
    font-weight: 600;
}}
QPushButton#stepButton[stepState="complete"] {{
    color: {t["mint_text_bright"]};
    font-weight: 600;
}}
QPushButton#stepButton[stepState="upcoming"] {{
    color: {t["muted_soft"]};
}}
QPushButton#stepButton:pressed {{
    background-color: {t["indigo_tint"]};
}}

/* Progress Bars */
QProgressBar#sideProgress {{
    background-color: {t["side_progress_track"]};
    border: none;
    border-radius: 3px;
    max-width: 6px;
    min-width: 6px;
    min-height: 174px;
    max-height: 174px;
}}
QProgressBar#sideProgress::chunk {{
    background-color: {t["mint"]};
    border-radius: 3px;
}}
QProgressBar {{
    background-color: {t["progress_track"]};
    border: none;
    border-radius: 4px;
    min-height: 6px;
    max-height: 6px;
}}
QProgressBar::chunk {{
    background-color: {t["indigo"]};
    border-radius: 4px;
}}

/* CheckBox */
QCheckBox {{
    spacing: 8px;
    font-size: 9pt;
    color: {t["text_secondary"]};
    background: transparent;
}}
QCheckBox:disabled {{
    color: {t["muted_soft"]};
}}

/* Soft TableView */
QTableView {{
    background-color: {t["cloud"]};
    alternate-background-color: {t["table_alt"]};
    border: 1px solid {t["card_border"]};
    border-radius: 12px;
    gridline-color: {t["table_grid"]};
    selection-background-color: {t["selection_bg"]};
    selection-color: {t["selection_fg"]};
    font-size: 8.9pt;
    outline: none;
}}
QTableView::item {{
    padding: 4px 12px;
}}
QTableView::item:hover {{
    background-color: {t["table_hover"]};
}}
QHeaderView::section {{
    background-color: {t["surface_subtle"]};
    color: {t["text_secondary"]};
    padding: 7px 10px;
    border: none;
    border-bottom: 1px solid {t["hairline"]};
    border-right: 1px solid {t["table_grid"]};
    font-weight: 600;
    font-size: 8.6pt;
}}
QHeaderView::section:hover {{
    background-color: {t["indigo_tint"]};
    color: {t["indigo_text"]};
}}
QTableCornerButton::section {{
    background-color: {t["surface_subtle"]};
    border: none;
    border-bottom: 1px solid {t["hairline"]};
    border-right: 1px solid {t["table_grid"]};
}}

/* Soft Result TextBrowser */
QTextBrowser {{
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["hairline_soft"]};
    border-radius: 14px;
    padding: 10px 14px;
}}

/* Soft Menu */
QMenu {{
    background-color: {t["cloud"]};
    border: 1px solid {t["hairline_strong"]};
    border-radius: 12px;
    padding: 6px;
}}
QMenu::item {{
    padding: 7px 14px;
    border-radius: 8px;
    color: {t["text_secondary"]};
}}
QMenu::item:selected {{
    background-color: {t["selection_bg"]};
    color: {t["indigo_text"]};
}}
QMenu::separator {{
    height: 1px;
    background-color: {t["hairline_soft"]};
    margin: 4px 8px;
}}

/* 极细柔和工作区分割线 */
QSplitter::handle {{
    background-color: {t["hairline_soft"]};
    width: 1px;
    height: 1px;
}}
QSplitter::handle:hover {{
    background-color: {t["splitter_hover"]};
}}

/* 细腻胶囊滚动条 */
QScrollBar:vertical {{
    background-color: transparent;
    width: 7px;
    margin: 4px 1px;
    border-radius: 3px;
}}
QScrollBar::handle:vertical {{
    background-color: {t["scroll_handle"]};
    min-height: 32px;
    border-radius: 3px;
}}
QScrollBar::handle:vertical:hover {{
    background-color: {t["scroll_hover"]};
}}
QScrollBar::add-line:vertical,
QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background-color: transparent;
    height: 7px;
    margin: 1px 4px;
    border-radius: 3px;
}}
QScrollBar::handle:horizontal {{
    background-color: {t["scroll_handle"]};
    min-width: 32px;
    border-radius: 3px;
}}
QScrollBar::handle:horizontal:hover {{
    background-color: {t["scroll_hover"]};
}}
QScrollBar::add-line:horizontal,
QScrollBar::sub-line:horizontal {{
    width: 0;
}}
"""


STYLE = build_stylesheet("light")
