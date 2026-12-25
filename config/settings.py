# -*- coding: utf-8 -*-
"""全局配置：路径、Minitab 标识、默认参数、AI 解读配置。"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Minitab COM 标识（已验证 Minitab 22.4）
MINITAB_PROGID = "Mtb.Application"
DEFAULT_VISIBLE = False
# 引擎运行模式：auto（默认，Minitab 不可用时自动无缝降级至纯 Python）/ minitab（严格 Minitab）/ python（纯 Python 极速模式）
DEFAULT_ENGINE_MODE = "auto"

DEFAULT_ALPHA = 0.05

INPUT_DIR = BASE_DIR / "input"
OUTPUT_DIR = BASE_DIR / "output"
REPORTS_DIR = BASE_DIR / "reports"
LOGS_DIR = BASE_DIR / "logs"

CHART_DPI = 180
FONT_FAMILY = "Microsoft YaHei"

# ---------------------------------------------------------------------------
# AI 解读层
# 本地规则解读始终可用（离线、确定、毫秒级）；
# 配置环境变量（或项目根目录 .env 文件）后，会额外调用 OpenAI 兼容接口生成更自然的解读：
#   WORKBENCH_LLM_ENABLED=1
#   WORKBENCH_LLM_API_KEY=sk-...        （或 DEEPSEEK_API_KEY）
#   WORKBENCH_LLM_BASE_URL=https://api.deepseek.com/v1
#   WORKBENCH_LLM_MODEL=deepseek-chat
# ---------------------------------------------------------------------------
def _load_dotenv(env_path: Path | None = None) -> None:
    """轻量读取根目录 .env（不覆盖系统已有的环境变量）。"""
    path = env_path or (BASE_DIR / ".env")
    if not path.is_file():
        return
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                os.environ.setdefault(key, value)
    except OSError:
        return


_load_dotenv()


def get_engine_mode() -> str:
    """动态读取当前分析引擎模式：auto / minitab / python。"""
    raw = os.environ.get("WORKBENCH_ENGINE_MODE", DEFAULT_ENGINE_MODE).strip().lower()
    return raw if raw in {"auto", "minitab", "python"} else DEFAULT_ENGINE_MODE


def get_llm_config() -> dict:
    """动态读取当前 LLM 配置（支持运行期修改环境变量）。"""
    return {
        "enabled": os.environ.get("WORKBENCH_LLM_ENABLED", "").strip().lower()
        in {"1", "true", "yes", "on"},
        "api_key": (
            os.environ.get("WORKBENCH_LLM_API_KEY", "").strip()
            or os.environ.get("DEEPSEEK_API_KEY", "").strip()
        ),
        "base_url": os.environ.get(
            "WORKBENCH_LLM_BASE_URL", "https://api.deepseek.com/v1"
        ).rstrip("/"),
        "model": os.environ.get("WORKBENCH_LLM_MODEL", "deepseek-chat"),
        "timeout": float(os.environ.get("WORKBENCH_LLM_TIMEOUT", "60")),
    }


_initial_llm = get_llm_config()
LLM_ENABLED = _initial_llm["enabled"]
LLM_API_KEY = _initial_llm["api_key"]
LLM_BASE_URL = _initial_llm["base_url"]
LLM_MODEL = _initial_llm["model"]
LLM_TIMEOUT = _initial_llm["timeout"]
