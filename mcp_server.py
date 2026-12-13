# -*- coding: utf-8 -*-
"""MCP server 入口（stdio）。

由 MCP 客户端（Claude Code / Claude Desktop 等）拉起，通常不需要手动运行。
配置示例见 README「Agent 工具化（MCP）」。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.mcp_server import main  # noqa: E402

if __name__ == "__main__":
    main()
