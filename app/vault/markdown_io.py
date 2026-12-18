"""Obsidian Markdown + YAML Frontmatter 读写与校验和工具。"""

from __future__ import annotations

import hashlib
import re
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

_ILLEGAL_WIN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MULTI_SPACE_RE = re.compile(r"\s+")
_FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", re.DOTALL)


class ParsedMarkdownNote(BaseModel):
    model_config = ConfigDict(frozen=True)

    frontmatter: dict[str, Any] = Field(default_factory=dict)
    body: str = ""
    body_checksum: str = ""


def safe_filename_slug(raw: str, *, max_len: int = 80, suffix: str = "") -> str:
    """生成保留中文可读性且符合 Windows 文件系统安全规范的文件名（不含扩展名）。"""
    cleaned = _ILLEGAL_WIN_CHARS.sub("-", (raw or "").strip())
    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned).strip(" .-_")
    if not cleaned:
        cleaned = "untitled"
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip(" .-_")
    if suffix:
        return f"{cleaned}-{suffix}"
    return cleaned


def compute_body_checksum(body: str) -> str:
    normalized = body.replace("\r\n", "\n").strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def render_markdown_note(frontmatter: dict[str, Any], body: str) -> str:
    """将 Frontmatter 字典与正文渲染为 Obsidian 兼容的标准 UTF-8 Markdown。"""
    yaml_str = yaml.safe_dump(
        frontmatter,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    ).strip()
    clean_body = body.replace("\r\n", "\n").strip()
    return f"---\n{yaml_str}\n---\n\n{clean_body}\n"


def parse_markdown_note(raw_text: str) -> ParsedMarkdownNote:
    """解析含或不含 YAML Frontmatter 的 Markdown 文件。"""
    normalized = raw_text.replace("\r\n", "\n")
    m = _FRONTMATTER_RE.match(normalized)
    if not m:
        body = normalized.strip()
        return ParsedMarkdownNote(
            frontmatter={},
            body=body,
            body_checksum=compute_body_checksum(body),
        )
    fm_raw, body_raw = m.group(1), m.group(2)
    try:
        parsed = yaml.safe_load(fm_raw)
        fm = parsed if isinstance(parsed, dict) else {}
    except yaml.YAMLError:
        fm = {}
    body = body_raw.strip()
    return ParsedMarkdownNote(
        frontmatter=fm,
        body=body,
        body_checksum=compute_body_checksum(body),
    )
