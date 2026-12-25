"""统一出站安全与可见性守卫（Egress Policy）。

集中裁决一条记录是否允许发往指定目的地（本机桌面 UI / MCP Agent / Notion 云端 / 外部 LLM），
杜绝列表、详情、Resources 与云端镜像各自写一套过滤条件导致受限内容绕过泄露。
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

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
      * 任意文本字段（标题、正文、标签、评语、证据地址、路径、旧版本等）触发 `is_blocked` 或 `not allow_cloud_sync` 一律禁止。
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
