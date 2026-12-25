"""MCP Server 显式 4 级权限模型（规范第 12 节）。

权限等级由低到高：
1. read                 : 只读检索与上下文查看
2. candidate_submission : 提交候选资产、版本验证证据、知识记录与项目会话
3. metadata_update      : 修改已有资产的描述性元数据与标签（绝不修改历史版本）
4. admin                : 触发受控后台任务（已注册目录扫描、Notion 同步等）

安全红线：
- 绝不向任何 MCP 权限等级开放无限制的资产删除、项目删除、原文件修改或任意代码执行。
"""

from __future__ import annotations

from enum import StrEnum

from app.core.audit import AuditManager
from app.core.exceptions import PermissionDeniedError, ValidationError


class MCPPermissionLevel(StrEnum):
    READ = "read"
    CANDIDATE_SUBMISSION = "candidate_submission"
    METADATA_UPDATE = "metadata_update"
    ADMIN = "admin"


_LEVEL_RANK: dict[MCPPermissionLevel, int] = {
    MCPPermissionLevel.READ: 10,
    MCPPermissionLevel.CANDIDATE_SUBMISSION: 20,
    MCPPermissionLevel.METADATA_UPDATE: 30,
    MCPPermissionLevel.ADMIN: 40,
}

class MCPProfile(StrEnum):
    READONLY = "readonly"
    CORE = "core"
    FULL = "full"


CORE_READONLY_TOOLS: tuple[str, ...] = (
    "pmos_brief",
    "pmos_search",
    "pmos_read",
)

CORE_PROFILE_TOOLS: tuple[str, ...] = (
    *CORE_READONLY_TOOLS,
    "pmos_propose",
)


CORE_TOOL_REQUIRED_PERMISSION: dict[str, MCPPermissionLevel] = {
    "pmos_brief": MCPPermissionLevel.READ,
    "pmos_search": MCPPermissionLevel.READ,
    "pmos_read": MCPPermissionLevel.READ,
    "pmos_propose": MCPPermissionLevel.CANDIDATE_SUBMISSION,
}


# 全部 39 个规范工具（full 兼容档位）的最低权限映射表
TOOL_REQUIRED_PERMISSION: dict[str, MCPPermissionLevel] = {
    # Search and Read (7)
    "search_assets": MCPPermissionLevel.READ,
    "get_asset": MCPPermissionLevel.READ,
    "search_projects": MCPPermissionLevel.READ,
    "get_project_context": MCPPermissionLevel.READ,
    "get_related_assets": MCPPermissionLevel.READ,
    "search_knowledge": MCPPermissionLevel.READ,
    "list_recent_assets": MCPPermissionLevel.READ,
    # Submission (4)
    "register_asset": MCPPermissionLevel.CANDIDATE_SUBMISSION,
    "record_validation": MCPPermissionLevel.CANDIDATE_SUBMISSION,
    "register_knowledge": MCPPermissionLevel.CANDIDATE_SUBMISSION,
    "update_asset_metadata": MCPPermissionLevel.METADATA_UPDATE,
    # Automation (4)
    "scan_source": MCPPermissionLevel.ADMIN,
    "get_job_status": MCPPermissionLevel.READ,
    "sync_notion": MCPPermissionLevel.ADMIN,
    "list_registered_sources": MCPPermissionLevel.READ,
    # Reuse (4)
    "find_reusable_components": MCPPermissionLevel.READ,
    "get_asset_usage_guide": MCPPermissionLevel.READ,
    "get_knowledge_context": MCPPermissionLevel.READ,
    "create_project_context": MCPPermissionLevel.CANDIDATE_SUBMISSION,
    # v2.0 Personal Memory OS Tools (15)
    "memory_search": MCPPermissionLevel.READ,
    "memory_read": MCPPermissionLevel.READ,
    "memory_create": MCPPermissionLevel.CANDIDATE_SUBMISSION,
    "memory_update": MCPPermissionLevel.METADATA_UPDATE,
    "memory_archive": MCPPermissionLevel.METADATA_UPDATE,
    "memory_rollback": MCPPermissionLevel.METADATA_UPDATE,
    "knowledge_search": MCPPermissionLevel.READ,
    "knowledge_read": MCPPermissionLevel.READ,
    "knowledge_create": MCPPermissionLevel.CANDIDATE_SUBMISSION,
    "knowledge_link": MCPPermissionLevel.CANDIDATE_SUBMISSION,
    "project_search": MCPPermissionLevel.READ,
    "project_read": MCPPermissionLevel.READ,
    "project_update": MCPPermissionLevel.METADATA_UPDATE,
    "daily_summary": MCPPermissionLevel.CANDIDATE_SUBMISSION,
    "weekly_review": MCPPermissionLevel.CANDIDATE_SUBMISSION,
    # People CRM Tools (5)
    "people_search": MCPPermissionLevel.READ,
    "people_read": MCPPermissionLevel.READ,
    "people_create": MCPPermissionLevel.CANDIDATE_SUBMISSION,
    "people_update": MCPPermissionLevel.METADATA_UPDATE,
    "people_add_interaction": MCPPermissionLevel.CANDIDATE_SUBMISSION,
}

# 明确受禁的高危破坏性操作名称（防误暴露断言用）
FORBIDDEN_DESTRUCTIVE_KEYWORDS: tuple[str, ...] = (
    "delete_",
    "remove_",
    "drop_",
    "purge_",
    "truncate_",
    "exec_",
    "run_shell",
    "modify_source_file",
)


def parse_mcp_profile(raw: str | MCPProfile) -> MCPProfile:
    if isinstance(raw, MCPProfile):
        return raw
    cleaned = raw.strip().lower()
    try:
        return MCPProfile(cleaned)
    except ValueError as exc:
        valid = ", ".join(p.value for p in MCPProfile)
        raise ValidationError(f"无效的 MCP profile {raw!r}，允许值: {valid}") from exc


def parse_permission_level(raw: str | MCPPermissionLevel) -> MCPPermissionLevel:
    if isinstance(raw, MCPPermissionLevel):
        return raw
    cleaned = raw.strip().lower()
    try:
        return MCPPermissionLevel(cleaned)
    except ValueError as exc:
        valid = ", ".join(lv.value for lv in MCPPermissionLevel)
        raise ValidationError(f"无效的 MCP 权限等级 {raw!r}，允许值: {valid}") from exc


class MCPPermissionPolicy:
    """校验当前 MCP 客户端会话是否有权调用指定工具，并记录越权审计。"""

    def __init__(
        self,
        level: MCPPermissionLevel,
        *,
        client_name: str = "mcp_client",
        audit: AuditManager | None = None,
    ) -> None:
        self.level = level
        self.client_name = client_name.strip() or "mcp_client"
        self._audit = audit

    @property
    def actor(self) -> str:
        return f"mcp:{self.client_name}"

    def is_allowed(self, tool_name: str) -> bool:
        required = TOOL_REQUIRED_PERMISSION.get(tool_name) or CORE_TOOL_REQUIRED_PERMISSION.get(tool_name)
        if required is None:
            return False
        return _LEVEL_RANK[self.level] >= _LEVEL_RANK[required]

    def enforce(self, tool_name: str) -> None:
        required = TOOL_REQUIRED_PERMISSION.get(tool_name) or CORE_TOOL_REQUIRED_PERMISSION.get(tool_name)
        if required is None:
            raise PermissionDeniedError(f"未知或受禁的 MCP 工具: {tool_name}")
        if _LEVEL_RANK[self.level] < _LEVEL_RANK[required]:
            if self._audit is not None:
                self._audit.record(
                    actor=self.actor,
                    action="mcp.permission_denied",
                    target_type="mcp_tool",
                    target_id=tool_name,
                    details={
                        "current_level": self.level.value,
                        "required_level": required.value,
                    },
                )
            raise PermissionDeniedError(
                f"MCP 客户端 '{self.client_name}' 当前权限为 '{self.level.value}'，"
                f"调用工具 '{tool_name}' 至少需要 '{required.value}' 权限"
            )
