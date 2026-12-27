"""回环 MCP 集成。只模拟外部 Agent 的入口，不需要账号、联网或真实安装位置。"""
import asyncio
import json
from unittest.mock import Mock

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.workbench import skill_agents as agents
from app.workbench import skill_intro as intro


async def _send(url, key, observed):
    async with httpx.AsyncClient(trust_env=False, timeout=5) as http:
        assert (await http.post(url, json={})).status_code == 403
        http.headers["Authorization"] = f"Bearer {key}"
        assert (await http.post(url, json={}, headers={"Origin": "http://localhost"})).status_code == 403
        async with streamable_http_client(url, http_client=http) as (reader, writer, _):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                tools = (await client.list_tools()).tools
                assert len(tools) == 1 and tools[0].name == "pmos_deploy_confirmed"
                assert tools[0].inputSchema["properties"] == {}
                for _ in range(2):
                    result = await client.call_tool(tools[0].name, {})
                    observed.append(result.content[0].text)


@pytest.mark.parametrize("agent", ("codex", "claude_code"))
def test_agent_calls_real_one_shot_mcp(monkeypatch, agent):
    observed = []
    failures = []

    def invoke(selected, url, key, active):
        assert selected == agent and url.startswith("http://127.0.0.1:") and active()
        try:
            asyncio.run(_send(url, key, observed))
        except Exception as error:
            failures.append(error)

    monkeypatch.setattr(agents, "_invoke", invoke)
    deploy = Mock(return_value={"asset_id": "synthetic-only", "targets": ["claude_code", "antigravity"]})
    try:
        receipt = asyncio.run(agents.run_with_agent(agent, deploy, lambda: True))
    finally:
        if failures:
            raise failures[0] from None
    assert receipt == deploy.return_value
    deploy.assert_called_once_with()
    assert observed == ["true", "false"]


def test_no_tool_call_never_creates_files(monkeypatch):
    monkeypatch.setattr(agents, "_invoke", lambda *args: "已部署")
    deploy = Mock()
    with pytest.raises(intro.SkillIntroError, match="有效 MCP"):
        asyncio.run(agents.run_with_agent("codex", deploy, lambda: True))
    deploy.assert_not_called()


@pytest.mark.parametrize("agent", ("codex", "claude_code"))
def test_only_fixed_prompt_and_ephemeral_endpoint_pass_to_agent(monkeypatch, tmp_path, agent):
    monkeypatch.setattr(agents, "_executable", lambda tool: tmp_path / "trusted.exe")
    monkeypatch.setattr(intro.tempfile, "tempdir", str(tmp_path))
    auth = b"Logged in using ChatGPT" if agent == "codex" else b'{"loggedIn":true,"authMethod":"claude.ai"}'
    monkeypatch.setattr(intro, "_run", Mock(return_value=auth))
    runner = Mock()
    monkeypatch.setattr(agents, "_run", runner)
    agents._invoke(agent, "http://127.0.0.1:41234/mcp", "ephemeral-test-value", lambda: True)
    args = runner.call_args.args
    assert args[3] == agents._TASK.encode() and not args[2].exists()
    assert runner.call_args.kwargs["mcp_key"] == "ephemeral-test-value"
    assert "ephemeral-test-value" not in str(args) and "PMOS_LIGHTBOX_ONCE" in str(args[1])
    if agent == "codex":
        assert {"--ignore-user-config", "features.hooks=false", "features.shell_tool=false", "--ephemeral"} <= set(args[1])
        assert 'enabled_tools=["pmos_deploy_confirmed"]' in " ".join(args[1])
    else:
        config = json.loads(args[1][args[1].index("--mcp-config") + 1])
        assert list(config["mcpServers"]) == ["lightbox"]
        assert {"--restricted", "--strict-mcp-config", "mcp__lightbox__pmos_deploy_confirmed"} <= set(args[1])
        assert args[1][args[1].index("--tools") + 1] == ""
