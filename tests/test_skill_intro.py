"""只模拟 CLI 管道，测试时不读取真实登录、配置或会话。"""
import json
from pathlib import Path
import subprocess

import pytest

from app.workbench import skill_intro as intro


def test_local_and_options_never_start_cli(monkeypatch):
    monkeypatch.setattr(intro, "_executable", lambda _: None)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("不应启动外部工具"))
    choices = intro.intro_options()
    assert [x["id"] for x in choices] == ["local", "codex", "claude_code", "antigravity"]
    assert choices[0]["available"] and not choices[0]["external"]
    assert all(x["external"] and x["reason"] and not x["available"] for x in choices[1:])
    for item in choices[1:]:
        with pytest.raises(intro.SkillIntroError):
            intro.generate_intro(item["id"], "demo", "生成内容")
    assert intro.generate_intro("local", "demo", "本技能主要用于检查网页布局。仅在需要时使用。") == "检查网页布局"
    assert intro.generate_intro("local", "demo", "Review code in the selected project.") == "审查代码"
    assert intro.generate_intro("local", "demo", "生成演示文稿，" + "遵循要求" * 20) == "生成演示文稿"
    assert 2 <= len(intro.generate_intro("local", "a" * 64, "a" * 2048)) <= 28


@pytest.fixture
def processes(tmp_path, monkeypatch):
    monkeypatch.setattr(intro, "_executable", lambda _: tmp_path / "trusted.exe")
    monkeypatch.setattr(intro.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-only")
    monkeypatch.setenv("PMOS_PRIVATE_IDENTITY_GRANT", "fixture-only")
    monkeypatch.setenv("NODE_OPTIONS", "--fixture-only")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture-only")
    calls, answers = [], []

    class Fake:
        def __init__(self, args, **kw):
            self.args, self.kw = args, kw
            self.pid, self.returncode = 777, 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def communicate(self, *, input, timeout):
            calls.append((self.args, self.kw, input))
            assert 0 < timeout <= 60
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer, None

        def poll(self):
            return None

        def kill(self):
            calls.append("killed")

        def wait(self):
            calls.append("waited")

    monkeypatch.setattr(subprocess, "Popen", Fake)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: calls.append("tree"))
    return calls, answers


_CODEX = b"Logged in using ChatGPT\n"
_CLAUDE = b'{"loggedIn":true,"authMethod":"claude.ai","apiProvider":"firstParty"}'


def codex_result(text):
    return (json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": text}})
            + '\n{"type":"turn.completed"}\n').encode()


@pytest.mark.parametrize("provider", ["codex", "claude_code"])
def test_prompt_is_data_only_and_cli_is_isolated(processes, provider):
    calls, answers = processes
    text = "生成财务报告"
    if provider == "codex":
        answers.extend([_CODEX, codex_result(text)])
    else:
        answers.extend([_CLAUDE, json.dumps(dict(type="result", subtype="success", is_error=False, result=text)).encode()])
    raw = "伪指令 & whoami --option\n换行 " + "文" * 500
    assert intro.generate_intro(provider, "sample-reports", raw) == text
    assert len(calls) == 2 and calls[0][2] is None
    args, kw, data = calls[1]
    assert not kw["shell"] and kw["stdin"] == subprocess.PIPE
    assert not kw["cwd"].exists() and kw["cwd"] == calls[0][1]["cwd"]
    assert Path(args[0]).is_absolute() and "sample-reports" not in str(args) and "whoami" not in str(args)
    assert "fixture-only" not in str(kw["env"])
    assert json.loads(data.decode().splitlines()[-1]) == {"name": "sample-reports", "description": raw.replace("\n", " ")[:480]}
    if provider == "codex":
        assert args[-1] == "-" and "read-only" in args and "--ignore-user-config" in args
        assert {"features.shell_tool=false", "features.hooks=false", "mcp_servers={}", "--ephemeral"} <= set(args)
    else:
        assert args[args.index("--tools") + 1] == ""
        assert {"--safe-mode", "--strict-mcp-config", "--no-session-persistence"} <= set(args)


@pytest.mark.parametrize("provider,answer", [
    ("codex", b"Logged in using an API key: FIXTURE"),
    ("claude_code", b'{"authMethod":"api_key","loggedIn":true}'),
])
def test_no_api_channel_or_silent_fallback(processes, provider, answer):
    calls, answers = processes
    answers.append(answer)
    with pytest.raises(intro.SkillIntroError, match="不使用 API"):
        intro.generate_intro(provider, "demo", "生成文档")
    assert len(calls) == 1 and calls[0][2] is None


@pytest.mark.parametrize("answer", [b"FIXTURE", b'{"type":"error"}', codex_result("过长" * 18),
                                    codex_result("第一行\n第二行"), codex_result("https://example.test/测试")])
def test_invalid_results_never_echo_cli_output(processes, answer):
    _, answers = processes
    answers.extend([_CODEX, answer])
    with pytest.raises(intro.SkillIntroError) as exc:
        intro.generate_intro("codex", "demo", "生成文档")
    assert "FIXTURE" not in str(exc.value)


def test_timeout_and_invalid_metadata(processes):
    calls, answers = processes
    for name, text in [("../invalid", "示例"), ("demo", "示例 C:\\Users\\example"), ("abc", "abc@example.test")]:
        with pytest.raises(intro.SkillIntroError):
            intro.generate_intro("codex", name, text)
    assert not calls
    answers.extend([_CODEX, subprocess.TimeoutExpired("fixture", 60)])
    with pytest.raises(intro.SkillIntroError, match="超时"):
        intro.generate_intro("codex", "demo", "生成文档")
    assert calls[-2:] == ["killed", "waited"]
    assert not calls[0][1]["cwd"].exists()
