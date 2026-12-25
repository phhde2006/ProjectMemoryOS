"""启动 Project Memory OS MCP Server（支持 stdio / streamable-http / sse 与 --profile readonly|core|full）。

本脚本直接委托 `app.cli.mcp_main`，确保示例配置、直接脚本启动与 `pmos mcp` / `pmos-mcp` 参数完全一致。
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.cli import mcp_main


def main(argv: list[str] | None = None) -> int:
    return mcp_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
