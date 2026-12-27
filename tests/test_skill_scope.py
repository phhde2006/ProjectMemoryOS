"""只从临时合成快照检查部署范围。"""

from pathlib import Path

import pytest

from app.workbench.skill_scope import deployment_scope
from app.workbench.skill_sources import prepare_skills


ALL = ("codex", "claude_code", "antigravity")


def candidate(tmp_path, header="", description="核对文档中的术语", body=""):
    root = tmp_path / "codex" / "skills" / "claude-code-reference"
    root.mkdir(parents=True)
    text = f"---\nname: claude-code-reference\ndescription: {description}\n{header}\n---\n{body}"
    (root / "SKILL.md").write_text(text, encoding="utf-8")
    (root / "unused.py").write_text("raise RuntimeError('never')", encoding="utf-8")
    item, = prepare_skills(root, tmp_path / "snapshot")
    return item


@pytest.mark.parametrize(("header", "description", "body"), [
    ("", "Codex 和 Claude Code 的配置文件对照", "编辑 Antigravity 的设置说明。"),
    ("compatibility: Requires Python 3.10 and git", "Review for Codex users", ""),
    ("metadata: {author: Claude Code, tags: [Codex]}", "安装步骤", "安装路径为 ~/.codex/skills。"),
    ("allowed-tools: Read Write Bash(git *)", "检查文档", "Codex 是举例使用的客户端。"),
    ("platforms: [Windows, macOS]", "普通文档", "参考 Claude Code 的使用手册。"),
    ("", "非专用", "Not only for Codex. 不仅适用于 Claude Code。"),
    ("", "Verify docs", "例如 Codex 专用工具。\n> Claude Code only\n```yaml\nharness: cursor\n```"),
    ("", "仅作为示例", "## Examples\nRequires Claude Code.\n### Usage\nCall task_boundary.\n## Notes\n结束"),
    ("", "核对", "~~~markdown\n仅支持 Claude Code\n~~~\n    Codex only"),
    ("scope: universal", "核对", "可选参考资料包含 Antigravity。"),
    ("", "Not a Codex-only skill.", "如果使用 Antigravity，可以调用 browser_subagent。"),
    ("", "比较 Codex 专用配置与通用配置", "## 参考资料\nRequires Claude Code."),
    ("", "Check", "For instance, use Codex only.\nUse task_boundary if available."),
    ("compatibility: Codex optional", "Check", "普通用户可以直接阅读。"),
    ("metadata: {harnesses: [Antigravity, Claude Code, Codex]}", "核对", ""),
])
def test_standard_and_reference_mentions_are_universal(tmp_path, header, description, body):
    result = deployment_scope(candidate(tmp_path, header, description, body))
    assert result["keys"] == ALL and result["locked"] is False and "通用" in result["reason"]


@pytest.mark.parametrize(("header", "description", "body", "keys"), [
    ("harness: codex", "Check", "", ("codex",)),
    ("metadata:\n  harnesses: [Antigravity, claude-code]", "Check", "", ALL[1:]),
    ("metadata: {supported_harnesses: [Claude Code, Codex]}", "Check", "", ALL[:2]),
    ("supported-agents: [codex, antigravity]", "Check", "", ("codex", "antigravity")),
    ("metadata: {compatibility: Claude Code}", "Check", "", ("claude_code",)),
    ("compatibility: Requires OpenAI Codex CLI", "Check", "", ("codex",)),
    ("compatibility: Claude Code >= 2.1", "Check", "", ("claude_code",)),
    ("compatibility: Codex, Claude Code", "Check", "", ALL[:2]),
    ("compatibility: Compatible with Claude Code and Antigravity", "Check", "", ALL[1:]),
    ("metadata: {scope: Codex 专用}", "Check", "", ("codex",)),
    ("", "Only available in Claude Code", "", ("claude_code",)),
    ("", "适用于说明文档", "适用范围：Antigravity、Codex", ("codex", "antigravity")),
    ("", "仅适用于 Claude Code", "", ("claude_code",)),
    ("", "专门用于 Codex 和 Antigravity", "", ("codex", "antigravity")),
    ("", "Codex 专用的文档助手", "", ("codex",)),
    ("", "Check", "# Claude Code-only skill", ("claude_code",)),
    ("", "Check", "Works only in Google Antigravity.", ("antigravity",)),
    ("", "Check", "## 示例\nCodex 专用\n## 运行环境\n仅支持 Antigravity。", ("antigravity",)),
    ("", "Check", "必须调用 `functions.exec` 获取结果。", ("codex",)),
    ("", "Check", "Must use `browser_subagent`.", ("antigravity",)),
    ("", "Check", "Run `${CLAUDE_SKILL_DIR}/scripts/check`.", ("claude_code",)),
    ("context: fork", "Check", "", ("claude_code",)),
    ("allowed-tools: [Read, AskUserQuestion]", "Check", "", ("claude_code",)),
    ("harnesses: [codex, cursor]", "Check", "", ("codex",)),
])
def test_explicit_restrictions(tmp_path, header, description, body, keys):
    result = deployment_scope(candidate(tmp_path, header, description, body))
    assert result["keys"] == keys and result["locked"] is True and result["reason"]


@pytest.mark.parametrize(("header", "body", "reason"), [
    ("harness: cursor", "", "支持范围"),
    ("harnesses: [unknown-developer-tool]", "", "支持范围"),
    ("", "仅支持 Gemini CLI。", "支持范围"),
    ("", "Only for Claude Desktop.", "支持范围"),
    ("harness: Codex", "Claude Code only", "冲突"),
    ("metadata: {harness: Claude Code}\ncompatibility: Antigravity", "", "冲突"),
    ("harnesses: [codex, claude_code]", "必须调用 task_boundary。", "冲突"),
    ("scope: universal", "仅支持 Antigravity。", "冲突"),
    ("metadata: {harness: Codex, harness: Antigravity}", "", "冲突"),
])
def test_unknown_target_or_conflict_is_locked(tmp_path, header, body, reason):
    result = deployment_scope(candidate(tmp_path, header, body=body))
    assert result["keys"] == () and result["locked"] is True and reason in result["reason"]


@pytest.mark.parametrize("prefix", ["a" * 2038 + " ", "数据。" * 1520, ("# 说明\n普通文字。\n" * 6700)])
def test_restriction_after_long_section_is_preserved(tmp_path, prefix):
    policy = deployment_scope(candidate(tmp_path, body=prefix + "Only for Claude Code."))
    assert policy["locked"] and policy["keys"] == ("claude_code",)


def test_only_reads_skill_manifest_and_fails_closed_if_missing(tmp_path, monkeypatch):
    skill = candidate(tmp_path)
    doc = skill.directory / "SKILL.md"
    original = Path.open

    def guarded(path, *a, **kw):
        assert path == doc
        return original(path, *a, **kw)

    monkeypatch.setattr(Path, "open", guarded)
    assert deployment_scope(skill)["keys"] == ALL
    doc.write_bytes(b"A" * (1024 * 1024 + 1))
    assert deployment_scope(skill)["keys"] == ()
    doc.unlink()
    result = deployment_scope(skill)
    assert result["keys"] == () and result["locked"] and str(tmp_path) not in result["reason"]
