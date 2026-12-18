"""启动 Project Memory OS 本地受控 REST API 服务（默认仅监听 127.0.0.1:8765）。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import uvicorn

from app.api.auth import LocalAPIAuthManager, validate_bind_host
from app.api.server import create_app
from app.core.container import MemoryOSRuntime


def main() -> int:
    parser = argparse.ArgumentParser(description="启动 Project Memory OS 本地 REST API 服务")
    parser.add_argument("--host", default=None, help="监听主机地址（默认读取 config/settings.yaml，仅限回环）")
    parser.add_argument("--port", type=int, default=None, help="监听端口（默认 8765）")
    parser.add_argument(
        "--init-token",
        action="store_true",
        help="若 DPAPI 凭据库中尚未存在 local_api Token，则自动生成并加密保存",
    )
    args = parser.parse_args()

    runtime = MemoryOSRuntime.from_root(PROJECT_ROOT, start_jobs=True)
    try:
        api_cfg = runtime.config.settings.api
        host = validate_bind_host(
            args.host or api_cfg.host,
            allow_non_loopback=api_cfg.allow_non_loopback,
        )
        port = args.port or api_cfg.port

        auth = LocalAPIAuthManager(runtime.credentials)
        if args.init_token and not auth.get_active_token(auto_generate=False):
            auth.get_active_token(auto_generate=True)
            print(f"[安全提示] 已自动生成本地 API Token 并加密保存至 Windows DPAPI（预览：{auth.get_masked_preview()}）")

        app = create_app(runtime, auto_generate_token=args.init_token)
        print(f"Project Memory OS Local REST API 启动于 http://{host}:{port}/api/v1/health")
        uvicorn.run(app, host=host, port=port, log_level="info")
    finally:
        runtime.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
