"""多平台聊天记录导入器（ChatImporter，L1 数据采集层）。

支持导入常见 AI 聊天导出格式：
1. OpenAI ChatGPT 官方 `conversations.json`（含 mapping 树结构）
2. 通用 JSON 对话列表（`[{"role": "user", "content": "..."}]` 或 `{"title": ..., "messages": [...]}`）
3. Markdown 对话记录（以 `## User` / `## Assistant` / `User:` / `AI:` 分段）
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from app.core.exceptions import EntityNotFoundError, ValidationError
from app.ingestion.document_parser import ParsedDocument


def _extract_chatgpt_messages(conv: dict[str, Any]) -> list[tuple[str, str]]:
    mapping = conv.get("mapping")
    if not isinstance(mapping, dict):
        return []
    nodes: list[tuple[float, str, str]] = []
    for node in mapping.values():
        if not isinstance(node, dict):
            continue
        msg = node.get("message")
        if not isinstance(msg, dict):
            continue
        role = str((msg.get("author") or {}).get("role") or "unknown")
        if role == "system":
            continue
        content_obj = msg.get("content") or {}
        parts = content_obj.get("parts") if isinstance(content_obj, dict) else None
        if isinstance(parts, list):
            text = "\n".join(str(p) for p in parts if isinstance(p, (str, int, float))).strip()
        else:
            text = str(content_obj.get("text") or "").strip() if isinstance(content_obj, dict) else ""
        if not text:
            continue
        ts = float(msg.get("create_time") or 0.0)
        nodes.append((ts, role, text))
    nodes.sort(key=lambda x: x[0])
    return [(r, t) for _, r, t in nodes]


def _render_conversation_md(title: str, messages: list[tuple[str, str]], platform: str) -> str:
    lines = [f"# {title}", "", f"> 聊天记录来源平台：{platform} | 对话轮数：{len(messages)}", ""]
    for role, text in messages:
        label = "用户 (User)" if role.lower() in {"user", "human"} else f"助手 ({role})"
        lines.append(f"### {label}")
        lines.append(text.strip())
        lines.append("")
    return "\n".join(lines).strip()


class ChatImporter:
    """将 ChatGPT / Gemini / Claude / Markdown 聊天记录解析为标准化 ParsedDocument 列表。"""

    @classmethod
    def parse_file(cls, file_path: Path | str, *, max_conversations: int = 50) -> list[ParsedDocument]:
        path = Path(file_path).expanduser().resolve()
        if not path.is_file():
            raise EntityNotFoundError(f"聊天记录文件不存在: {path}")
        raw_text = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix.lower() == ".json":
            return cls.parse_json_text(raw_text, origin_uri=str(path), max_conversations=max_conversations)
        return [cls.parse_markdown_transcript(raw_text, title=path.stem, origin_uri=str(path))]

    @classmethod
    def parse_json_text(
        cls,
        raw_json: str,
        *,
        origin_uri: str = "",
        max_conversations: int = 50,
    ) -> list[ParsedDocument]:
        try:
            data = json.loads(raw_json)
        except json.JSONDecodeError as exc:
            raise ValidationError(f"聊天记录 JSON 解析失败: {exc}") from exc

        docs: list[ParsedDocument] = []
        # 情况 1：ChatGPT conversations.json 或会话数组
        if isinstance(data, list):
            # 判断是单会话消息数组还是多会话数组
            if data and isinstance(data[0], dict) and ("role" in data[0] or "sender" in data[0]):
                msgs = [
                    (
                        str(m.get("role") or m.get("sender") or "unknown"),
                        str(m.get("content") or m.get("text") or "").strip(),
                    )
                    for m in data
                    if isinstance(m, dict) and str(m.get("content") or m.get("text") or "").strip()
                ]
                if msgs:
                    md = _render_conversation_md("导入对话记录", msgs, "json_messages")
                    docs.append(
                        ParsedDocument(
                            title="导入对话记录",
                            text=md,
                            source_type="chat",
                            mime_type="text/markdown",
                            origin_uri=origin_uri,
                            content_hash=hashlib.sha256(md.encode("utf-8")).hexdigest(),
                            metadata={"platform": "json_messages", "message_count": len(msgs)},
                        )
                    )
                return docs

            for idx, conv in enumerate(data[:max_conversations], 1):
                if not isinstance(conv, dict):
                    continue
                title = str(conv.get("title") or f"Chat Session #{idx}").strip()
                if "mapping" in conv:
                    msgs = _extract_chatgpt_messages(conv)
                    platform = "chatgpt_export"
                else:
                    raw_msgs = conv.get("messages") or conv.get("turns") or []
                    msgs = [
                        (
                            str(m.get("role") or m.get("author") or "unknown"),
                            str(m.get("content") or m.get("text") or "").strip(),
                        )
                        for m in raw_msgs
                        if isinstance(m, dict) and str(m.get("content") or m.get("text") or "").strip()
                    ]
                    platform = str(conv.get("platform") or "generic_chat_json")
                if not msgs:
                    continue
                md = _render_conversation_md(title, msgs, platform)
                docs.append(
                    ParsedDocument(
                        title=title[:200],
                        text=md,
                        source_type="chat",
                        mime_type="text/markdown",
                        origin_uri=origin_uri,
                        content_hash=hashlib.sha256(md.encode("utf-8")).hexdigest(),
                        metadata={
                            "platform": platform,
                            "conversation_id": str(conv.get("id") or f"conv-{idx}"),
                            "message_count": len(msgs),
                        },
                    )
                )
            return docs

        # 情况 2：单个会话对象
        if isinstance(data, dict):
            return cls.parse_json_text(
                json.dumps([data], ensure_ascii=False),
                origin_uri=origin_uri,
                max_conversations=1,
            )

        raise ValidationError("无法识别的聊天记录 JSON 结构")

    @classmethod
    def parse_markdown_transcript(
        cls,
        raw_md: str,
        *,
        title: str = "Markdown 对话记录",
        origin_uri: str = "",
    ) -> ParsedDocument:
        cleaned = raw_md.strip()
        if not cleaned:
            raise ValidationError("聊天记录内容不能为空")
        turns = len(re.findall(r"(?im)^(?:#{1,3}\s*)?(?:user|assistant|human|ai|用户|助手)\s*[:：]?", cleaned))
        return ParsedDocument(
            title=title[:200],
            text=cleaned,
            source_type="chat",
            mime_type="text/markdown",
            origin_uri=origin_uri,
            content_hash=hashlib.sha256(cleaned.encode("utf-8")).hexdigest(),
            metadata={"platform": "markdown_transcript", "detected_turns": turns},
        )
