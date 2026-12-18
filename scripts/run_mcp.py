"""启动 Project Memory OS MCP Server（支持 stdio / streamable-http / sse）。

注意事项：
- stdio 传输模式下，标准输出（stdout）严格保留给 JSON-RPC 协议帧，禁止向 stdout 打印普通文本。
- 客户端可通过环境变量或命令行参数指定权限等级（PMOS_MCP_PERMISSION_LEVEL）与客户端名称（PMOS_MCP_CLIENT_NAME）。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.api.auth import validate_bind_host
from app.core.container import MemoryOSRuntime
from app.mcp.server import create_mcp_server


def main() -> int:
    parser = argparse.ArgumentParser(description="启动 Project Memory OS MCP Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http", "sse"],
        default=os.environ.get("PMOS_MCP_TRANSPORT", "stdio"),
        help="MCP 传输协议（默认 stdio，适合 Codex / OpenCode / Gemini / Antigravity 本地直连）",
    )
    parser.add_argument(
        "--permission-level",
        default=os.environ.get("PMOS_MCP_PERMISSION_LEVEL", "metadata_update"),
        choices=["read", "candidate_submission", "metadata_update", "admin"],
        help="MCP 客户端权限等级（默认 metadata_update）",
    )
    parser.add_argument(
        "--client-name",
        default=os.environ.get("PMOS_MCP_CLIENT_NAME", "mcp_client"),
        help="用于审计与会话追踪的客户端名称（如 codex / opencode / gemini / antigravity）",
    )
    parser.add_argument("--host", default="127.0.0.1", help="HTTP/SSE 模式监听地址（仅限回环）")
    parser.add_argument("--port", type=int, default=8766, help="HTTP/SSE 模式监听端口")
    parser.add_argument(
        "--start-jobs",
        action="store_true",
        help="同时在当前 MCP 进程内启动持久化后台任务工作线程",
    )
    args = parser.parse_args()

    if args.transport != "stdio":
        validate_bind_host(args.host, allow_non_loopback=False)

    runtime = MemoryOSRuntime.from_root(PROJECT_ROOT, start_jobs=args.start_jobs)
    try:
        mcp_server, _ = create_mcp_server(
            runtime,
            permission_level=args.permission_level,
            client_name=args.client_name,
            host=args.host,
            port=args.port,
        )
        mcp_server.run(transport=args.transport)
    finally:
        runtime.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
