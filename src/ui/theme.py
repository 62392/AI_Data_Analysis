# -*- coding: utf-8 -*-
"""工作台 PySide6 全局主题样式表 — StyleKit「量化线场」(quantized-line-field) 完整规范实现。

核心视觉规则：
- 纸面画布 Paper #fafaf8 + 墨色 Ink #202220 + 浅灰卡 Pale #eeeeeb + 暗夜场 Night Field #111212
- 唯一主强调色：电光蓝 Electric Blue #2152e7
- 检测蓝 Detection Blue #267dff 仅用于 <= 2px 聚焦环/悬停描边/扫描细线，绝不作色块填充
- 信号红 Signal Red #ec353e 仅用于越界参数、警告与错误/取消动作
- 三层字体：衬线标题（Georgia / SimSun）、无衬线界面（Inter / Microsoft YaHei UI）、等宽坐标（JetBrains Mono / Consolas）
- 几何圆角：卡片 17px、按钮全圆角胶囊（999px）、输入框 12px；静态零阴影，线条自身承载层次
"""
from __future__ import annotations

import os

FONT_SERIF = "'Georgia', 'SimSun', 'Songti SC', serif"
FONT_SANS = "'Inter', 'Microsoft YaHei UI', 'Segoe UI', sans-serif"
FONT_MONO = "'JetBrains Mono', 'Consolas', 'Courier New', monospace"

QUANTIZED_LIGHT_TOKENS: dict[str, str] = {
    "mode": "light",
    # Canonical 7 StyleKit Quantized Line Field colors
    "paper": "#fafaf8",
    "ink": "#202220",
    "pale_card": "#eeeeeb",
    "electric_blue": "#2152e7",
    "detection_blue": "#267dff",
    "signal_red": "#ec353e",
    "night_field": "#111212",
    # Semantic tokens mapped strictly to the 7-color + rule system
    "rule": "#d9dbd5",
    "rule_soft": "#e7e8e3",
    "muted": "#686b64",
    "muted_soft": "#94978f",
    "indigo": "#2152e7",
    "indigo_hover": "#1b45c7",
    "indigo_pressed": "#1638a3",
    "indigo_tint": "#eeeeeb",
    "indigo_tint_hover": "#e4e6e0",
    "indigo_border": "#267dff",
    "indigo_border_hover": "#267dff",
    "indigo_text": "#2152e7",
    "indigo_text_strong": "#202220",
    "mist": "#fafaf8",
    "surface_subtle": "#eeeeeb",
    "surface_hover": "#f4f4f0",
    "cloud": "#fafaf8",
    "card_border": "#d9dbd5",
    "hairline": "#d9dbd5",
    "hairline_strong": "#c8cbc3",
    "hairline_soft": "#e5e6e1",
    "input_bg": "#fafaf8",
    "input_disabled": "#f2f2ee",
    "btn_bg": "transparent",
    "btn_disabled": "#d9dbd5",
    "blossom": "#ec353e",
    "blossom_tint": "#fafaf8",
    "blossom_tint_hover": "#fdf1f2",
    "blossom_border": "#ec353e",
    "blossom_text": "#ec353e",
    "mint": "#2152e7",
    "mint_tint": "#eeeeeb",
    "mint_border": "#d9dbd5",
    "mint_text": "#202220",
    "mint_text_bright": "#202220",
    "amber": "#ec353e",
    "amber_tint": "#fafaf8",
    "amber_border": "#ec353e",
    "amber_text": "#ec353e",
    "amber_hint": "#ec353e",
    "text": "#202220",
    "text_secondary": "#3e413d",
    "text_body": "#202220",
    "scroll_handle": "#c9cbc4",
    "scroll_hover": "#686b64",
    "selection_bg": "#eeeeeb",
    "selection_fg": "#2152e7",
    "table_alt": "#f4f4f0",
    "table_hover": "#eeeeeb",
    "table_grid": "#e5e6e1",
    "progress_track": "#e4e5e0",
    "side_progress_track": "#d9dbd5",
    "dashed_border": "#c8cbc3",
}

QUANTIZED_DARK_TOKENS: dict[str, str] = {
    "mode": "dark",
    # Night Field canonical dark mode
    "paper": "#fafaf8",
    "ink": "#fafaf8",
    "pale_card": "#1b1d1b",
    "electric_blue": "#2152e7",
    "detection_blue": "#267dff",
    "signal_red": "#ec353e",
    "night_field": "#111212",
    # Semantic dark tokens
    "rule": "#2d302c",
    "rule_soft": "#232622",
    "muted": "#92968e",
    "muted_soft": "#62665f",
    "indigo": "#2152e7",
    "indigo_hover": "#2b5df0",
    "indigo_pressed": "#1a42bf",
    "indigo_tint": "#1c1f24",
    "indigo_tint_hover": "#242830",
    "indigo_border": "#267dff",
    "indigo_border_hover": "#267dff",
    "indigo_text": "#fafaf8",
    "indigo_text_strong": "#fafaf8",
    "mist": "#111212",
    "surface_subtle": "#191b19",
    "surface_hover": "#222522",
    "cloud": "#151715",
    "card_border": "#2d302c",
    "hairline": "#2d302c",
    "hairline_strong": "#3a3e39",
    "hairline_soft": "#222521",
    "input_bg": "#111212",
    "input_disabled": "#181a18",
    "btn_bg": "transparent",
    "btn_disabled": "#2d302c",
    "blossom": "#ec353e",
    "blossom_tint": "#151715",
    "blossom_tint_hover": "#2a1719",
    "blossom_border": "#ec353e",
    "blossom_text": "#ff6b72",
    "mint": "#2152e7",
    "mint_tint": "#1b1d1b",
    "mint_border": "#2d302c",
    "mint_text": "#fafaf8",
    "mint_text_bright": "#fafaf8",
    "amber": "#ec353e",
    "amber_tint": "#1e1617",
    "amber_border": "#ec353e",
    "amber_text": "#ff6b72",
    "amber_hint": "#ff6b72",
    "text": "#fafaf8",
    "text_secondary": "#d2d4ce",
    "text_body": "#fafaf8",
    "scroll_handle": "#3d413c",
    "scroll_hover": "#686b64",
    "selection_bg": "#212632",
    "selection_fg": "#fafaf8",
    "table_alt": "#191b19",
    "table_hover": "#222522",
    "table_grid": "#242723",
    "progress_track": "#252824",
    "side_progress_track": "#2d302c",
    "dashed_border": "#3a3e39",
}

# 向后兼容别名（保留既有导入符号不破坏）
SOFT_UI_TOKENS = QUANTIZED_LIGHT_TOKENS
DARK_UI_TOKENS = QUANTIZED_DARK_TOKENS

_CURRENT_THEME_MODE: str | None = None


def get_theme_mode() -> str:
    """获取当前工作台主题模式（light 纸面 / dark 暗夜线场）。"""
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
    return QUANTIZED_DARK_TOKENS if is_dark_theme(mode) else QUANTIZED_LIGHT_TOKENS


def build_stylesheet(mode: str | None = None) -> str:
    """按「量化线场」(quantized-line-field) 完整规范生成浅色纸面 / 暗夜线场 QSS。"""
    t = theme_tokens(mode)
    return f"""
QMainWindow,
QDialog,
QWidget {{
    background-color: {t["mist"]};
    color: {t["text"]};
    font-family: {FONT_SANS};
    font-size: 9.2pt;
}}
QWidget#appRoot {{
    background-color: {t["mist"]};
}}
QWidget#cardShell {{
    background-color: transparent;
}}

/* Studio Nav — 纸面底 + 底部 1px #d9dbd5 描边，无阴影 */
QFrame#header {{
    background-color: {t["mist"]};
    border: none;
    border-bottom: 1px solid {t["rule"]};
}}
QFrame#sidebar {{
    background-color: transparent;
    border: none;
}}

/* 17px 圆角核心容器卡（严格遵循 cards: 17px，静态无投影，1px 建筑线框） */
QFrame#workspaceCard,
QFrame#softCard {{
    background-color: {t["cloud"]};
    border: 1px solid {t["rule"]};
    border-radius: 17px;
}}

/* 数据源控制条 — Pale Card 浅灰底 + 底部 1px 标尺线 */
QFrame#sourceRibbon {{
    background-color: {t["surface_subtle"]};
    border: none;
    border-top-left-radius: 16px;
    border-top-right-radius: 16px;
    border-bottom: 1px solid {t["rule"]};
}}
QFrame#workspacePane {{
    background-color: transparent;
    border: none;
}}

/* Annotation Footer — 顶部 1px #d9dbd5 描边，等宽参数坐标与无衬线注释两端对齐 */
QFrame#annotationFooter {{
    background-color: {t["cloud"]};
    border: none;
    border-top: 1px solid {t["rule"]};
    border-bottom-left-radius: 16px;
    border-bottom-right-radius: 16px;
}}
QLabel#footerNote {{
    background: transparent;
    color: {t["muted"]};
    font-family: {FONT_SANS};
    font-size: 8.3pt;
}}
QLabel#footerCoord {{
    background: transparent;
    color: {t["text_secondary"]};
    font-family: {FONT_MONO};
    font-size: 8.1pt;
}}

/* Three-Tier Typography — 衬线标题 / 无衬线界面 / 等宽坐标 */
QLabel#appTitle {{
    background: transparent;
    color: {t["text"]};
    font-family: {FONT_SERIF};
    font-size: 16pt;
    font-weight: 400;
}}
QLabel#appSubtitle {{
    background: transparent;
    color: {t["muted"]};
    font-family: {FONT_SANS};
    font-size: 8.4pt;
    font-weight: 400;
}}
QLabel#cardTitle,
QLabel#sideTitle {{
    background: transparent;
    color: {t["text"]};
    font-family: {FONT_SERIF};
    font-size: 11.4pt;
    font-weight: 400;
    padding: 0;
}}
QLabel#sectionSubTitle {{
    background: transparent;
    color: {t["text"]};
    font-family: {FONT_SANS};
    font-size: 8.6pt;
    font-weight: 600;
    margin-top: 6px;
}}
QLabel#microCaption {{
    background: transparent;
    color: {t["muted"]};
    font-family: {FONT_MONO};
    font-size: 7.9pt;
    font-weight: 400;
}}
QLabel#muted {{
    background: transparent;
    color: {t["muted"]};
    font-family: {FONT_SANS};
    font-size: 8.5pt;
}}
QLabel#fieldLabel {{
    background: transparent;
    color: {t["text_secondary"]};
    font-family: {FONT_SANS};
    font-size: 8.6pt;
    font-weight: 500;
}}

/* Studio Nav Status Pill & Action Button — 999px 全圆角描边，hover 描边转检测蓝 #267dff，无填充变化 */
QLabel#headerStatus {{
    color: {t["text"]};
    background-color: transparent;
    border: 1px solid {t["rule"]};
    border-radius: 15px;
    padding: 5px 14px 5px 12px;
    min-height: 20px;
    font-family: {FONT_MONO};
    font-size: 8.4pt;
    font-weight: 400;
}}
QPushButton#headerActionButton {{
    background-color: transparent;
    color: {t["text"]};
    border: 1px solid {t["rule"]};
    border-radius: 15px;
    padding: 5px 14px;
    min-height: 20px;
    font-family: {FONT_SANS};
    font-size: 8.7pt;
    font-weight: 500;
}}
QPushButton#headerActionButton:hover {{
    background-color: transparent;
    border-color: {t["detection_blue"]};
    color: {t["text"]};
}}
QPushButton#headerActionButton:pressed {{
    border: 1.5px solid {t["detection_blue"]};
}}
QPushButton#themeToggleButton {{
    background-color: transparent;
    color: {t["text"]};
    border: 1px solid {t["rule"]};
    border-radius: 16px;
    padding: 0;
    min-height: 32px;
    min-width: 32px;
}}
QPushButton#themeToggleButton:hover {{
    background-color: transparent;
    border-color: {t["detection_blue"]};
}}

/* Icon Chips */
QLabel#iconChip {{
    border: 1px solid {t["rule"]};
    background-color: {t["surface_subtle"]};
    color: {t["text"]};
}}

/* Segmented Control Pill Tabs — Pale 轨道 + Electric Blue #2152e7 选中滑块 */
QTabWidget::pane {{
    border: none;
    background-color: transparent;
    margin-top: 8px;
}}
QTabWidget::tab-bar {{
    alignment: left;
}}
QTabBar {{
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["rule"]};
    border-radius: 16px;
    padding: 3px;
}}
QTabBar::tab {{
    background-color: transparent;
    color: {t["muted"]};
    border: 1px solid transparent;
    border-radius: 13px;
    padding: 4px 16px;
    min-height: 20px;
    margin: 1px;
    font-weight: 500;
    font-size: 8.7pt;
}}
QTabBar::tab:hover:!selected {{
    border-color: {t["detection_blue"]};
    color: {t["text"]};
}}
QTabBar::tab:selected {{
    background-color: {t["electric_blue"]};
    border-color: {t["electric_blue"]};
    color: #fafaf8;
}}

/* Scroll Areas */
QScrollArea {{
    background-color: transparent;
    border: none;
}}
QWidget#scrollCanvas {{
    background-color: transparent;
}}

/* Semantic Banners & Status Cards — 严格使用 Paper / Pale / Ink / Signal Red */
QLabel#sideInfo {{
    color: {t["text"]};
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["rule"]};
    border-radius: 12px;
    padding: 7px 12px;
    min-height: 18px;
    font-family: {FONT_MONO};
    font-size: 8.3pt;
    font-weight: 400;
}}
QLabel#sideRailInfo {{
    color: {t["text"]};
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["rule"]};
    border-radius: 12px;
    padding: 8px 11px;
    font-family: {FONT_MONO};
    font-size: 8.1pt;
    font-weight: 400;
}}
QLabel#stepStatus {{
    color: {t["text_secondary"]};
    background-color: {t["cloud"]};
    border: 1px solid {t["rule"]};
    border-radius: 12px;
    padding: 9px 11px;
    font-size: 8.4pt;
    line-height: 1.45;
}}
QLabel#planReasonBox {{
    color: {t["text_secondary"]};
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["rule"]};
    border-radius: 12px;
    padding: 8px 12px;
    font-size: 8.5pt;
}}
QLabel#validationHint {{
    color: {t["signal_red"]};
    background-color: {t["cloud"]};
    border: 1px solid {t["signal_red"]};
    border-radius: 12px;
    padding: 7px 12px;
    font-size: 8.5pt;
    font-weight: 500;
}}
QLabel#validationHint[validationState="ready"] {{
    color: {t["text"]};
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["rule"]};
}}
QFrame#warningBanner,
QFrame#staleBanner {{
    background-color: {t["cloud"]};
    border: 1px solid {t["signal_red"]};
    border-radius: 12px;
}}
QLabel#warningText,
QLabel#staleText {{
    color: {t["signal_red"]};
    font-size: 8.5pt;
    font-weight: 500;
    background: transparent;
}}
QFrame#sharedOptionsBar {{
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["rule"]};
    border-radius: 12px;
}}
QLabel#engineBadge {{
    color: {t["text"]};
    background-color: {t["cloud"]};
    border: 1px solid {t["rule"]};
    border-radius: 11px;
    padding: 2px 9px;
    font-family: {FONT_MONO};
    font-size: 8pt;
    font-weight: 500;
}}

/* Column Profile KPI Tile */
QFrame#profileKpiTile {{
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["rule"]};
    border-radius: 12px;
}}
QLabel#profileKpiLabel {{
    background: transparent;
    color: {t["muted"]};
    font-family: {FONT_SANS};
    font-size: 7.9pt;
    font-weight: 500;
}}
QLabel#profileKpiValue {{
    background: transparent;
    color: {t["text"]};
    font-family: {FONT_MONO};
    font-size: 10.6pt;
    font-weight: 700;
}}

/* Empty State Cards — 17px 量化线场卡容器 */
QFrame#emptyStateCard {{
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["rule"]};
    border-radius: 17px;
}}
QFrame#emptyStateCard[emptyTone="subtle"] {{
    background-color: {t["cloud"]};
    border: 1px solid {t["rule"]};
    border-radius: 17px;
}}
QLabel#emptyTitle {{
    background: transparent;
    color: {t["text"]};
    font-family: {FONT_SERIF};
    font-size: 12.2pt;
    font-weight: 400;
}}
QLabel#emptyDesc {{
    background: transparent;
    color: {t["muted"]};
    font-size: 8.5pt;
}}
QLabel#formatPill {{
    background-color: {t["cloud"]};
    color: {t["text_secondary"]};
    border: 1px solid {t["rule"]};
    border-radius: 10px;
    padding: 2px 9px;
    font-family: {FONT_MONO};
    font-size: 7.9pt;
    font-weight: 400;
}}

/* Parameter Input — 纸面底 + 1px #d9dbd5 描边 + 12px 圆角；聚焦转 2px 检测蓝 #267dff 外环 */
QLineEdit,
QComboBox,
QSpinBox {{
    background-color: {t["input_bg"]};
    color: {t["text"]};
    border: 1px solid {t["rule"]};
    border-radius: 12px;
    padding: 5px 12px;
    min-height: 24px;
    selection-background-color: {t["electric_blue"]};
    selection-color: #fafaf8;
}}
QComboBox {{
    padding-right: 28px;
}}
QSpinBox {{
    padding-right: 24px;
    font-family: {FONT_MONO};
}}
QLineEdit#alphaInput {{
    background-color: {t["cloud"]};
    border: 1px solid {t["rule"]};
    border-radius: 10px;
    padding: 2px 8px;
    min-height: 22px;
    font-family: {FONT_MONO};
    font-weight: 600;
}}
QLineEdit#alphaInput:hover {{
    border-color: {t["detection_blue"]};
}}
QLineEdit#alphaInput:focus {{
    border: 1.5px solid {t["detection_blue"]};
}}
QLineEdit:hover,
QComboBox:hover,
QSpinBox:hover {{
    border-color: {t["detection_blue"]};
}}
QLineEdit:focus,
QComboBox:focus,
QSpinBox:focus {{
    background-color: {t["cloud"]};
    border: 1.5px solid {t["detection_blue"]};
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
    border: 1px solid {t["rule"]};
    border-radius: 12px;
    padding: 3px 12px;
    min-height: 24px;
    font-size: 8.6pt;
}}
QLineEdit#searchInput:focus {{
    border: 1.5px solid {t["detection_blue"]};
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
    border: 1px solid {t["rule"]};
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
QSpinBox::up-arrow,
QSpinBox::down-arrow {{
    image: none;
    width: 0;
    height: 0;
}}

/* ListWidget */
QListWidget {{
    background-color: {t["input_bg"]};
    border: 1px solid {t["rule"]};
    border-radius: 12px;
    padding: 5px;
    outline: none;
}}
QListWidget:focus {{
    border: 1.5px solid {t["detection_blue"]};
}}
QListWidget::item {{
    padding: 6px 10px;
    border-radius: 10px;
    margin-bottom: 2px;
}}
QListWidget::item:hover {{
    background-color: {t["surface_subtle"]};
}}
QListWidget::item:selected {{
    background-color: {t["selection_bg"]};
    color: {t["selection_fg"]};
    font-weight: 500;
}}

/* Source Buttons — 全圆角胶囊（999px）、透明底、1px #d9dbd5 描边；hover 仅描边转检测蓝 #267dff，无填充变化 */
QPushButton {{
    background-color: transparent;
    color: {t["text"]};
    border: 1px solid {t["rule"]};
    border-radius: 15px;
    padding: 5px 14px;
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
    border: 1px solid {t["rule"]};
    color: {t["text"]};
    border-radius: 14px;
    padding: 4px 11px;
}}
QFrame#sourceRibbon QPushButton:hover {{
    background-color: {t["cloud"]};
    border-color: {t["detection_blue"]};
    color: {t["text"]};
}}
QFrame#sourceRibbon QPushButton:pressed {{
    border: 1.5px solid {t["detection_blue"]};
}}
QFrame#sourceRibbon QPushButton:disabled {{
    background-color: transparent;
    border-color: {t["hairline_soft"]};
    color: {t["muted_soft"]};
}}
QPushButton:hover {{
    background-color: transparent;
    border-color: {t["detection_blue"]};
    color: {t["text"]};
}}
QPushButton:pressed {{
    border: 1.5px solid {t["detection_blue"]};
}}
QPushButton:focus {{
    outline: none;
    border: 1.5px solid {t["detection_blue"]};
}}
QPushButton:disabled {{
    color: {t["muted_soft"]};
    background-color: transparent;
    border-color: {t["hairline_soft"]};
}}

/* Primary Electric Blue Action Button — 唯一彩色实心主按钮 #2152e7 */
QPushButton#primaryButton {{
    background-color: {t["electric_blue"]};
    color: #fafaf8;
    border: 1px solid {t["electric_blue"]};
    border-radius: 20px;
    font-weight: 500;
    font-size: 9.4pt;
    padding: 8px 20px;
    min-height: 22px;
}}
QPushButton#primaryButton:hover {{
    background-color: {t["indigo_hover"]};
    border-color: {t["detection_blue"]};
    color: #fafaf8;
}}
QPushButton#primaryButton:pressed {{
    background-color: {t["indigo_pressed"]};
    color: #fafaf8;
}}
QPushButton#primaryButton:disabled {{
    background-color: {t["btn_disabled"]};
    border-color: {t["btn_disabled"]};
    color: {t["muted"]};
}}

/* Dialog ButtonBox */
QDialogButtonBox QPushButton {{
    min-height: 22px;
    padding: 6px 16px;
    border-radius: 15px;
    font-size: 8.8pt;
    font-weight: 500;
}}
QDialogButtonBox QPushButton#primaryButton {{
    min-height: 22px;
    padding: 6px 18px;
    border-radius: 15px;
    font-size: 8.8pt;
}}

/* Secondary Source Accent Button — 电光蓝细框 + 透明/纸面底，hover 描边转检测蓝 */
QPushButton#secondaryButton,
QFrame#sourceRibbon QPushButton#secondaryButton {{
    background-color: {t["cloud"]};
    color: {t["electric_blue"]};
    border: 1px solid {t["electric_blue"]};
    border-radius: 15px;
    font-weight: 500;
    padding: 4px 13px;
}}
QPushButton#secondaryButton:hover,
QFrame#sourceRibbon QPushButton#secondaryButton:hover {{
    background-color: {t["cloud"]};
    border-color: {t["detection_blue"]};
    color: {t["electric_blue"]};
}}
QPushButton#secondaryButton:disabled,
QFrame#sourceRibbon QPushButton#secondaryButton:disabled {{
    background-color: transparent;
    border-color: {t["hairline_soft"]};
    color: {t["muted_soft"]};
}}

/* Signal Red Cancel / Destructive Button */
QPushButton#cancelTaskButton {{
    background-color: transparent;
    color: {t["signal_red"]};
    border: 1px solid {t["signal_red"]};
    border-radius: 14px;
    padding: 4px 13px;
    min-height: 20px;
    font-size: 8.5pt;
    font-weight: 500;
}}
QPushButton#cancelTaskButton:hover {{
    background-color: {t["blossom_tint_hover"]};
    border-color: {t["signal_red"]};
}}
QPushButton#cancelTaskButton:disabled {{
    color: {t["muted_soft"]};
    background-color: transparent;
    border-color: {t["hairline_soft"]};
}}

/* Collapsible Section Toggle */
QPushButton#sectionToggleBtn {{
    text-align: left;
    background-color: {t["surface_subtle"]};
    color: {t["text"]};
    border: 1px solid {t["rule"]};
    border-radius: 12px;
    padding: 5px 10px;
    min-height: 20px;
    font-size: 8.5pt;
    font-weight: 500;
}}
QPushButton#sectionToggleBtn:hover {{
    border-color: {t["detection_blue"]};
}}

/* Chart Viewer Canvas */
QScrollArea#chartCanvas {{
    background-color: {t["surface_subtle"]};
    border: 1px solid {t["rule"]};
    border-radius: 17px;
}}
QLabel#chartImageMount {{
    background-color: #fafaf8;
    border: 1px solid {t["rule"]};
    border-radius: 10px;
    padding: 6px;
}}

/* Compact Pill Buttons */
QPushButton#miniButton {{
    background-color: transparent;
    color: {t["text_secondary"]};
    border: 1px solid {t["rule"]};
    border-radius: 12px;
    padding: 3px 10px;
    min-height: 18px;
    font-size: 8.3pt;
    font-weight: 500;
}}
QPushButton#miniButton:hover {{
    background-color: transparent;
    border-color: {t["detection_blue"]};
    color: {t["text"]};
}}
QPushButton#miniButton:checked {{
    background-color: {t["electric_blue"]};
    border-color: {t["electric_blue"]};
    color: #fafaf8;
}}
QPushButton#miniButton:disabled {{
    color: {t["muted_soft"]};
    background-color: transparent;
    border-color: {t["hairline_soft"]};
}}
QPushButton#miniAccentButton {{
    background-color: {t["electric_blue"]};
    color: #fafaf8;
    border: 1px solid {t["electric_blue"]};
    border-radius: 12px;
    font-weight: 500;
    padding: 3px 12px;
    min-height: 18px;
    font-size: 8.3pt;
}}
QPushButton#miniAccentButton:hover {{
    background-color: {t["indigo_hover"]};
    border-color: {t["detection_blue"]};
}}

/* 左侧步骤导航 */
QPushButton#sidebarToggleBtn {{
    background-color: transparent;
    color: {t["muted"]};
    border: 1px solid {t["rule"]};
    border-radius: 13px;
    padding: 0;
    min-height: 26px;
}}
QPushButton#sidebarToggleBtn:hover {{
    border-color: {t["detection_blue"]};
    color: {t["text"]};
}}
QPushButton#stepButton {{
    text-align: left;
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 12px;
    color: {t["muted"]};
    padding: 8px 10px;
    font-weight: 500;
}}
QPushButton#stepButton[compact="true"] {{
    text-align: center;
    padding: 8px 2px;
}}

/* Progress Bars — 2px 精密扫描线质感 */
QProgressBar#sideProgress {{
    background-color: {t["side_progress_track"]};
    border: none;
    border-radius: 2px;
    max-width: 4px;
    min-width: 4px;
    min-height: 174px;
    max-height: 174px;
}}
QProgressBar#sideProgress::chunk {{
    background-color: {t["electric_blue"]};
    border-radius: 2px;
}}
QProgressBar {{
    background-color: {t["progress_track"]};
    border: none;
    border-radius: 2px;
    min-height: 4px;
    max-height: 4px;
}}
QProgressBar::chunk {{
    background-color: {t["electric_blue"]};
    border-radius: 2px;
}}

/* CheckBox */
QCheckBox {{
    spacing: 8px;
    font-size: 8.8pt;
    color: {t["text_secondary"]};
    background: transparent;
}}
QCheckBox:disabled {{
    color: {t["muted_soft"]};
}}

/* TableView — 纸面表格 + 等宽坐标表头细节 */
QTableView {{
    background-color: {t["cloud"]};
    alternate-background-color: {t["table_alt"]};
    border: 1px solid {t["rule"]};
    border-radius: 12px;
    gridline-color: {t["table_grid"]};
    selection-background-color: {t["selection_bg"]};
    selection-color: {t["selection_fg"]};
    font-size: 8.8pt;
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
    color: {t["text"]};
    padding: 7px 10px;
    border: none;
    border-bottom: 1px solid {t["rule"]};
    border-right: 1px solid {t["table_grid"]};
    font-weight: 500;
    font-size: 8.4pt;
}}
QHeaderView::section:hover {{
    border-bottom: 1.5px solid {t["detection_blue"]};
    color: {t["electric_blue"]};
}}
QTableCornerButton::section {{
    background-color: {t["surface_subtle"]};
    border: none;
    border-bottom: 1px solid {t["rule"]};
    border-right: 1px solid {t["table_grid"]};
}}

/* Result TextBrowser */
QTextBrowser {{
    background-color: {t["cloud"]};
    border: 1px solid {t["rule"]};
    border-radius: 14px;
    padding: 10px 14px;
}}

/* Menu */
QMenu {{
    background-color: {t["cloud"]};
    border: 1px solid {t["rule"]};
    border-radius: 12px;
    padding: 5px;
}}
QMenu::item {{
    padding: 6px 14px;
    border-radius: 8px;
    color: {t["text"]};
}}
QMenu::item:selected {{
    background-color: {t["surface_subtle"]};
    color: {t["electric_blue"]};
}}
QMenu::separator {{
    height: 1px;
    background-color: {t["rule"]};
    margin: 4px 8px;
}}

/* 1px 建筑标尺分割线 */
QSplitter::handle {{
    background-color: {t["rule"]};
    width: 1px;
    height: 1px;
}}
QSplitter::handle:hover {{
    background-color: transparent;
    border: 1px solid {t["detection_blue"]};
}}

/* 极简细滚动条 */
QScrollBar:vertical {{
    background-color: transparent;
    width: 6px;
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
    height: 6px;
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
