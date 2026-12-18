"""敏感内容筛查引擎（Sensitive Content Screener）。

遵循规范第 7.3 节与第 16 节：
- 结合路径排除规则与内容特征检测私钥、API 密钥、凭据文件、个人身份敏感信息。
- 被判定为 sensitive_excluded 的资产严禁进入外部 AI 处理流程与 Notion/云端同步。
"""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from app.core.models import SecurityClassification
from app.discovery.exclusions import ExclusionEngine

_CONTENT_SECRET_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key_block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("openai_api_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{20,}\b")),
    ("github_pat", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{25,}\b")),
    ("notion_token", re.compile(r"\b(?:secret|ntn)_[A-Za-z0-9_\-]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    (
        "secret_assignment",
        re.compile(
            r"(?im)^\s*(?:OPENAI_API_KEY|GEMINI_API_KEY|GITHUB_TOKEN|NOTION_TOKEN|AWS_SECRET_ACCESS_KEY|DB_PASSWORD|PRIVATE_KEY)\s*=\s*['\"]?[^\s'\"]{8,}"
        ),
    ),
)

_RESTRICTED_KEYWORDS: tuple[str, ...] = (
    "身份证号",
    "银行卡号",
    "社保卡号",
    "护照号",
    "confidential",
    "internal only",
)


class ScreeningResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    classification: SecurityClassification
    allow_ai_processing: bool
    allow_cloud_sync: bool
    is_blocked: bool
    findings: list[str] = Field(default_factory=list)


class SensitiveContentScreener:
    """路径 + 内容双层敏感信息安全筛查器。"""

    def __init__(self, exclusions: ExclusionEngine) -> None:
        self._exclusions = exclusions

    def screen_path(self, path: Path | str) -> ScreeningResult:
        decision = self._exclusions.check_file(path)
        if decision.excluded:
            return ScreeningResult(
                classification=SecurityClassification.SENSITIVE_EXCLUDED,
                allow_ai_processing=False,
                allow_cloud_sync=False,
                is_blocked=True,
                findings=[decision.reason],
            )
        return ScreeningResult(
            classification=SecurityClassification.INTERNAL,
            allow_ai_processing=True,
            allow_cloud_sync=True,
            is_blocked=False,
            findings=[],
        )

    def screen_text(self, text: str) -> ScreeningResult:
        findings: list[str] = []
        for rule_name, pattern in _CONTENT_SECRET_RULES:
            if pattern.search(text):
                findings.append(f"content_secret:{rule_name}")

        if findings:
            return ScreeningResult(
                classification=SecurityClassification.SENSITIVE_EXCLUDED,
                allow_ai_processing=False,
                allow_cloud_sync=False,
                is_blocked=True,
                findings=findings,
            )

        lowered = text.lower()
        restricted_hits = [kw for kw in _RESTRICTED_KEYWORDS if kw in lowered]
        if restricted_hits:
            return ScreeningResult(
                classification=SecurityClassification.RESTRICTED,
                allow_ai_processing=False,
                allow_cloud_sync=False,
                is_blocked=False,
                findings=[f"restricted_keyword:{kw}" for kw in restricted_hits],
            )

        return ScreeningResult(
            classification=SecurityClassification.INTERNAL,
            allow_ai_processing=True,
            allow_cloud_sync=True,
            is_blocked=False,
            findings=[],
        )

    def screen_file(self, path: Path | str, *, max_inspect_bytes: int = 512 * 1024) -> ScreeningResult:
        """先筛查路径（命中的敏感文件绝不读取字节），再对可读文本头部做密钥模式检测。"""
        path_res = self.screen_path(path)
        if path_res.is_blocked:
            return path_res

        p = Path(path)
        if not p.is_file():
            return path_res

        try:
            with p.open("rb") as handle:
                sample = handle.read(max_inspect_bytes)
        except OSError:
            return path_res

        # 二进制文件跳过文本正则（仅依赖路径安全规则）
        if b"\x00" in sample[:4096]:
            return path_res

        text = sample.decode("utf-8", errors="ignore")
        return self.screen_text(text)
