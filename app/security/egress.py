"""统一出站安全与可见性守卫（Egress Policy）。

集中裁决一条记录及其嵌套结构（项目、历史修订、引文、路径、证据地址等）是否允许发往指定目的地
（本机桌面 UI / MCP Agent / Notion 云端 / 外部 LLM），杜绝列表、详情、Resources 与云端镜像各自过滤导致泄露。
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from enum import StrEnum
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any
from urllib.parse import unquote, urlparse

from pydantic import BaseModel, ConfigDict, Field

from app.core.models import SecurityClassification
from app.security.screening import SensitiveContentScreener


class EgressDestination(StrEnum):
    LOCAL_UI = "local_ui"
    MCP_AGENT = "mcp_agent"
    CLOUD_NOTION = "cloud_notion"
    CLOUD_LLM = "cloud_llm"


class EgressDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    allowed: bool
    reason: str = ""
    findings: list[str] = Field(default_factory=list)


_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_EMBEDDED_FILE_URI_RE = re.compile(r"(?i)file://[^\s'\"<>]+")
# 匹配文本行内嵌入的 Windows 盘符路径、UNC 路径、上级目录相对路径及常见 POSIX 绝对路径（排除 URL 与已脱敏前缀）
_EMBEDDED_WIN_PATH_RE = re.compile(r"(?<![A-Za-z0-9_:/\\])[A-Za-z]:[\\/][^\s'\"<>|;,，。；、！？\]\)\}]+")
_EMBEDDED_UNC_PATH_RE = re.compile(r"(?<![A-Za-z0-9_:\\])\\\\[^\s\\/'\"<>|]+\\[^\s'\"<>|;,，。；、！？\]\)\}]+")
_EMBEDDED_PARENT_REL_RE = re.compile(r"(?<![A-Za-z0-9_./\\])(?:\.\.[\\/])+[^\s'\"<>|;,，。；、！？\]\)\}]+")
_EMBEDDED_POSIX_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_:/\\])/(?:Users|home|var|tmp|etc|opt|root|mnt|srv|private|Volumes)/[^\s'\"<>|;,，。；、！？\]\)\}]+",
    re.IGNORECASE,
)


def redact_local_path(raw: str, *, fallback_prefix: str = "local") -> str:
    """脱敏一切本机路径、file:// URI、UNC 与含上级目录的相对路径，绝不泄露本机目录树或盘符。"""
    cleaned = (raw or "").strip()
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    if lowered.startswith(("cas://", "pmos:", "local://", "evidence://")):
        return cleaned
    if lowered.startswith(("http://", "https://")):
        return cleaned

    # 1. file:// 或 file:/// URI（含 Windows file:///C:/... 与 POSIX file:///home/...）
    if lowered.startswith("file:"):
        parsed = urlparse(cleaned)
        raw_path = unquote(parsed.path or "")
        if raw_path.startswith("/") and len(raw_path) >= 3 and raw_path[2] == ":":
            raw_path = raw_path[1:]
        name = PureWindowsPath(raw_path).name or PurePosixPath(raw_path).name
        return f"{fallback_prefix}://{name}" if name else f"[{fallback_prefix}-path-redacted]"

    # 2. Windows 盘符路径、UNC 路径、POSIX 绝对路径或包含路径分隔符/上级目录穿越的路径
    has_sep = ("\\" in cleaned) or ("/" in cleaned)
    is_local_path = (
        bool(_WIN_DRIVE_RE.match(cleaned))
        or cleaned.startswith("\\\\")
        or cleaned.startswith("/")
        or cleaned.startswith("..")
        or "../" in cleaned
        or "..\\" in cleaned
        or has_sep
    )
    if is_local_path:
        norm = cleaned.replace("\\", "/")
        name = PurePosixPath(norm).name
        if not name or name in (".", ".."):
            return f"[{fallback_prefix}-path-redacted]"
        return f"{fallback_prefix}://{name}"

    return cleaned


def redact_embedded_local_paths(text: str, *, fallback_prefix: str = "local") -> str:
    """脱敏自由文本或行内引文中夹带的任何本机路径、file:// URI、UNC 与 ../ 上级目录路径。"""
    if not text or not isinstance(text, str):
        return text or ""
    out = _EMBEDDED_FILE_URI_RE.sub(
        lambda m: redact_local_path(m.group(0), fallback_prefix=fallback_prefix),
        text,
    )
    out = _EMBEDDED_UNC_PATH_RE.sub(
        lambda m: redact_local_path(m.group(0), fallback_prefix=fallback_prefix),
        out,
    )
    out = _EMBEDDED_WIN_PATH_RE.sub(
        lambda m: redact_local_path(m.group(0), fallback_prefix=fallback_prefix),
        out,
    )
    out = _EMBEDDED_PARENT_REL_RE.sub(
        lambda m: redact_local_path(m.group(0), fallback_prefix=fallback_prefix),
        out,
    )
    out = _EMBEDDED_POSIX_PATH_RE.sub(
        lambda m: redact_local_path(m.group(0), fallback_prefix=fallback_prefix),
        out,
    )
    return out


_PATH_FIELD_KEYS = frozenset(
    {
        "source_location",
        "storage_location",
        "storage_uri",
        "evidence_uri",
        "file_path",
        "path",
        "vault_note_path",
    }
)


def sanitize_egress_value(
    obj: Any,
    *,
    destination: EgressDestination,
    field_name: str = "",
) -> Any:
    """递归对准备出站的嵌套字典/列表载荷脱敏本机路径与行内路径目录（仅非 LOCAL_UI 生效）。"""
    if destination == EgressDestination.LOCAL_UI or obj is None:
        return obj
    if isinstance(obj, str):
        if field_name.lower() in _PATH_FIELD_KEYS:
            prefix = "evidence" if field_name.lower() == "evidence_uri" else "local"
            return redact_local_path(obj, fallback_prefix=prefix)
        return redact_embedded_local_paths(obj, fallback_prefix="local")
    if isinstance(obj, dict):
        return {
            k: sanitize_egress_value(v, destination=destination, field_name=str(k))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [
            sanitize_egress_value(item, destination=destination, field_name=field_name)
            for item in obj
        ]
    if isinstance(obj, tuple):
        return tuple(
            sanitize_egress_value(item, destination=destination, field_name=field_name)
            for item in obj
        )
    return obj


def _iter_payload_strings(obj: Any) -> Iterable[str]:
    if obj is None:
        return
    if isinstance(obj, str):
        if obj.strip():
            yield obj
        return
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _iter_payload_strings(v)
        return
    if isinstance(obj, (list, tuple, set)):
        for item in obj:
            yield from _iter_payload_strings(item)


def check_egress(
    screener: SensitiveContentScreener,
    *,
    destination: EgressDestination,
    security_classification: SecurityClassification | str | None = None,
    texts: Iterable[str | None] = (),
) -> EgressDecision:
    """统一判断记录是否允许流向 `destination`。

    策略：
    - `LOCAL_UI`：仅阻断明确 `is_blocked`（明文密钥/私钥）用于对外展示保护，其余由本机用户自主可见。
    - `MCP_AGENT` / `CLOUD_NOTION` / `CLOUD_LLM`：
      * `security_classification` 为 `restricted` 或 `sensitive_excluded` 一律禁止；
      * 任意文本字段（标题、正文、标签、评语、证据地址、路径、旧版本、引文等）触发 `is_blocked` 或 `not allow_cloud_sync` 一律禁止。
    """
    if security_classification is not None:
        sec = (
            security_classification
            if isinstance(security_classification, SecurityClassification)
            else SecurityClassification(str(security_classification))
        )
        if destination != EgressDestination.LOCAL_UI and sec in (
            SecurityClassification.RESTRICTED,
            SecurityClassification.SENSITIVE_EXCLUDED,
        ):
            return EgressDecision(
                allowed=False,
                reason=f"安全分级为 {sec.value}，禁止流向 {destination.value}",
                findings=[f"classification:{sec.value}"],
            )

    joined = "\n".join(str(t) for t in texts if t)
    if not joined.strip():
        return EgressDecision(allowed=True)

    res = screener.screen_text(joined)
    if res.is_blocked:
        return EgressDecision(
            allowed=False,
            reason=f"内容触发敏感凭据拦截: {', '.join(res.findings)}",
            findings=list(res.findings),
        )
    if destination != EgressDestination.LOCAL_UI and not res.allow_cloud_sync:
        return EgressDecision(
            allowed=False,
            reason=f"内容触发受限出站拦截（{res.classification.value}）: {', '.join(res.findings)}",
            findings=list(res.findings),
        )
    return EgressDecision(allowed=True)


def payload_passes_egress(
    screener: SensitiveContentScreener,
    payload: Any,
    *,
    destination: EgressDestination,
    security_classification: SecurityClassification | str | None = None,
) -> EgressDecision:
    """对最终准备序列化的任意嵌套字典/列表载荷执行全字段出站终检。"""
    return check_egress(
        screener,
        destination=destination,
        security_classification=security_classification,
        texts=_iter_payload_strings(payload),
    )


def filter_egress_revisions(
    screener: SensitiveContentScreener,
    revisions: list[dict[str, Any]],
    *,
    destination: EgressDestination,
) -> list[dict[str, Any]]:
    """过滤包含受限旧正文/旧标题的历史修订，并对保留的修订快照递归脱敏本机路径与引文。"""
    safe: list[dict[str, Any]] = []
    for rv in revisions:
        if not payload_passes_egress(screener, rv, destination=destination).allowed:
            continue
        cleaned_rv = sanitize_egress_value(rv, destination=destination)
        if isinstance(cleaned_rv, dict) and isinstance(cleaned_rv.get("snapshot"), dict):
            snap = dict(cleaned_rv["snapshot"])
            if isinstance(snap.get("source_citations"), list):
                snap["source_citations"] = filter_egress_citations(
                    screener, snap["source_citations"], destination=destination
                )
            cleaned_rv["snapshot"] = snap
        safe.append(cleaned_rv)
    return safe


def filter_egress_citations(
    screener: SensitiveContentScreener,
    citations: Iterable[str],
    *,
    destination: EgressDestination,
) -> list[str]:
    """过滤含受限词的引文并对其中独立路径与行内嵌入的本机路径做彻底脱敏。"""
    out: list[str] = []
    for raw in citations:
        text = str(raw or "").strip()
        if not text:
            continue
        if not check_egress(screener, destination=destination, texts=(text,)).allowed:
            continue
        if destination != EgressDestination.LOCAL_UI:
            # 先处理整条引文就是纯路径的情形（如 dir/sub/file.md 或 C:\...）
            if not any(ch.isspace() for ch in text) and (
                _WIN_DRIVE_RE.match(text)
                or text.lower().startswith("file:")
                or text.startswith(("\\\\", "/", ".."))
                or (
                    ("/" in text or "\\" in text)
                    and not text.lower().startswith(("http://", "https://", "cas://", "pmos:", "local://", "evidence://"))
                )
            ):
                text = redact_local_path(text, fallback_prefix="local")
            else:
                text = redact_embedded_local_paths(text, fallback_prefix="local")
        out.append(text)
    return out
