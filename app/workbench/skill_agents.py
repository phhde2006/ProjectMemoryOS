"""由用户指定的本机 Agent 通过一次性 MCP 工具执行预先确认的部署。"""
from __future__ import annotations

import asyncio
import hmac
import json
from pathlib import Path
import secrets
import socket
import tempfile
from typing import Callable

from app.workbench.skill_intro import (
    SkillIntroError, _check_claude, _codex_args, _executable, _run, intro_options,
)

_TOOL = "pmos_deploy_confirmed"
_TASK = (
    "本机用户已经在灯箱核对并确认一次部署。请仅调用一次 lightbox 的 pmos_deploy_confirmed 工具，"
    "不传任何参数。不要尝试其他操作，不要获取文件、配置或上下文。根据工具回执回复成功或未完成。"
)
_FAILED = "没有收到所选 Agent 的有效 MCP 调用。请核对登录和工具支持，或改用本机部署助手。"


def deployment_agents() -> list[dict]:
    """独立列出执行能力，绝不据此推断安装目录。"""
    choices = intro_options()
    for item in choices:
        if item["id"] == "local":
            item["label"] = "本机部署助手"
        elif item["id"] == "antigravity":
            item["reason"] = "可接收技能，当前没有支持隔离单次 MCP 工具的执行入口"
    return choices


def _agent_command(agent: str, exe: Path, work: Path, url: str) -> list[str]:
    if agent == "codex":
        args = _codex_args(exe, work)
        # 替换空 MCP 表，避免把本次专用服务器与用户日常配置合并。
        args[args.index("mcp_servers={}")] = (
            'mcp_servers={lightbox={url="' + url + '",bearer_token_env_var="PMOS_LIGHTBOX_ONCE",'
            'enabled_tools=["' + _TOOL + '"],required=true,default_tools_approval_mode="approve"}}'
        )
        return [*args, "-"]
    if agent != "claude_code":
        raise SkillIntroError(_FAILED)
    _check_claude(exe, work)
    # safe-mode 会连显式指定的 MCP 一起禁用。受限模式仅开放这一个已确认的工具。
    config = {"mcpServers": {"lightbox": {"type": "http", "url": url,
                                         "headers": {"Authorization": "Bearer ${PMOS_LIGHTBOX_ONCE}"}}}}
    return [
        "--restricted", "--setting-sources", "", "--print", "--no-session-persistence", "--tools", "",
        "--strict-mcp-config", "--mcp-config", json.dumps(config, separators=(",", ":")),
        "--allowedTools", "mcp__lightbox__" + _TOOL, "--disable-slash-commands", "--no-chrome",
        "--settings", '{"disableAllHooks":true}', "--permission-mode", "dontAsk", "--permission-prompts", "none",
        "--system-prompt", _TASK, "--output-format", "json",
    ]


def _invoke(agent: str, url: str, key: str, active) -> None:
    exe = _executable(agent)
    if exe is None or not active():
        raise SkillIntroError(_FAILED)
    with tempfile.TemporaryDirectory(prefix="pmos-deploy-") as folder:
        work = Path(folder).resolve()
        if any((parent / ".git").exists() for parent in (work, *work.parents)):
            raise SkillIntroError("临时目录位于项目内，请使用本机部署助手。")
        args = _agent_command(agent, exe, work, url)
        if active():
            # 只把固定任务交给模型。任何文字回复都不能替代下方 MCP 工具的真实执行回执。
            _run(exe, args, work, _TASK.encode("utf8"), mcp_key=key)


async def run_with_agent(agent: str, execute: Callable[[], dict], active: Callable[[], bool]) -> dict:
    """只在一次原生确认期间监听本机随机端口，部署结果仅返回给本机窗口。"""
    import uvicorn
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

    if agent not in {"codex", "claude_code"} or not active():
        raise SkillIntroError(_FAILED)
    key = secrets.token_urlsafe(36)
    expected = ("Bearer " + key).encode("ascii")
    server = FastMCP("lightbox", stateless_http=True, json_response=True, log_level="WARNING")
    used = False
    receipt = failure = None

    @server.tool(name=_TOOL, description="执行用户已在本机确认的单次部署，无可更改的参数。",
                 annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    async def deploy() -> bool:
        nonlocal used, receipt, failure
        if used or not active():
            return False
        used = True
        try:
            receipt = await asyncio.to_thread(execute)
        except Exception as exc:
            failure = exc
        return receipt is not None

    app = server.streamable_http_app()

    async def protected(scope, receive, send):
        if scope["type"] == "lifespan":
            return await app(scope, receive, send)
        headers = dict(scope["headers"])
        if (scope["type"] != "http" or scope["path"] != "/mcp" or b"origin" in headers
                or not hmac.compare_digest(headers.get(b"authorization", b""), expected) or not active()):
            await send({"type": "http.response.start", "status": 403, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        await app(scope, receive, send)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        config = uvicorn.Config(protected, host="127.0.0.1", port=port, access_log=False, log_config=None,
                                proxy_headers=False, ws="none", http="h11", lifespan="on", timeout_keep_alive=1)
        host = uvicorn.Server(config)
        service = asyncio.create_task(host.serve(sockets=[sock]))
        error = None
        try:
            for _ in range(250):
                if service.done() or host.started or not active():
                    break
                await asyncio.sleep(.02)
            if host.started and active():
                await asyncio.to_thread(_invoke, agent, f"http://127.0.0.1:{port}/mcp", key, active)
        except SkillIntroError as exc:
            error = exc
        except Exception:
            error = SkillIntroError(_FAILED)
        finally:
            host.should_exit = True
            await service
    # 客户端可能在工具完成后退出。以本机事务结果为准，不能因回话失败再次写入。
    if failure is not None:
        raise failure
    if receipt is not None:
        return receipt
    raise error or SkillIntroError(_FAILED)
