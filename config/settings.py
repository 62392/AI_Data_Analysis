# -*- coding: utf-8 -*-
"""全局配置：路径、Minitab 标识、默认参数、AI 解读配置。"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Minitab COM 标识（已验证 Minitab 22.4）
MINITAB_PROGID = "Mtb.Application"
DEFAULT_VISIBLE = False

DEFAULT_ALPHA = 0.05

INPUT_DIR = BASE_DIR / "input"
OUTPUT_DIR = BASE_DIR / "output"
REPORTS_DIR = BASE_DIR / "reports"
LOGS_DIR = BASE_DIR / "logs"

CHART_DPI = 140
FONT_FAMILY = "Microsoft YaHei"

# ---------------------------------------------------------------------------
# AI 解读层
# 本地规则解读始终可用（离线、确定、毫秒级）；
# 配置以下环境变量后，会额外调用 OpenAI 兼容接口生成更自然的解读：
#   WORKBENCH_LLM_ENABLED=1
#   WORKBENCH_LLM_API_KEY=sk-...        （或 DEEPSEEK_API_KEY）
#   WORKBENCH_LLM_BASE_URL=https://api.deepseek.com/v1
#   WORKBENCH_LLM_MODEL=deepseek-chat
# ---------------------------------------------------------------------------
LLM_ENABLED = os.environ.get("WORKBENCH_LLM_ENABLED", "").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
LLM_API_KEY = (
    os.environ.get("WORKBENCH_LLM_API_KEY", "").strip()
    or os.environ.get("DEEPSEEK_API_KEY", "").strip()
)
LLM_BASE_URL = os.environ.get(
    "WORKBENCH_LLM_BASE_URL", "https://api.deepseek.com/v1"
).rstrip("/")
LLM_MODEL = os.environ.get("WORKBENCH_LLM_MODEL", "deepseek-chat")
LLM_TIMEOUT = float(os.environ.get("WORKBENCH_LLM_TIMEOUT", "60"))
