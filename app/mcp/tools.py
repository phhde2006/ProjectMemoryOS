"""Project Memory OS MCP 核心工具服务层（规范第 12 节全部 19 个工具）。

职责划分：
- 所有工具均经由 MCPPermissionPolicy 显式权限校验。
- 所有写操作均执行严格输入校验、敏感内容筛查与审计记录。
- 所有长耗时操作（目录扫描、Notion 同步）均异步提交后台任务并立即返回 `job_id`。
- 绝不暴露无限制删除或破坏性操作；绝不直接修改用户原始项目文件。
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.classification.validation_manager import (
    ValidationEvidenceType,
    ValidationOutcome,
)
from app.core.container import MemoryOSRuntime
from app.core.exceptions import (
    EntityNotFoundError,
    PermissionDeniedError,
    SecurityPolicyError,
    ValidationError,
)
from app.core.facets import (
    AssetFacet,
    AssetScope,
    build_tagging_hint,
    build_user_attitude_caution,
    build_user_attitude_payload,
    compact_search_item,
    compute_asset_taxonomy,
    format_categorized_tag,
    is_bulk_archive_asset,
    parse_facet,
    parse_scope,
    parse_tag_spec,
    resolve_doc_path,
    user_rating_weight_delta,
)
from app.core.job_manager import JobType
from app.core.models import (
    AssetType,
    ImportMode,
    ProjectOrigin,
    ProjectStatus,
    SearchQuery,
    SecurityClassification,
    SourceType,
    ValidationStatus,
)
from app.mcp.builtin_skills import (
    get_builtin_skill_markdown as _get_builtin_skill_md,
    list_builtin_skills_payload,
)
from app.mcp.permissions import MCPPermissionLevel, MCPPermissionPolicy, parse_permission_level
from app.memory.models import (
    MemoryCategory,
    MemoryExpirationStatus,
    MemoryVerificationStatus,
)
from app.security.egress import EgressDestination, check_egress
from app.storage.cas import compute_file_sha256


def _parse_enum(enum_cls: type[Any], value: str | None, field_name: str) -> Any:
    if value is None or value == "":
        return None
    try:
        return enum_cls(value.strip().lower())
    except ValueError as exc:
        valid = ", ".join(m.value for m in enum_cls)
        raise ValidationError(f"字段 {field_name} 值 {value!r} 无效，允许值: {valid}") from exc


class PMOSMCPTools:
    """绑定单一 MemoryOSRuntime 与权限策略的 19 项 MCP 工具实现。"""

    def __init__(
        self,
        runtime: MemoryOSRuntime,
        *,
        permission_level: MCPPermissionLevel | str = MCPPermissionLevel.METADATA_UPDATE,
        client_name: str = "mcp_client",
    ) -> None:
        self._runtime = runtime
        from app.workbench.activity import observe
        observe(self, runtime)
        self._policy = MCPPermissionPolicy(
            parse_permission_level(permission_level),
            client_name=client_name,
            audit=runtime.audit,
        )
        # pmos_propose 幂等去重表：request_id -> (payload_hash, response_dict)
        self._proposal_cache: dict[str, tuple[str, dict[str, Any]]] = {}

    @property
    def permission_level(self) -> MCPPermissionLevel:
        return self._policy.level

    @property
    def client_name(self) -> str:
        return self._policy.client_name

    @property
    def actor(self) -> str:
        return self._policy.actor

    # =========================================================================
    # Group 1: Search and Read (7 tools)
    # =========================================================================

    def search_assets(
        self,
        *,
        query: str | None = None,
        exact_id: str | None = None,
        content_hash: str | None = None,
        exact_name: str | None = None,
        filename: str | None = None,
        project_id: str | None = None,
        project_name: str | None = None,
        tags: list[str] | None = None,
        any_tags: list[str] | None = None,
        exclude_tags: list[str] | None = None,
        asset_type: str | None = None,
        validation_status: str | None = None,
        min_reusability_score: float | None = None,
        min_user_rating: int | None = None,
        only_rated: bool = False,
        scope: str | None = None,
        facet: str | None = None,
        offset: int = 0,
        limit: int = 20,
        view: str = "index",
        include_facets: bool = True,
        sort_by: str = "relevance",
    ) -> dict[str, Any]:
        self._policy.enforce("search_assets")
        if limit < 1 or limit > 200:
            raise ValidationError("limit 必须在 1 到 200 之间")
        if offset < 0:
            raise ValidationError("offset 不能小于 0")
        if min_user_rating is not None and not (1 <= int(min_user_rating) <= 5):
            raise ValidationError("min_user_rating 必须在 1 到 5 之间")

        view_mode = (view or "index").strip().lower()
        if view_mode not in ("counts", "index", "full"):
            raise ValidationError("view 仅支持 'counts' | 'index' | 'full'")

        sort_mode = (sort_by or "relevance").strip().lower()
        if sort_mode not in ("relevance", "updated", "reusability", "rating", "verified", "name"):
            raise ValidationError("sort_by 仅支持 relevance/updated/reusability/rating/verified/name")

        # 精确查找或指定项目时若未显式限定 scope，默认穿透全库以免漏检
        has_exact_target = bool(exact_id or content_hash or exact_name or project_id or project_name)
        default_scope = AssetScope.ALL if has_exact_target else AssetScope.CURATED
        try:
            parsed_scope = parse_scope(scope, default=default_scope)
        except ValueError as exc:
            raise ValidationError("scope 仅支持 'curated' | 'ppt_library' | 'all'") from exc

        try:
            parsed_facet = parse_facet(facet)
        except ValueError as exc:
            valid = ", ".join(f.value for f in AssetFacet)
            raise ValidationError(f"facet 无效，允许值: {valid}") from exc

        sq = SearchQuery(
            text=query,
            exact_id=exact_id,
            content_hash=content_hash,
            exact_name=exact_name,
            filename=filename,
            project_id=project_id,
            project_name=project_name,
            tags=list(tags or []),
            any_tags=list(any_tags or []),
            exclude_tags=list(exclude_tags or []),
            asset_type=_parse_enum(AssetType, asset_type, "asset_type"),
            validation_status=_parse_enum(ValidationStatus, validation_status, "validation_status"),
            min_reusability_score=min_reusability_score,
            min_user_rating=min_user_rating,
            only_rated=bool(only_rated),
            exclude_restricted=True,
            scope=parsed_scope.value,
            facet=parsed_facet.value if parsed_facet else None,
            sort_by=sort_mode,
            limit=1 if view_mode == "counts" else limit,
            offset=0 if view_mode == "counts" else offset,
        )
        resp = self._runtime.search.search(sq)

        hint = ""
        if (
            resp.total_count == 0
            and parsed_scope == AssetScope.CURATED
            and not has_exact_target
        ):
            probe = self._runtime.search.search(
                sq.model_copy(update={"scope": AssetScope.PPT_LIBRARY.value, "limit": 1, "offset": 0})
            )
            if probe.total_count > 0:
                hint = (
                    f"核心精选库（scope='curated'）无匹配，但 PPT 大宗索引库有 {probe.total_count} 条命中；"
                    "如需复用模板请传入 scope='ppt_library' 或 scope='all'。"
                )

        # 统一出站安全过滤（阻断标题/正文/评语/标签命中受限词的条目）
        filtered_items = [
            it
            for it in resp.items
            if check_egress(
                self._runtime.screener,
                destination=EgressDestination.MCP_AGENT,
                texts=(it.asset_name, it.description, it.usage_instructions, it.user_attitude_note, *it.tags),
            ).allowed
        ]
        if len(filtered_items) != len(resp.items):
            resp = resp.model_copy(
                update={
                    "items": filtered_items,
                    "total_count": max(len(filtered_items), resp.total_count - (len(resp.items) - len(filtered_items))),
                }
            )

        if view_mode == "counts":
            out: dict[str, Any] = {
                "view": "counts",
                "scope": parsed_scope.value,
                "total_count": resp.total_count,
                "facet_counts": resp.facet_counts,
                "top_tags": resp.top_tags,
                "items": [],
            }
            if hint:
                out["hint"] = hint
            return out

        if view_mode == "full":
            full_dict = resp.model_dump()
            for raw_item, item_obj in zip(full_dict.get("items", []), resp.items):
                caution = build_user_attitude_caution(item_obj.user_rating, item_obj.user_attitude_note)
                if caution:
                    raw_item["attitude_warning"] = caution
            full_dict["view"] = "full"
            full_dict["scope"] = parsed_scope.value
            full_dict["returned_count"] = len(resp.items)
            full_dict["has_more"] = (offset + len(resp.items)) < resp.total_count
            if full_dict["has_more"]:
                full_dict["next_offset"] = offset + len(resp.items)
            if hint:
                full_dict["hint"] = hint
            return full_dict

        compact_items = [compact_search_item(item) for item in resp.items]
        has_more = (offset + len(compact_items)) < resp.total_count
        result: dict[str, Any] = {
            "view": "index",
            "scope": parsed_scope.value,
            "total_count": resp.total_count,
            "returned_count": len(compact_items),
            "offset": offset,
            "limit": limit,
            "has_more": has_more,
            "items": compact_items,
        }
        if has_more:
            result["next_offset"] = offset + len(compact_items)
        if include_facets:
            result["facet_counts"] = resp.facet_counts
            result["top_tags"] = resp.top_tags
        if hint:
            result["hint"] = hint
        else:
            result["hint"] = "以上为精简索引视图；如需路径、版本与完整说明，请对选中 asset_id 调用 get_asset 或 get_asset_usage_guide。"
        return result

    def _parse_asset_ref(self, raw_ref: str) -> tuple[str, str | None]:
        """解析 `pmos:asset/{id}/version/{vid}` 或裸 `asset_id` 为 `(asset_id, version_id)`。"""
        text = (raw_ref or "").strip()
        if text.startswith("pmos:asset/"):
            rest = text[len("pmos:asset/") :]
            if "/version/" in rest:
                aid, vid = rest.split("/version/", 1)
                return aid.strip(), vid.strip() or None
            return rest.strip(), None
        return text, None

    def get_asset(self, *, asset_id: str, version_id: str | None = None) -> dict[str, Any]:
        self._policy.enforce("get_asset")
        parsed_aid, parsed_vid = self._parse_asset_ref(asset_id)
        target_vid = version_id or parsed_vid
        asset = self._runtime.assets.get_asset(parsed_aid)
        if asset is None:
            raise EntityNotFoundError(f"资产不存在: {asset_id}")
        egress = check_egress(
            self._runtime.screener,
            destination=EgressDestination.MCP_AGENT,
            security_classification=asset.security_classification,
            texts=(
                asset.name,
                asset.description,
                asset.usage_instructions,
                asset.user_attitude_note,
                *[t.tag for t in asset.tags],
            ),
        )
        if not egress.allowed:
            raise EntityNotFoundError(f"资产不存在或无权访问: {asset_id}")
        versions = self._runtime.versions.list_versions(parsed_aid)
        selected_ver = None
        if target_vid:
            selected_ver = next((v for v in versions if v.id == target_vid), None)
            if selected_ver is None:
                raise EntityNotFoundError(f"资产 {parsed_aid} 不存在指定版本: {target_vid}")
        else:
            selected_ver = versions[-1] if versions else None
        validations = (
            self._runtime.validations.list_for_version(selected_ver.id)
            if selected_ver is not None
            else []
        )
        related = self._runtime.assets.get_related_assets(parsed_aid)
        return {
            "asset": asset.model_dump(),
            "ref": (
                f"pmos:asset/{asset.id}/version/{selected_ver.id}"
                if selected_ver is not None
                else f"pmos:asset/{asset.id}"
            ),
            "selected_version": selected_ver.model_dump() if selected_ver is not None else None,
            "user_attitude": build_user_attitude_payload(
                asset.user_rating,
                asset.user_attitude_note,
                asset.rated_at,
            ),
            "versions": [v.model_dump() for v in versions],
            "latest_version_validations": [r.model_dump() for r in validations],
            "related_assets": [rel.model_dump() for rel in related],
        }

    def search_projects(
        self,
        *,
        query: str | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        self._policy.enforce("search_projects")
        if limit < 1 or limit > 200:
            raise ValidationError("limit 必须在 1 到 200 之间")
        if query and query.strip():
            projects = self._runtime.projects.search_projects(query.strip(), limit=limit)
            parsed_status = _parse_enum(ProjectStatus, status, "status")
            if parsed_status is not None:
                projects = [p for p in projects if p.status == parsed_status]
        else:
            parsed_status = _parse_enum(ProjectStatus, status, "status")
            projects = self._runtime.projects.list_projects(status=parsed_status, limit=limit)
        return {
            "total_count": len(projects),
            "items": [p.model_dump() for p in projects],
        }

    def get_project_context(
        self,
        *,
        project_id: str,
        max_assets: int = 30,
        view: str = "index",
    ) -> dict[str, Any]:
        self._policy.enforce("get_project_context")
        project = self._runtime.projects.get_project(project_id)
        if project is None:
            raise EntityNotFoundError(f"项目不存在: {project_id}")

        # 从 SQL 查真实总量，避免把分页 limit 当作项目真实资产总数
        count_row = self._runtime.db.query_one(
            """
            SELECT
                COUNT(*) AS total_cnt,
                SUM(CASE WHEN validation_status = 'verified' THEN 1 ELSE 0 END) AS verified_cnt
            FROM assets
            WHERE project_id = ?
              AND security_classification IN ('public', 'internal')
            """,
            (project_id,),
        )
        total_assets = int(count_row["total_cnt"] or 0) if count_row else 0
        total_verified = int(count_row["verified_cnt"] or 0) if count_row else 0

        raw_assets = self._runtime.assets.list_assets(project_id=project_id, limit=max_assets)
        visible_assets = [
            a
            for a in raw_assets
            if check_egress(
                self._runtime.screener,
                destination=EgressDestination.MCP_AGENT,
                security_classification=a.security_classification,
                texts=(a.name, a.description, a.usage_instructions),
            ).allowed
        ]
        raw_knowledge = self._runtime.knowledge.list_knowledge(
            source_project_id=project_id, limit=20
        )
        visible_knowledge = [
            k
            for k in raw_knowledge
            if check_egress(
                self._runtime.screener,
                destination=EgressDestination.MCP_AGENT,
                texts=(k.title, k.content, k.applicable_conditions, k.limitations),
            ).allowed
        ]
        sessions = self._list_recent_sessions(project_id=project_id, limit=10)
        compact = (view or "index").strip().lower() != "full"
        if compact:
            assets_payload = [
                {
                    "id": a.id,
                    "name": a.name,
                    "asset_type": a.asset_type.value,
                    "validation_status": a.validation_status.value,
                    "current_version": a.current_version,
                    "user_rating": a.user_rating,
                    "summary": " ".join((a.description or "").split())[:140],
                }
                for a in visible_assets
            ]
            knowledge_payload = [
                {
                    "id": k.id,
                    "title": k.title,
                    "validation_status": k.validation_status.value,
                    "summary": " ".join((k.content or "").split())[:180],
                    "trust": "external" if k.validation_status != ValidationStatus.VERIFIED else "verified",
                    "use": "evidence_only",
                }
                for k in visible_knowledge
            ]
        else:
            assets_payload = [a.model_dump() for a in visible_assets]
            knowledge_payload = [k.model_dump() for k in visible_knowledge]

        return {
            "project": project.model_dump(),
            "asset_count": total_assets,
            "total_asset_count": total_assets,
            "returned_asset_count": len(assets_payload),
            "verified_asset_count": total_verified,
            "assets": assets_payload,
            "knowledge": knowledge_payload,
            "recent_agent_sessions": sessions,
            "view": "index" if compact else "full",
        }

    def get_related_assets(self, *, asset_id: str) -> dict[str, Any]:
        self._policy.enforce("get_related_assets")
        if self._runtime.assets.get_asset(asset_id) is None:
            raise EntityNotFoundError(f"资产不存在: {asset_id}")
        related = self._runtime.assets.get_related_assets(asset_id)
        return {
            "asset_id": asset_id,
            "total_count": len(related),
            "items": [r.model_dump() for r in related],
        }

    def search_knowledge(
        self,
        *,
        query: str = "",
        source_project_id: str | None = None,
        validation_status: str | None = None,
        limit: int = 30,
        view: str = "index",
    ) -> dict[str, Any]:
        self._policy.enforce("search_knowledge")
        if limit < 1 or limit > 200:
            raise ValidationError("limit 必须在 1 到 200 之间")
        parsed_status = _parse_enum(ValidationStatus, validation_status, "validation_status")
        if query and query.strip():
            records = self._runtime.knowledge.search_knowledge(
                query.strip(),
                source_project_id=source_project_id,
                validation_status=parsed_status,
                limit=limit,
            )
        else:
            records = self._runtime.knowledge.list_knowledge(
                source_project_id=source_project_id,
                validation_status=parsed_status,
                limit=limit,
            )
        visible = [
            r
            for r in records
            if check_egress(
                self._runtime.screener,
                destination=EgressDestination.MCP_AGENT,
                texts=(r.title, r.content, r.applicable_conditions, r.limitations),
            ).allowed
        ]
        compact = (view or "index").strip().lower() != "full"
        items: list[dict[str, Any]] = []
        for r in visible:
            trust = "verified" if r.validation_status == ValidationStatus.VERIFIED else "external"
            if compact:
                items.append(
                    {
                        "id": r.id,
                        "ref": f"pmos:knowledge/{r.id}/rev/{r.current_revision}",
                        "title": r.title,
                        "knowledge_type": r.knowledge_type,
                        "source_project_id": r.source_project_id,
                        "validation_status": r.validation_status.value,
                        "confidence": r.confidence,
                        "summary": " ".join((r.content or "").split())[:240],
                        "trust": trust,
                        "use": "evidence_only",
                    }
                )
            else:
                d = r.model_dump()
                d["trust"] = trust
                d["use"] = "evidence_only"
                items.append(d)
        return {
            "total_count": len(items),
            "returned_count": len(items),
            "view": "index" if compact else "full",
            "items": items,
        }

    def list_recent_assets(
        self,
        *,
        limit: int = 20,
        project_id: str | None = None,
        asset_type: str | None = None,
    ) -> dict[str, Any]:
        self._policy.enforce("list_recent_assets")
        if limit < 1 or limit > 200:
            raise ValidationError("limit 必须在 1 到 200 之间")
        parsed_type = _parse_enum(AssetType, asset_type, "asset_type")
        items = self._runtime.assets.list_assets(
            project_id=project_id,
            asset_type=parsed_type,
            limit=limit,
        )
        return {
            "total_count": len(items),
            "items": [a.model_dump() for a in items],
        }

    # =========================================================================
    # Group 2: Submission (4 tools)
    # =========================================================================

    def register_asset(
        self,
        *,
        name: str | None = None,
        asset_type: str = "other",
        description: str = "",
        project_id: str | None = None,
        file_path: str | None = None,
        content: str | None = None,
        source_location: str = "",
        usage_instructions: str = "",
        tags: list[str] | None = None,
        reusability_score: float = 0.0,
        user_rating: int | None = None,
        user_attitude_note: str = "",
        mark_as_candidate: bool = True,
        import_mode: str = "managed_copy",
    ) -> dict[str, Any]:
        """由 Agent 提交候选资产（严格敏感筛查，绝不绕过证据自封 verified；评分仅按用户口头表态代记）。"""
        self._policy.enforce("register_asset")
        has_file = bool(file_path and file_path.strip())
        has_content = content is not None
        if not has_file and not has_content:
            raise ValidationError("register_asset 必须提供 file_path 或 content 之一")
        if has_file and has_content:
            raise ValidationError("register_asset 不能同时提供 file_path 与 content")
        if user_rating is not None:
            raise PermissionDeniedError(
                "主观权重星级（user_rating）仅允许本人在桌面端确认，外部 MCP 不可直接写入星级"
            )
        if not (0.0 <= reusability_score <= 100.0):
            raise ValidationError("reusability_score 必须在 0.0 到 100.0 之间")
        if user_attitude_note.strip():
            note_screen = self._runtime.screener.screen_text(user_attitude_note)
            if note_screen.is_blocked:
                raise SecurityPolicyError(
                    f"态度评语中检测到敏感凭据，已阻止录入: {', '.join(note_screen.findings)}"
                )
        self._screen_tag_list(tags)

        parsed_type: AssetType = _parse_enum(AssetType, asset_type, "asset_type") or AssetType.OTHER
        parsed_mode: ImportMode = (
            _parse_enum(ImportMode, import_mode, "import_mode") or ImportMode.MANAGED_COPY
        )
        # 安全红线：Agent 提交未附带独立验证证据时，只能标记为 candidate 或 unverified
        initial_status = (
            ValidationStatus.CANDIDATE if mark_as_candidate else ValidationStatus.UNVERIFIED
        )

        if has_file:
            assert file_path is not None
            target = Path(file_path).expanduser()
            screen = self._runtime.screener.screen_file(target)
            if screen.is_blocked:
                self._runtime.audit.record(
                    actor=self.actor,
                    action="mcp.register_asset.blocked_sensitive",
                    target_type="path",
                    target_id=str(target),
                    details={"findings": screen.findings},
                )
                raise SecurityPolicyError(
                    f"检测到敏感文件或凭据，已阻止录入: {', '.join(screen.findings)}"
                )
            sec_cls = (
                screen.classification
                if screen.classification == SecurityClassification.RESTRICTED
                else SecurityClassification.INTERNAL
            )
            result = self._runtime.assets.import_file(
                target,
                name=name,
                project_id=project_id,
                asset_type=parsed_type,
                description=description,
                source_type=SourceType.AGENT_SUBMISSION,
                import_mode=parsed_mode,
                validation_status=initial_status,
                reusability_score=reusability_score,
                user_rating=user_rating,
                user_attitude_note=user_attitude_note,
                security_classification=sec_cls,
                usage_instructions=usage_instructions,
                tags=tags,
                change_description=f"MCP Agent ({self.client_name}) 提交资产",
                actor=self.actor,
            )
        else:
            assert content is not None
            cleaned_name = (name or "").strip()
            if not cleaned_name:
                raise ValidationError("使用 content 提交资产时必须提供非空 name")
            screen = self._runtime.screener.screen_text(content)
            if screen.is_blocked:
                self._runtime.audit.record(
                    actor=self.actor,
                    action="mcp.register_asset.blocked_sensitive",
                    target_type="inline_content",
                    target_id=cleaned_name,
                    details={"findings": screen.findings},
                )
                raise SecurityPolicyError(
                    f"检测到敏感凭据或密钥内容，已阻止录入: {', '.join(screen.findings)}"
                )
            sec_cls = (
                screen.classification
                if screen.classification == SecurityClassification.RESTRICTED
                else SecurityClassification.INTERNAL
            )
            result = self._runtime.assets.import_bytes(
                content.encode("utf-8"),
                name=cleaned_name,
                project_id=project_id,
                asset_type=parsed_type,
                description=description,
                source_type=SourceType.AGENT_SUBMISSION,
                source_location=source_location,
                validation_status=initial_status,
                reusability_score=reusability_score,
                user_rating=user_rating,
                user_attitude_note=user_attitude_note,
                security_classification=sec_cls,
                usage_instructions=usage_instructions,
                tags=tags,
                change_description=f"MCP Agent ({self.client_name}) 提交内联资产",
                actor=self.actor,
            )

        payload = result.model_dump()
        tag_hint = build_tagging_hint(tags, entity_kind="asset")
        if tag_hint:
            payload["tagging_hint"] = tag_hint
        return payload

    def record_validation(
        self,
        *,
        asset_id: str,
        validation_type: str,
        result: str,
        asset_version_id: str | None = None,
        expected_content_hash: str | None = None,
        evidence_uri: str = "",
        environment: str = "",
        details: str = "",
    ) -> dict[str, Any]:
        self._policy.enforce("record_validation")
        asset = self._runtime.assets.get_asset(asset_id)
        if asset is None:
            raise EntityNotFoundError(f"资产不存在: {asset_id}")

        parsed_vtype: ValidationEvidenceType = _parse_enum(
            ValidationEvidenceType, validation_type, "validation_type"
        )
        parsed_outcome: ValidationOutcome = _parse_enum(ValidationOutcome, result, "result")
        if parsed_vtype is None or parsed_outcome is None:
            raise ValidationError("validation_type 与 result 均为必填项")

        # P0-02 硬约束 1：必须显式绑定精确 asset_version_id，绝不替提交者猜测最新版本
        if not asset_version_id or not str(asset_version_id).strip():
            raise ValidationError(
                "record_validation 必须显式提供 asset_version_id，禁止省略版本以防跨版本误标验证状态"
            )

        ver = self._runtime.versions.get_version_by_id(asset_version_id.strip())
        if ver is None or ver.asset_id != asset_id:
            raise EntityNotFoundError(f"资产 {asset_id} 不存在指定版本: {asset_version_id}")
        target_version_id = ver.id

        # P0-02 硬约束 2：禁止空证据自封 passed
        has_evidence = bool(evidence_uri.strip() or details.strip())
        if parsed_outcome == ValidationOutcome.PASSED and not has_evidence:
            raise ValidationError(
                "提交 passed 验证结果必须提供可核查证据（evidence_uri 或具体验证观察 details），严禁空证据自封 verified"
            )

        # P0-02 硬约束 3：防同一提交者给自己的同一版本完成独立验证自证
        is_self_attestation = (
            asset.source_type == SourceType.AGENT_SUBMISSION
            and self.client_name in (ver.change_description or "")
        )
        allow_auto_promote = not is_self_attestation

        record, computed = self._runtime.validations.record_validation(
            asset_version_id=target_version_id,
            validation_type=parsed_vtype,
            result=parsed_outcome,
            evidence_uri=evidence_uri,
            environment=environment,
            details=details,
            expected_content_hash=expected_content_hash,
            allow_auto_promote=allow_auto_promote,
            actor=self.actor,
        )
        return {
            "asset_id": asset_id,
            "asset_version_id": target_version_id,
            "content_hash": ver.content_hash,
            "computed_status": computed.value,
            "self_attestation_restricted": is_self_attestation,
            "record": record.model_dump(),
        }

    def register_knowledge(
        self,
        *,
        title: str,
        content: str,
        source_project_id: str | None = None,
        source_asset_ids: list[str] | None = None,
        confidence: float = 0.6,
        applicable_conditions: str = "",
        limitations: str = "",
    ) -> dict[str, Any]:
        """提交可复用技术知识（遵循规范第 7.5 节：Agent 提交的知识绝不自动标为 verified）。"""
        self._policy.enforce("register_knowledge")
        screen = self._runtime.screener.screen_text(f"{title}\n{content}")
        if screen.is_blocked:
            self._runtime.audit.record(
                actor=self.actor,
                action="mcp.register_knowledge.blocked_sensitive",
                target_type="knowledge",
                target_id=title[:80],
                details={"findings": screen.findings},
            )
            raise SecurityPolicyError(
                f"知识内容包含敏感凭据或密钥特征，已拒绝录入: {', '.join(screen.findings)}"
            )

        rec = self._runtime.knowledge.create_knowledge(
            title=title,
            content=content,
            source_project_id=source_project_id,
            source_asset_ids=source_asset_ids,
            confidence=confidence,
            validation_status=ValidationStatus.UNVERIFIED,
            applicable_conditions=applicable_conditions,
            limitations=limitations,
            ai_generated=True,
            actor=self.actor,
        )
        return rec.model_dump()

    def update_asset_metadata(
        self,
        *,
        asset_id: str,
        name: str | None = None,
        description: str | None = None,
        project_id: str | None = None,
        asset_type: str | None = None,
        reusability_score: float | None = None,
        user_rating: int | None = None,
        user_attitude_note: str | None = None,
        clear_user_rating: bool = False,
        usage_instructions: str | None = None,
        add_tags: list[str] | None = None,
        remove_tags: list[str] | None = None,
        replace_tags: list[str] | None = None,
    ) -> dict[str, Any]:
        """更新资产描述性元数据、分类标签、用户权重评分（1~5 星）与态度评语（严禁篡改历史版本，评分仅按用户口头表态代记）。"""
        self._policy.enforce("update_asset_metadata")
        if user_rating is not None or clear_user_rating:
            raise PermissionDeniedError(
                "主观权重星级（user_rating）仅允许本人在桌面端确认或清空，外部 MCP 不可直接修改星级"
            )
        if user_attitude_note is not None and user_attitude_note.strip():
            note_screen = self._runtime.screener.screen_text(user_attitude_note)
            if note_screen.is_blocked:
                raise SecurityPolicyError(
                    f"态度评语中检测到敏感凭据，已拒绝写入: {', '.join(note_screen.findings)}"
                )
        self._screen_tag_list(add_tags)
        self._screen_tag_list(replace_tags)
        parsed_type = _parse_enum(AssetType, asset_type, "asset_type")
        updated = self._runtime.assets.update_metadata(
            asset_id,
            name=name,
            description=description,
            project_id=project_id,
            asset_type=parsed_type,
            reusability_score=reusability_score,
            user_rating=user_rating,
            user_attitude_note=user_attitude_note,
            clear_user_rating=clear_user_rating,
            usage_instructions=usage_instructions,
            actor=self.actor,
        )
        tags_changed = False
        if replace_tags is not None:
            self._runtime.assets.set_tags(asset_id, replace_tags, actor=self.actor)
            tags_changed = True
        else:
            if remove_tags:
                self._runtime.assets.remove_tags(asset_id, remove_tags, actor=self.actor)
                tags_changed = True
            if add_tags:
                self._runtime.assets.add_tags(asset_id, add_tags, actor=self.actor)
                tags_changed = True
        if tags_changed:
            refreshed = self._runtime.assets.get_asset(asset_id)
            assert refreshed is not None
            updated = refreshed
        payload = updated.model_dump()
        payload["user_attitude"] = build_user_attitude_payload(
            updated.user_rating,
            updated.user_attitude_note,
            updated.rated_at,
        )
        return payload

    # =========================================================================
    # Group 3: Automation (4 tools)
    # =========================================================================

    def scan_source(
        self,
        *,
        source_id: str | None = None,
        incremental: bool = True,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """异步触发已注册本地目录扫描，立即返回 job_id（绝不阻塞）。"""
        self._policy.enforce("scan_source")
        if source_id is not None:
            src = self._runtime.sources.get_source(source_id)
            if src is None:
                raise EntityNotFoundError(f"未找到已注册数据源，拒绝扫描: {source_id}")
            if not src.enabled:
                raise ValidationError(f"数据源已暂停，无法扫描: {src.source_location}")

        job_type = (
            JobType.INCREMENTAL_SCAN if incremental else JobType.INITIAL_DIRECTORY_SCAN
        )
        job = self._runtime.jobs.submit_job(
            job_type,
            payload={"source_id": source_id, "actor": self.actor},
            idempotency_key=idempotency_key,
            actor=self.actor,
        )
        return {
            "job_id": job.id,
            "job_type": job.job_type.value,
            "status": job.status.value,
            "message": "扫描任务已提交至持久化后台队列，请使用 get_job_status 查询进度",
        }

    def get_job_status(self, *, job_id: str) -> dict[str, Any]:
        self._policy.enforce("get_job_status")
        job = self._runtime.jobs.get_job(job_id)
        if job is None:
            raise EntityNotFoundError(f"后台任务不存在: {job_id}")
        return job.model_dump()

    def sync_notion(
        self,
        *,
        full_sync: bool = False,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """异步提交 Notion 云端镜像同步任务，立即返回 job_id。"""
        self._policy.enforce("sync_notion")
        job = self._runtime.jobs.submit_job(
            JobType.NOTION_SYNC,
            payload={"full_sync": full_sync, "actor": self.actor},
            idempotency_key=idempotency_key,
            actor=self.actor,
        )
        return {
            "job_id": job.id,
            "job_type": job.job_type.value,
            "status": job.status.value,
            "message": "Notion 同步任务已提交至后台队列，请使用 get_job_status 查询执行结果",
        }

    def list_registered_sources(self, *, enabled_only: bool = False) -> dict[str, Any]:
        self._policy.enforce("list_registered_sources")
        sources = self._runtime.sources.list_sources(enabled_only=enabled_only)
        return {
            "total_count": len(sources),
            "items": [s.model_dump() for s in sources],
        }

    # =========================================================================
    # Group 4: Reuse (4 tools)
    # =========================================================================

    def find_reusable_components(
        self,
        *,
        query: str | None = None,
        asset_type: str | None = None,
        min_reusability_score: float = 50.0,
        verified_only: bool = False,
        scope: str = "curated",
        include_caution: bool = False,
        limit: int = 20,
    ) -> dict[str, Any]:
        self._policy.enforce("find_reusable_components")
        if limit < 1 or limit > 200:
            raise ValidationError("limit 必须在 1 到 200 之间")
        parsed_scope = parse_scope(scope, default=AssetScope.CURATED)
        sq = SearchQuery(
            text=query,
            asset_type=_parse_enum(AssetType, asset_type, "asset_type"),
            validation_status=ValidationStatus.VERIFIED if verified_only else None,
            min_reusability_score=min_reusability_score,
            exclude_restricted=True,
            exclude_caution=not include_caution,
            scope=parsed_scope.value,
            limit=limit,
        )
        resp = self._runtime.search.search(sq)
        visible_items = [
            it
            for it in resp.items
            if check_egress(
                self._runtime.screener,
                destination=EgressDestination.MCP_AGENT,
                texts=(it.asset_name, it.description, it.usage_instructions, it.user_attitude_note, *it.tags),
            ).allowed
        ]
        # 优先排序：用户权重正向优先、避雷(1★)垫底；其次按验证状态与复用分降序
        priority = {
            ValidationStatus.VERIFIED: 3,
            ValidationStatus.PARTIALLY_VERIFIED: 2,
            ValidationStatus.UNVERIFIED: 1,
            ValidationStatus.CANDIDATE: 0,
        }
        sorted_items = sorted(
            visible_items,
            key=lambda it: (
                0 if it.user_rating == 1 else 1,
                user_rating_weight_delta(it.user_rating),
                priority.get(it.validation_status, -1),
                it.reusability_info.score,
                it.rank_score,
            ),
            reverse=True,
        )
        dumped_items: list[dict[str, Any]] = []
        for it in sorted_items:
            row = it.model_dump()
            caution = build_user_attitude_caution(it.user_rating, it.user_attitude_note)
            if caution:
                row["attitude_warning"] = caution
            dumped_items.append(row)
        return {
            "total_count": len(dumped_items),
            "scope": parsed_scope.value,
            "verified_only": verified_only,
            "min_reusability_score": min_reusability_score,
            "items": dumped_items,
        }

    def get_asset_usage_guide(self, *, asset_id: str, version_id: str | None = None) -> dict[str, Any]:
        self._policy.enforce("get_asset_usage_guide")
        parsed_aid, parsed_vid = self._parse_asset_ref(asset_id)
        target_vid = version_id or parsed_vid
        asset = self._runtime.assets.get_asset(parsed_aid)
        if asset is None:
            raise EntityNotFoundError(f"资产不存在: {asset_id}")
        egress = check_egress(
            self._runtime.screener,
            destination=EgressDestination.MCP_AGENT,
            security_classification=asset.security_classification,
            texts=(
                asset.name,
                asset.description,
                asset.usage_instructions,
                asset.user_attitude_note,
                *[t.tag for t in asset.tags],
            ),
        )
        if not egress.allowed:
            raise EntityNotFoundError(f"资产不存在或无权访问: {asset_id}")
        if target_vid:
            selected_ver = self._runtime.versions.get_version_by_id(target_vid)
            if selected_ver is None or selected_ver.asset_id != parsed_aid:
                raise EntityNotFoundError(f"资产 {parsed_aid} 不存在指定版本: {target_vid}")
        else:
            selected_ver = self._runtime.versions.get_latest_version(parsed_aid)
        validations = (
            self._runtime.validations.list_for_version(selected_ver.id)
            if selected_ver is not None
            else []
        )
        related = self._runtime.assets.get_related_assets(parsed_aid)
        linked_knowledge = self._find_knowledge_by_asset(parsed_aid)
        project = (
            self._runtime.projects.get_project(asset.project_id)
            if asset.project_id is not None
            else None
        )
        return {
            "asset_id": asset.id,
            "ref": (
                f"pmos:asset/{asset.id}/version/{selected_ver.id}"
                if selected_ver is not None
                else f"pmos:asset/{asset.id}"
            ),
            "asset_name": asset.name,
            "description": asset.description,
            "asset_type": asset.asset_type.value,
            "project": project.model_dump() if project else None,
            "validation_status": (
                self._runtime.validations.get_version_status(selected_ver.id)
                if selected_ver is not None
                else asset.validation_status.value
            ),
            "reusability_score": asset.reusability_score,
            "user_rating": asset.user_rating,
            "user_attitude_note": asset.user_attitude_note,
            "rated_at": asset.rated_at,
            "user_attitude": build_user_attitude_payload(
                asset.user_rating,
                asset.user_attitude_note,
                asset.rated_at,
            ),
            "source_location": asset.source_location,
            "storage_location": asset.storage_location,
            "usage_instructions": asset.usage_instructions,
            "tags": [t.tag for t in asset.tags],
            "latest_version": selected_ver.model_dump() if selected_ver else None,
            "validation_evidences": [v.model_dump() for v in validations],
            "related_assets": [r.model_dump() for r in related],
            "linked_knowledge": linked_knowledge,
        }

    def get_knowledge_context(
        self,
        *,
        topic: str = "",
        project_id: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        self._policy.enforce("get_knowledge_context")
        if topic.strip():
            records = self._runtime.knowledge.search_knowledge(topic.strip(), limit=limit)
            if project_id:
                records = [r for r in records if r.source_project_id == project_id]
        else:
            records = self._runtime.knowledge.list_knowledge(
                source_project_id=project_id, limit=limit
            )

        referenced_assets: dict[str, dict[str, Any]] = {}
        for rec in records:
            for aid in rec.source_asset_ids:
                if aid not in referenced_assets:
                    asset = self._runtime.assets.get_asset(aid)
                    if asset is not None:
                        referenced_assets[aid] = {
                            "asset_id": asset.id,
                            "name": asset.name,
                            "asset_type": asset.asset_type.value,
                            "validation_status": asset.validation_status.value,
                            "source_location": asset.source_location,
                        }

        return {
            "topic": topic,
            "project_id": project_id,
            "total_count": len(records),
            "knowledge_items": [r.model_dump() for r in records],
            "referenced_assets": list(referenced_assets.values()),
        }

    def create_project_context(
        self,
        *,
        project_name: str,
        description: str = "",
        project_type: str = "general",
        tech_stack: list[str] | None = None,
        session_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """创建或复用项目并记录 Agent 会话，同时返回可复用资产推荐上下文。"""
        self._policy.enforce("create_project_context")
        cleaned_name = project_name.strip()
        if not cleaned_name:
            raise ValidationError("project_name 不能为空")

        existing = self._runtime.projects.get_project_by_name(cleaned_name)
        created_new = False
        if existing is not None:
            project = existing
        else:
            project = self._runtime.projects.create_project(
                name=cleaned_name,
                description=description,
                project_type=project_type,
                tech_stack=list(tech_stack or []),
                status=ProjectStatus.ACTIVE,
                origin=ProjectOrigin.AGENT,
                actor=self.actor,
            )
            created_new = True

        session_id = self._record_agent_session(
            project_id=project.id,
            metadata=session_metadata or {},
        )
        project_assets = self._runtime.assets.list_assets(project_id=project.id, limit=30)
        knowledge_items = self._runtime.knowledge.list_knowledge(
            source_project_id=project.id, limit=20
        )
        # 基于技术栈关键词推荐跨项目高复用组件
        recommendations: list[dict[str, Any]] = []
        search_terms = " ".join(tech_stack or []) or project_type
        if search_terms.strip():
            rec_resp = self._runtime.search.search(
                SearchQuery(text=search_terms, min_reusability_score=50.0, limit=10)
            )
            recommendations = [it.model_dump() for it in rec_resp.items]

        return {
            "session_id": session_id,
            "agent_name": self.client_name,
            "created_new_project": created_new,
            "project": project.model_dump(),
            "project_assets": [a.model_dump() for a in project_assets],
            "project_knowledge": [k.model_dump() for k in knowledge_items],
            "recommended_reusable_assets": recommendations,
        }

    # =========================================================================
    # Internal helpers
    # =========================================================================

    def _record_agent_session(self, *, project_id: str, metadata: dict[str, Any]) -> str:
        session_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        meta_json = json.dumps(metadata, ensure_ascii=False, default=str)

        def _insert(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO agent_sessions (id, agent_name, project_id, session_metadata, started_at, ended_at)
                VALUES (?, ?, ?, ?, ?, NULL)
                """,
                (session_id, self.client_name, project_id, meta_json, now),
            )
            self._runtime.audit.record_in_tx(
                conn,
                actor=self.actor,
                action="agent_session.create",
                target_type="project",
                target_id=project_id,
                details={"session_id": session_id, "agent_name": self.client_name},
            )

        self._runtime.db.write_transaction(_insert)
        return session_id

    def _list_recent_sessions(self, *, project_id: str, limit: int = 10) -> list[dict[str, Any]]:
        rows = self._runtime.db.query_all(
            """
            SELECT id, agent_name, project_id, session_metadata, started_at, ended_at
            FROM agent_sessions
            WHERE project_id = ?
            ORDER BY started_at DESC
            LIMIT ?
            """,
            (project_id, limit),
        )
        return [
            {
                "id": r["id"],
                "agent_name": r["agent_name"],
                "project_id": r["project_id"],
                "session_metadata": json.loads(r["session_metadata"] or "{}"),
                "started_at": r["started_at"],
                "ended_at": r["ended_at"],
            }
            for r in rows
        ]

    def _find_knowledge_by_asset(self, asset_id: str) -> list[dict[str, Any]]:
        rows = self._runtime.db.query_all(
            """
            SELECT k.id, k.title, k.validation_status, k.confidence, k.applicable_conditions
            FROM knowledge k
            JOIN knowledge_assets ka ON ka.knowledge_id = k.id
            WHERE ka.asset_id = ?
            ORDER BY k.updated_at DESC
            LIMIT 20
            """,
            (asset_id,),
        )
        return [
            {
                "id": r["id"],
                "title": r["title"],
                "validation_status": r["validation_status"],
                "confidence": float(r["confidence"]),
                "applicable_conditions": r["applicable_conditions"],
            }
            for r in rows
        ]

    # =========================================================================
    # Group 5: Personal Memory OS 2.0 Tools (15 tools)
    # =========================================================================

    def memory_search(
        self,
        *,
        query: str = "",
        category: str | None = None,
        verification_status: str | None = None,
        expiration_status: str | None = None,
        min_confidence: float | None = None,
        include_inactive: bool = False,
        limit: int = 30,
        view: str = "index",
    ) -> dict[str, Any]:
        self._policy.enforce("memory_search")
        if limit < 1 or limit > 200:
            raise ValidationError("limit 必须在 1 到 200 之间")
        parsed_cat = _parse_enum(MemoryCategory, category, "category")
        parsed_ver = _parse_enum(MemoryVerificationStatus, verification_status, "verification_status")
        parsed_exp = _parse_enum(MemoryExpirationStatus, expiration_status, "expiration_status")
        raw_items = self._runtime.memories.search_memories(
            query=query,
            category=parsed_cat,
            verification_status=parsed_ver,
            expiration_status=parsed_exp,
            min_confidence=min_confidence,
            include_inactive=include_inactive,
            limit=limit,
        )
        # 统一出站过滤：标题、正文、标签任一命中受限规则即不可流向外部 Agent
        items = [
            m
            for m in raw_items
            if check_egress(
                self._runtime.screener,
                destination=EgressDestination.MCP_AGENT,
                texts=(m.title, m.content, *m.tags),
            ).allowed
        ]
        compact = (view or "index").strip().lower() != "full"
        out_items: list[dict[str, Any]] = []
        for m in items:
            if compact:
                out_items.append(
                    {
                        "memory_id": m.memory_id,
                        "ref": f"pmos:memory/{m.memory_id}/rev/{m.current_revision}",
                        "title": m.title,
                        "category": m.category.value,
                        "verification_status": m.verification_status.value,
                        "verification_grade": m.verification_grade,
                        "expiration_status": m.expiration_status.value,
                        "confidence": m.confidence,
                        "tags": m.tags[:6],
                        "summary": " ".join((m.content or "").split())[:220],
                        "updated_at": m.updated_at,
                    }
                )
            else:
                out_items.append({**m.model_dump(), "verification_grade": m.verification_grade})
        return {
            "total_count": len(out_items),
            "returned_count": len(out_items),
            "view": "index" if compact else "full",
            "items": out_items,
        }

    def memory_read(
        self,
        *,
        memory_id: str,
        include_revisions: bool = True,
    ) -> dict[str, Any]:
        self._policy.enforce("memory_read")
        bundle = self._runtime.memories.trace_provenance(memory_id)
        m = bundle.memory
        if not check_egress(
            self._runtime.screener,
            destination=EgressDestination.MCP_AGENT,
            texts=(m.title, m.content, *m.tags),
        ).allowed:
            raise EntityNotFoundError(f"记忆不存在或受出站策略保护: {memory_id}")
        data = bundle.model_dump()
        data["memory"]["verification_grade"] = m.verification_grade
        if not include_revisions:
            data["revisions"] = []
        return data

    def memory_create(
        self,
        *,
        content: str,
        category: str,
        title: str = "",
        source_id: str = "",
        confidence: float = 0.65,
        verification_status: str = "ai_inferred",
        related_memory_ids: list[str] | None = None,
        tags: list[str] | None = None,
        user_authorized: bool = False,
    ) -> dict[str, Any]:
        self._policy.enforce("memory_create")
        parsed_cat = _parse_enum(MemoryCategory, category, "category")
        if parsed_cat is None:
            raise ValidationError("category 不能为空，允许值: identity, goals, preferences, experiences, decisions")
        parsed_ver = (
            _parse_enum(MemoryVerificationStatus, verification_status, "verification_status")
            or MemoryVerificationStatus.AI_INFERRED
        )
        self._screen_tag_list(tags)
        rec = self._runtime.memories.create_memory(
            title=title,
            content=content,
            category=parsed_cat,
            source_id=source_id,
            confidence=confidence,
            verification_status=parsed_ver,
            related_memory_ids=related_memory_ids,
            tags=tags,
            is_ai_inferred=(parsed_ver == MemoryVerificationStatus.AI_INFERRED),
            explicit_user_confirmation=False,
            actor=self.actor,
        )
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            self._runtime.vault.write_memory_note(rec)
            self._runtime.vault.refresh_homepage()
        payload = {
            **rec.model_dump(),
            "verification_grade": rec.verification_grade,
            "undo_hint": f"可通过 memory_rollback(memory_id='{rec.memory_id}', target_revision=1) 或归档操作恢复",
        }
        tag_hint = build_tagging_hint(tags, entity_kind="memory")
        if tag_hint:
            payload["tagging_hint"] = tag_hint
        return payload

    def memory_update(
        self,
        *,
        memory_id: str,
        title: str | None = None,
        content: str | None = None,
        category: str | None = None,
        confidence: float | None = None,
        expiration_status: str | None = None,
        related_memory_ids: list[str] | None = None,
        tags: list[str] | None = None,
        reason: str = "MCP Agent 更新记忆",
        user_authorized: bool = False,
    ) -> dict[str, Any]:
        self._policy.enforce("memory_update")
        parsed_cat = _parse_enum(MemoryCategory, category, "category")
        parsed_exp = _parse_enum(MemoryExpirationStatus, expiration_status, "expiration_status")
        res = self._runtime.memories.update_memory(
            memory_id,
            title=title,
            content=content,
            category=parsed_cat,
            confidence=confidence,
            expiration_status=parsed_exp,
            related_memory_ids=related_memory_ids,
            tags=tags,
            change_reason=reason,
            explicit_user_confirmation=False,
            queue_approval_if_protected=True,
            actor=self.actor,
        )
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            self._runtime.vault.write_memory_note(res.memory)
            self._runtime.vault.refresh_homepage()
        return res.model_dump()

    def memory_archive(
        self,
        *,
        memory_id: str,
        mode: str = "archived",
        reason: str = "MCP Agent 归档记忆",
        user_authorized: bool = False,
    ) -> dict[str, Any]:
        self._policy.enforce("memory_archive")
        parsed_mode = _parse_enum(MemoryExpirationStatus, mode, "mode") or MemoryExpirationStatus.ARCHIVED
        res = self._runtime.memories.archive_memory(
            memory_id,
            mode=parsed_mode,
            reason=reason,
            explicit_user_confirmation=False,
            queue_approval_if_protected=True,
            actor=self.actor,
        )
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            self._runtime.vault.write_memory_note(res.memory)
            self._runtime.vault.refresh_homepage()
        return res.model_dump()

    def memory_rollback(
        self,
        *,
        memory_id: str,
        target_revision: int,
    ) -> dict[str, Any]:
        """将指定个人记忆撤销/回滚至历史修订版本。"""
        self._policy.enforce("memory_rollback")
        if target_revision < 1:
            raise ValidationError("target_revision 必须 >= 1")
        res = self._runtime.memories.rollback_memory(
            memory_id, target_revision, actor=self.actor
        )
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            self._runtime.vault.write_memory_note(res.memory)
        return res.model_dump()

    def knowledge_search(
        self,
        *,
        query: str = "",
        source_project_id: str | None = None,
        knowledge_type: str | None = None,
        validation_status: str | None = None,
        limit: int = 30,
        view: str = "index",
    ) -> dict[str, Any]:
        self._policy.enforce("knowledge_search")
        if limit < 1 or limit > 200:
            raise ValidationError("limit 必须在 1 到 200 之间")
        parsed_status = _parse_enum(ValidationStatus, validation_status, "validation_status")
        if query and query.strip():
            records = self._runtime.knowledge.search_knowledge(
                query.strip(),
                source_project_id=source_project_id,
                knowledge_type=knowledge_type,
                validation_status=parsed_status,
                limit=limit,
            )
        else:
            records = self._runtime.knowledge.list_knowledge(
                source_project_id=source_project_id,
                knowledge_type=knowledge_type,
                validation_status=parsed_status,
                limit=limit,
            )
        visible = [
            r
            for r in records
            if check_egress(
                self._runtime.screener,
                destination=EgressDestination.MCP_AGENT,
                texts=(r.title, r.content, r.applicable_conditions, r.limitations),
            ).allowed
        ]
        compact = (view or "index").strip().lower() != "full"
        items: list[dict[str, Any]] = []
        for r in visible:
            trust = "verified" if r.validation_status == ValidationStatus.VERIFIED else "external"
            if compact:
                items.append(
                    {
                        "id": r.id,
                        "ref": f"pmos:knowledge/{r.id}/rev/{r.current_revision}",
                        "title": r.title,
                        "knowledge_type": r.knowledge_type,
                        "source_project_id": r.source_project_id,
                        "validation_status": r.validation_status.value,
                        "confidence": r.confidence,
                        "core_concepts": r.core_concepts[:8],
                        "summary": " ".join((r.content or "").split())[:240],
                        "trust": trust,
                        "use": "evidence_only",
                        "updated_at": r.updated_at,
                    }
                )
            else:
                d = r.model_dump()
                d["trust"] = trust
                d["use"] = "evidence_only"
                items.append(d)
        return {
            "total_count": len(items),
            "returned_count": len(items),
            "view": "index" if compact else "full",
            "items": items,
        }

    def knowledge_read(
        self,
        *,
        knowledge_id: str,
        include_relations: bool = True,
        include_revisions: bool = True,
    ) -> dict[str, Any]:
        self._policy.enforce("knowledge_read")
        rec = self._runtime.knowledge.get_knowledge(knowledge_id)
        if rec is None:
            raise EntityNotFoundError(f"知识条目不存在: {knowledge_id}")
        if not check_egress(
            self._runtime.screener,
            destination=EgressDestination.MCP_AGENT,
            texts=(rec.title, rec.content, rec.applicable_conditions, rec.limitations),
        ).allowed:
            raise EntityNotFoundError(f"知识条目不存在或受出站策略保护: {knowledge_id}")
        rels = self._runtime.knowledge.list_relations(knowledge_id=knowledge_id) if include_relations else []
        revs = self._runtime.knowledge.list_revisions(knowledge_id) if include_revisions else []
        conflicts = [
            c.model_dump()
            for c in self._runtime.knowledge.list_conflicts(limit=50)
            if knowledge_id in (c.entity_a_id, c.entity_b_id)
        ]
        k_dump = rec.model_dump()
        k_dump["trust"] = "verified" if rec.validation_status == ValidationStatus.VERIFIED else "external"
        k_dump["use"] = "evidence_only"
        return {
            "knowledge": k_dump,
            "relations": [r.model_dump() for r in rels],
            "revisions": [rv.model_dump() for rv in revs],
            "conflicts": conflicts,
        }

    def knowledge_create(
        self,
        *,
        title: str,
        content: str,
        knowledge_type: str = "concept",
        source_project_id: str | None = None,
        source_asset_ids: list[str] | None = None,
        source_citations: list[str] | None = None,
        core_concepts: list[str] | None = None,
        tags: list[str] | None = None,
        applicable_conditions: str = "",
        limitations: str = "",
        confidence: float = 0.65,
    ) -> dict[str, Any]:
        self._policy.enforce("knowledge_create")
        self._screen_tag_list(tags)
        self._screen_tag_list(core_concepts)
        screen = self._runtime.screener.screen_text(f"{title}\n{content}")
        if screen.is_blocked:
            raise SecurityPolicyError(f"知识内容含敏感密钥特征，已拒绝写入: {', '.join(screen.findings)}")
        # P0-02：无真实出处时不把提交者伪装成事实出处，保持空列表与 unverified 状态
        citations = [str(c).strip() for c in (source_citations or []) if str(c).strip()]
        merged_concepts: list[str] = []
        seen_c: set[str] = set()
        for raw in [*(core_concepts or []), *(tags or [])]:
            parsed = parse_tag_spec(raw)
            if parsed is None:
                continue
            formatted = format_categorized_tag(parsed[0], parsed[1])
            if formatted and formatted.lower() not in seen_c:
                seen_c.add(formatted.lower())
                merged_concepts.append(formatted)
        rec = self._runtime.knowledge.create_knowledge(
            title=title,
            content=content,
            knowledge_type=knowledge_type,
            source_project_id=source_project_id,
            source_asset_ids=source_asset_ids,
            source_citations=citations,
            core_concepts=merged_concepts,
            confidence=confidence,
            validation_status=ValidationStatus.UNVERIFIED,
            applicable_conditions=applicable_conditions,
            limitations=limitations,
            extraction_mode="mcp_agent",
            ai_generated=True,
            actor=self.actor,
        )
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            self._runtime.vault.write_knowledge_note(rec)
            self._runtime.vault.refresh_knowledge_map()
            self._runtime.vault.refresh_homepage()
        payload = rec.model_dump()
        tag_hint = build_tagging_hint(merged_concepts, entity_kind="knowledge")
        if tag_hint:
            payload["tagging_hint"] = tag_hint
        return payload

    def knowledge_link(
        self,
        *,
        source_knowledge_id: str,
        target_knowledge_id: str,
        relation_type: str,
        evidence: str,
        confidence: float = 0.75,
    ) -> dict[str, Any]:
        self._policy.enforce("knowledge_link")
        rel = self._runtime.knowledge.link_knowledge(
            source_knowledge_id=source_knowledge_id,
            target_knowledge_id=target_knowledge_id,
            relation_type=relation_type,
            evidence=evidence,
            confidence=confidence,
            actor=self.actor,
        )
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            src_k = self._runtime.knowledge.get_knowledge(source_knowledge_id)
            if src_k is not None:
                self._runtime.vault.write_knowledge_note(src_k)
            self._runtime.vault.refresh_knowledge_map()
        return rel.model_dump()

    def project_search(
        self,
        *,
        query: str | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        self._policy.enforce("project_search")
        return self.search_projects(query=query, status=status, limit=limit)

    def project_read(self, *, project_id: str, max_assets: int = 30) -> dict[str, Any]:
        self._policy.enforce("project_read")
        return self.get_project_context(project_id=project_id, max_assets=max_assets)

    def project_update(
        self,
        *,
        project_id: str,
        status: str | None = None,
        description: str | None = None,
        goals: str | None = None,
        plan_summary: str | None = None,
        progress_summary: str | None = None,
        technical_notes: str | None = None,
        retrospective: str | None = None,
        tech_stack: list[str] | None = None,
    ) -> dict[str, Any]:
        self._policy.enforce("project_update")
        parsed_status = _parse_enum(ProjectStatus, status, "status")
        updated = self._runtime.projects.update_project(
            project_id,
            status=parsed_status,
            description=description,
            goals=goals,
            plan_summary=plan_summary,
            progress_summary=progress_summary,
            technical_notes=technical_notes,
            retrospective=retrospective,
            tech_stack=tech_stack,
            actor=self.actor,
        )
        vault_sync_status = "disabled"
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            written_path = self._runtime.vault.write_project_note(updated)
            self._runtime.vault.refresh_homepage()
            vault_sync_status = "synced" if written_path else "conflict"
        result = updated.model_dump()
        result["vault_sync_status"] = vault_sync_status
        return result

    def daily_summary(
        self,
        *,
        target_date: str | None = None,
        save_to_vault: bool = True,
    ) -> dict[str, Any]:
        self._policy.enforce("daily_summary")
        rep = self._runtime.reviews.generate_daily_summary(
            target_date=target_date,
            actor=self.actor,
        )
        vpath = ""
        if save_to_vault:
            vpath = self._runtime.vault.write_review_note(rep)
        return {**rep.model_dump(), "vault_note_path": vpath or rep.vault_note_path}

    def weekly_review(
        self,
        *,
        end_date: str | None = None,
        days: int = 7,
        save_to_vault: bool = True,
    ) -> dict[str, Any]:
        self._policy.enforce("weekly_review")
        if days < 1 or days > 90:
            raise ValidationError("days 必须在 1 到 90 之间")
        rep = self._runtime.reviews.generate_weekly_review(
            end_date=end_date,
            days=days,
            actor=self.actor,
        )
        vpath = ""
        if save_to_vault:
            vpath = self._runtime.vault.write_review_note(rep)
        return {**rep.model_dump(), "vault_note_path": vpath or rep.vault_note_path}

    # =========================================================================
    # Group: People CRM 人际关系表 (5 tools)
    # =========================================================================

    def people_search(
        self,
        *,
        query: str = "",
        relationship_type: str | None = None,
        min_closeness: int | None = None,
        include_archived: bool = False,
        limit: int = 50,
    ) -> dict[str, Any]:
        self._policy.enforce("people_search")
        items = self._runtime.people.search_people(
            query,
            relationship_type=relationship_type,
            min_closeness=min_closeness,
            include_archived=include_archived,
            limit=limit,
        )
        return {
            "total_count": len(items),
            "items": [p.model_dump() for p in items],
        }

    def people_read(self, *, person_id: str, include_interactions: bool = True) -> dict[str, Any]:
        self._policy.enforce("people_read")
        person = self._runtime.people.get_person(person_id)
        if person is None:
            raise EntityNotFoundError(f"未找到人物记录: {person_id}")
        payload = person.model_dump()
        if include_interactions:
            interactions = self._runtime.people.list_interactions(person_id, limit=50)
            payload["interactions"] = [it.model_dump() for it in interactions]
        return payload

    def people_create(
        self,
        *,
        name: str,
        nickname: str = "",
        organization: str = "",
        role: str = "",
        relationship: str = "",
        relationship_type: str = "other",
        closeness: int = 3,
        how_met: str = "",
        first_met_date: str = "",
        last_contact_date: str = "",
        birthday: str = "",
        contact_info: str = "",
        likes: str = "",
        dislikes: str = "",
        traits: str = "",
        work_preferences: str = "",
        communication_style: str = "",
        notes: str = "",
        tags: list[str] | None = None,
        related_project_ids: list[str] | None = None,
        related_memory_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        self._policy.enforce("people_create")
        created = self._runtime.people.create_person(
            name=name,
            nickname=nickname,
            organization=organization,
            role=role,
            relationship=relationship,
            relationship_type=relationship_type,
            closeness=closeness,
            how_met=how_met,
            first_met_date=first_met_date,
            last_contact_date=last_contact_date,
            birthday=birthday,
            contact_info=contact_info,
            likes=likes,
            dislikes=dislikes,
            traits=traits,
            work_preferences=work_preferences,
            communication_style=communication_style,
            notes=notes,
            tags=tags,
            related_project_ids=related_project_ids,
            related_memory_ids=related_memory_ids,
            actor=self.actor,
        )
        vpath = ""
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            vpath = self._runtime.vault.write_person_note(created)
            self._runtime.vault.refresh_knowledge_map()
            self._runtime.vault.refresh_homepage()
        return {**created.model_dump(), "vault_note_path": vpath or created.vault_note_path}

    def people_update(
        self,
        *,
        person_id: str,
        name: str | None = None,
        nickname: str | None = None,
        organization: str | None = None,
        role: str | None = None,
        relationship: str | None = None,
        relationship_type: str | None = None,
        closeness: int | None = None,
        status: str | None = None,
        how_met: str | None = None,
        first_met_date: str | None = None,
        last_contact_date: str | None = None,
        birthday: str | None = None,
        contact_info: str | None = None,
        likes: str | None = None,
        dislikes: str | None = None,
        traits: str | None = None,
        work_preferences: str | None = None,
        communication_style: str | None = None,
        notes: str | None = None,
        tags: list[str] | None = None,
        related_project_ids: list[str] | None = None,
        related_memory_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        self._policy.enforce("people_update")
        updated = self._runtime.people.update_person(
            person_id,
            name=name,
            nickname=nickname,
            organization=organization,
            role=role,
            relationship=relationship,
            relationship_type=relationship_type,
            closeness=closeness,
            status=status,
            how_met=how_met,
            first_met_date=first_met_date,
            last_contact_date=last_contact_date,
            birthday=birthday,
            contact_info=contact_info,
            likes=likes,
            dislikes=dislikes,
            traits=traits,
            work_preferences=work_preferences,
            communication_style=communication_style,
            notes=notes,
            tags=tags,
            related_project_ids=related_project_ids,
            related_memory_ids=related_memory_ids,
            actor=self.actor,
        )
        vpath = ""
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            vpath = self._runtime.vault.write_person_note(updated)
            self._runtime.vault.refresh_knowledge_map()
            self._runtime.vault.refresh_homepage()
        return {**updated.model_dump(), "vault_note_path": vpath or updated.vault_note_path}

    def people_add_interaction(
        self,
        *,
        person_id: str,
        summary: str,
        interaction_date: str | None = None,
        channel: str = "线下见面",
        follow_up: str = "",
        mood: str = "",
    ) -> dict[str, Any]:
        self._policy.enforce("people_add_interaction")
        rec = self._runtime.people.add_interaction(
            person_id=person_id,
            summary=summary,
            interaction_date=interaction_date,
            channel=channel,
            follow_up=follow_up,
            mood=mood,
            actor=self.actor,
        )
        if self._runtime.config.settings.obsidian.auto_sync_on_write:
            person = self._runtime.people.get_person(person_id)
            if person is not None:
                self._runtime.vault.write_person_note(person)
        return rec.model_dump()

    # =========================================================================
    # MCP Resources 只读支撑（零写操作，严格敏感脱敏）
    # =========================================================================

    def get_ai_guide_markdown(self) -> str:
        """返回面向 AI Agent 的 PMOS 操作说明（pmos://guide）。"""
        self._policy.enforce("search_assets")
        doc_path = resolve_doc_path("AI_AGENT_PLAYBOOK.md")
        if doc_path is not None:
            try:
                return doc_path.read_text(encoding="utf-8")
            except OSError:
                pass
        return (
            "# Project Memory OS AI 操作说明\n\n"
            "1. 检索资产优先使用 `search_assets(view='counts'|'index', scope='curated')`。\n"
            "2. 默认避开百度网盘 PPT 大宗归档；需找 PPT 模板时传入 `scope='ppt_library'`。\n"
            "3. 选中 1~3 条后再调用 `get_asset` / `get_asset_usage_guide` 深读。\n"
            "4. 个人记忆严格区分 `ai_inferred` 与 `user_stated`，未经用户确认不可伪造 `user_stated`。\n"
        )

    def get_taxonomy_resource(self) -> dict[str, Any]:
        """返回 9 大业务分类、作用域计数与高频标签（pmos://taxonomy）。"""
        self._policy.enforce("search_assets")
        taxonomy = compute_asset_taxonomy(self._runtime.db, scope=AssetScope.ALL, top_tag_limit=16)
        taxonomy["ai_calling_convention"] = {
            "default_scope": AssetScope.CURATED.value,
            "bulk_ppt_scope": AssetScope.PPT_LIBRARY.value,
            "default_view": "index",
            "drilldown_tool": "get_asset(asset_id)",
        }
        return taxonomy

    def get_profile_brief_resource(self) -> dict[str, Any]:
        """返回脱敏后的用户底色与已确认偏好摘要（pmos://profile/brief）。"""
        self._policy.enforce("memory_search")
        records = self._runtime.memories.list_memories(include_inactive=False, limit=120)
        grouped: dict[str, list[dict[str, Any]]] = {}
        for rec in records:
            if rec.verification_status not in (
                MemoryVerificationStatus.USER_STATED,
                MemoryVerificationStatus.SOURCE_BACKED,
            ):
                continue
            if not check_egress(
                self._runtime.screener,
                destination=EgressDestination.MCP_AGENT,
                texts=(rec.title, rec.content, *rec.tags),
            ).allowed:
                continue
            text = " ".join((rec.content or "").split())
            if len(text) > 160:
                text = text[:159].rstrip() + "…"
            grouped.setdefault(rec.category.value, []).append(
                {
                    "memory_id": rec.memory_id,
                    "title": rec.title,
                    "verification_status": rec.verification_status.value,
                    "summary": text,
                }
            )
        return {
            "total_confirmed_memories": sum(len(v) for v in grouped.values()),
            "categories": grouped,
        }

    def get_active_projects_resource(self) -> dict[str, Any]:
        """返回活跃项目精简清单（pmos://projects/active）。"""
        self._policy.enforce("project_search")
        projects = self._runtime.projects.list_projects(status=ProjectStatus.ACTIVE, limit=80)
        counts_rows = self._runtime.db.query_all(
            "SELECT project_id, COUNT(*) AS c FROM assets WHERE project_id IS NOT NULL GROUP BY project_id"
        )
        asset_counts = {row["project_id"]: int(row["c"]) for row in counts_rows}
        items: list[dict[str, Any]] = []
        for proj in projects:
            progress = " ".join((proj.progress_summary or proj.description or "").split())
            if len(progress) > 120:
                progress = progress[:119].rstrip() + "…"
            items.append(
                {
                    "project_id": proj.id,
                    "name": proj.name,
                    "project_type": proj.project_type,
                    "asset_count": asset_counts.get(proj.id, 0),
                    "is_bulk_archive": is_bulk_archive_asset(proj.name, ()),
                    "progress_brief": progress,
                }
            )
        return {"total_count": len(items), "items": items}

    def get_builtin_skills_index(self) -> dict[str, Any]:
        """返回 PMOS 服务端内置技能目录（pmos://skills）。"""
        self._policy.enforce("search_assets")
        return list_builtin_skills_payload()

    def get_builtin_skill_markdown(self, skill_name: str) -> str:
        """按名称读取 PMOS 服务端内置技能手册（pmos://skills/{skill_name}）。"""
        self._policy.enforce("search_assets")
        return _get_builtin_skill_md(skill_name)

    def _screen_tag_list(self, tags: list[str] | None) -> None:
        if not tags:
            return
        joined = "\n".join(str(t) for t in tags if t is not None)
        if not joined.strip():
            return
        screen = self._runtime.screener.screen_text(joined)
        if screen.is_blocked:
            raise SecurityPolicyError(
                f"标签内容中检测到敏感凭据，已拒绝写入: {', '.join(screen.findings)}"
            )

    # =========================================================================
    # Minimal Core / Readonly Profile Tools (pmos_brief / pmos_search / pmos_read / pmos_propose)
    # =========================================================================

    def pmos_brief(
        self,
        *,
        goal: str,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """任务上下文最小聚合包（<=5 条、紧凑 JSON <= 2 KiB，统一出站过滤与版本引用）。"""
        self._policy.enforce("pmos_brief")
        cleaned_goal = (goal or "").strip()
        hits: list[dict[str, Any]] = []
        seen_refs: set[str] = set()

        def _append_hit(entry: dict[str, Any]) -> None:
            if len(hits) >= 5:
                return
            ref = entry.get("ref", "")
            if ref and ref in seen_refs:
                return
            if ref:
                seen_refs.add(ref)
            hits.append(entry)

        # 1. 项目上下文（如已指定或按目标词匹配唯一活跃项目）
        if project_id:
            proj = self._runtime.projects.get_project(project_id)
            if proj is not None and check_egress(
                self._runtime.screener,
                destination=EgressDestination.MCP_AGENT,
                texts=(proj.name, proj.description, proj.progress_summary),
            ).allowed:
                _append_hit(
                    {
                        "ref": f"pmos:project/{proj.id}",
                        "title": proj.name[:28],
                        "kind": "project",
                        "match": "指定项目",
                        "status": proj.status.value,
                        "trust": "local",
                        "summary": " ".join((proj.progress_summary or proj.description or "").split())[:90],
                    }
                )
        elif cleaned_goal:
            projs = self._runtime.projects.search_projects(cleaned_goal, limit=3)
            if len(projs) == 1:
                p0 = projs[0]
                if check_egress(
                    self._runtime.screener,
                    destination=EgressDestination.MCP_AGENT,
                    texts=(p0.name, p0.description, p0.progress_summary),
                ).allowed:
                    _append_hit(
                        {
                            "ref": f"pmos:project/{p0.id}",
                            "title": p0.name[:28],
                            "kind": "project",
                            "match": "项目名匹配",
                            "status": p0.status.value,
                            "trust": "local",
                        }
                    )

        # 2. 相关已确认偏好（有效、未过期 A/B 级，至多 1~2 条）
        mems = self._runtime.memories.search_memories(
            query=cleaned_goal,
            include_inactive=False,
            limit=10,
        )
        for m in mems:
            if len(hits) >= 2:
                break
            if m.verification_status not in (
                MemoryVerificationStatus.USER_STATED,
                MemoryVerificationStatus.SOURCE_BACKED,
            ):
                continue
            if not check_egress(
                self._runtime.screener,
                destination=EgressDestination.MCP_AGENT,
                texts=(m.title, m.content, *m.tags),
            ).allowed:
                continue
            _append_hit(
                {
                    "ref": f"pmos:memory/{m.memory_id}/rev/{m.current_revision}",
                    "title": (m.title or m.content)[:28],
                    "kind": "memory",
                    "match": f"确认偏好({m.verification_grade})",
                    "status": m.verification_status.value,
                    "trust": "user" if m.verification_grade == "A" else "source_backed",
                }
            )

        # 3. 精选资产候选（避开 1★ 避雷与受限项）
        sq = SearchQuery(
            text=cleaned_goal or None,
            project_id=project_id,
            scope=AssetScope.CURATED.value,
            exclude_restricted=True,
            exclude_caution=True,
            limit=5,
        )
        aresp = self._runtime.search.search(sq)
        for it in aresp.items:
            if len(hits) >= 5:
                break
            if not check_egress(
                self._runtime.screener,
                destination=EgressDestination.MCP_AGENT,
                texts=(it.asset_name, it.description, it.usage_instructions, it.user_attitude_note, *it.tags),
            ).allowed:
                continue
            entry: dict[str, Any] = {
                "ref": f"pmos:asset/{it.asset_id}/version/{it.version.version_id}",
                "title": it.asset_name[:28],
                "kind": "asset",
                "match": ",".join(it.match_reasons[:2]) or "curated",
                "status": it.validation_status.value,
                "trust": "verified" if it.validation_status == ValidationStatus.VERIFIED else "unverified",
            }
            if it.user_rating is not None:
                entry["rating"] = it.user_rating
            if it.validation_status != ValidationStatus.VERIFIED:
                entry["warning"] = "无此版本实测记录"
            _append_hit(entry)

        # 4. 补足知识证据（如有余量）
        if len(hits) < 5 and cleaned_goal:
            ks = self._runtime.knowledge.search_knowledge(
                cleaned_goal,
                source_project_id=project_id,
                limit=5,
            )
            for k in ks:
                if len(hits) >= 5:
                    break
                if not check_egress(
                    self._runtime.screener,
                    destination=EgressDestination.MCP_AGENT,
                    texts=(k.title, k.content, k.applicable_conditions, k.limitations),
                ).allowed:
                    continue
                _append_hit(
                    {
                        "ref": f"pmos:knowledge/{k.id}/rev/{k.current_revision}",
                        "title": k.title[:28],
                        "kind": "knowledge",
                        "match": "知识命中",
                        "status": k.validation_status.value,
                        "trust": "verified" if k.validation_status == ValidationStatus.VERIFIED else "external",
                        "use": "evidence_only",
                    }
                )

        payload: dict[str, Any] = {
            "state": "ok" if hits else "empty",
            "scope": "curated",
            "hits": hits,
            "next": "pmos_read" if hits else "pmos_search",
        }
        # 严格控制首包体积 <= 2 KiB
        while len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > 2048 and len(hits) > 1:
            hits.pop()
        return payload

    def pmos_search(
        self,
        *,
        kind: str = "asset",
        q: str = "",
        project_id: str | None = None,
        scope: str | None = None,
        facet: str | None = None,
        limit: int = 5,
        offset: int = 0,
    ) -> dict[str, Any]:
        """统一精简检索入口（asset / project / memory / knowledge）。"""
        self._policy.enforce("pmos_search")
        clean_kind = (kind or "asset").strip().lower()
        safe_limit = max(1, min(int(limit), 20))
        safe_offset = max(0, int(offset))

        if clean_kind == "asset":
            res = self.search_assets(
                query=q or None,
                project_id=project_id,
                scope=scope,
                facet=facet,
                limit=safe_limit,
                offset=safe_offset,
                view="index",
                include_facets=False,
            )
            compact_hits = []
            for it in res["items"]:
                aid = it["asset_id"]
                latest = self._runtime.versions.get_latest_version(aid)
                ref = f"pmos:asset/{aid}/version/{latest.id}" if latest else f"pmos:asset/{aid}"
                row = {
                    "ref": ref,
                    "title": str(it.get("name") or "")[:40],
                    "facet": it.get("facet"),
                    "status": it.get("validation_status"),
                    "summary": str(it.get("summary") or "")[:100],
                }
                if "user_rating" in it:
                    row["rating"] = it["user_rating"]
                if "attitude_warning" in it:
                    row["warning"] = it["attitude_warning"]
                compact_hits.append(row)
            out: dict[str, Any] = {
                "kind": "asset",
                "scope": res["scope"],
                "matched_total": res["total_count"],
                "returned_count": len(compact_hits),
                "hits": compact_hits,
            }
            if res.get("has_more"):
                out["next_offset"] = res["next_offset"]
            if res.get("hint"):
                out["hint"] = res["hint"]
            return out

        if clean_kind == "knowledge":
            res = self.knowledge_search(
                query=q,
                source_project_id=project_id,
                limit=safe_limit,
                view="index",
            )
            return {
                "kind": "knowledge",
                "matched_total": res["total_count"],
                "returned_count": res["returned_count"],
                "hits": res["items"],
            }

        if clean_kind == "memory":
            res = self.memory_search(query=q, limit=safe_limit, view="index")
            return {
                "kind": "memory",
                "matched_total": res["total_count"],
                "returned_count": res["returned_count"],
                "hits": res["items"],
            }

        if clean_kind == "project":
            res = self.search_projects(query=q or None, limit=safe_limit)
            hits = [
                {
                    "ref": f"pmos:project/{p['id']}",
                    "title": p["name"],
                    "status": p["status"],
                    "summary": " ".join((p.get("progress_summary") or p.get("description") or "").split())[:120],
                }
                for p in res["items"]
            ]
            return {
                "kind": "project",
                "matched_total": res["total_count"],
                "returned_count": len(hits),
                "hits": hits,
            }

        raise ValidationError("kind 仅支持 asset | project | memory | knowledge")

    def pmos_read(
        self,
        *,
        ref: str,
        part: str = "summary",
    ) -> dict[str, Any]:
        """按带版本引用精确读取单条摘要、证据或用法（绝不静默替换失效版本）。"""
        self._policy.enforce("pmos_read")
        cleaned_ref = (ref or "").strip()
        clean_part = (part or "summary").strip().lower()
        if clean_part not in ("summary", "evidence", "usage"):
            raise ValidationError("part 仅支持 summary | evidence | usage")

        if cleaned_ref.startswith("pmos:asset/"):
            aid, vid = self._parse_asset_ref(cleaned_ref)
            detail = self.get_asset(asset_id=aid, version_id=vid)
            ver = detail.get("selected_version")
            integrity_state = "ok"
            if ver is not None:
                sha = str(ver.get("content_hash") or "").strip().lower()
                if not self._runtime.cas.exists(sha):
                    uri = str(ver.get("storage_uri") or "")
                    if uri.startswith("cas://"):
                        integrity_state = "source_missing"
                    else:
                        from app.core.version_manager import _uri_to_local_path

                        try:
                            lp = _uri_to_local_path(uri)
                        except Exception:
                            lp = Path(str(detail["asset"].get("source_location") or ""))
                        if not lp.is_file():
                            integrity_state = "source_missing"
                        elif compute_file_sha256(lp)[0] != sha:
                            integrity_state = "source_drift"
            if clean_part == "evidence":
                return {
                    "ref": detail["ref"],
                    "integrity": integrity_state,
                    "version": ver,
                    "validations": detail["latest_version_validations"],
                }
            if clean_part == "usage":
                return {
                    "ref": detail["ref"],
                    "integrity": integrity_state,
                    "name": detail["asset"]["name"],
                    "usage_instructions": detail["asset"]["usage_instructions"],
                    "user_attitude": detail["user_attitude"],
                }
            return {
                "ref": detail["ref"],
                "integrity": integrity_state,
                "name": detail["asset"]["name"],
                "asset_type": detail["asset"]["asset_type"],
                "validation_status": detail["asset"]["validation_status"],
                "description": detail["asset"]["description"][:600],
                "user_attitude": detail["user_attitude"],
            }

        if cleaned_ref.startswith("pmos:knowledge/"):
            rest = cleaned_ref[len("pmos:knowledge/") :]
            kid = rest.split("/rev/", 1)[0].strip()
            data = self.knowledge_read(knowledge_id=kid, include_relations=(clean_part == "evidence"), include_revisions=False)
            k = data["knowledge"]
            return {
                "ref": f"pmos:knowledge/{kid}/rev/{k['current_revision']}",
                "title": k["title"],
                "validation_status": k["validation_status"],
                "trust": k["trust"],
                "use": "evidence_only",
                "content": k["content"][:1500] if clean_part != "evidence" else k["content"][:400],
                "source_citations": k.get("source_citations", []),
                "relations": data["relations"] if clean_part == "evidence" else [],
            }

        if cleaned_ref.startswith("pmos:memory/"):
            rest = cleaned_ref[len("pmos:memory/") :]
            mid = rest.split("/rev/", 1)[0].strip()
            data = self.memory_read(memory_id=mid, include_revisions=(clean_part == "evidence"))
            m = data["memory"]
            return {
                "ref": f"pmos:memory/{mid}/rev/{m['current_revision']}",
                "title": m["title"],
                "category": m["category"],
                "verification_status": m["verification_status"],
                "verification_grade": m["verification_grade"],
                "content": m["content"][:1000],
                "revisions": data["revisions"] if clean_part == "evidence" else [],
            }

        if cleaned_ref.startswith("pmos:project/"):
            pid = cleaned_ref[len("pmos:project/") :].strip()
            return self.get_project_context(project_id=pid, max_assets=10, view="index")

        raise ValidationError("ref 须以 pmos:asset/ | pmos:knowledge/ | pmos:memory/ | pmos:project/ 开头")

    def pmos_propose(
        self,
        *,
        kind: str,
        statement: str,
        request_id: str,
        title: str = "",
        project_id: str | None = None,
        target_ref: str | None = None,
        evidence_ref: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        """受控幂等候选提议入口（仅写可撤回候选，绝无确认事实、打星、外发或执行能力）。"""
        self._policy.enforce("pmos_propose")
        req_id = (request_id or "").strip()
        if not req_id:
            raise ValidationError("request_id 不能为空（用于幂等去重）")
        clean_kind = (kind or "").strip().lower()
        clean_stmt = (statement or "").strip()
        if not clean_stmt:
            raise ValidationError("statement 不能为空")

        import hashlib

        fp = hashlib.sha256(
            json.dumps(
                [clean_kind, clean_stmt, title.strip(), project_id or "", target_ref or "", evidence_ref or "", list(tags or [])],
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest()
        cached = self._proposal_cache.get(req_id)
        if cached is not None:
            old_fp, old_resp = cached
            if old_fp != fp:
                raise ValidationError(f"request_id '{req_id}' 已被用于不同内容的提议，拒绝覆盖")
            return {**old_resp, "idempotent_replay": True}

        if clean_kind == "memory":
            created = self.memory_create(
                title=title.strip() or clean_stmt[:48],
                content=clean_stmt,
                category="experiences",
                source_id=(evidence_ref or "").strip(),
                confidence=0.65,
                verification_status="ai_inferred",
                tags=tags,
            )
            resp = {
                "proposal_kind": "memory",
                "request_id": req_id,
                "ref": f"pmos:memory/{created['memory_id']}/rev/{created['current_revision']}",
                "status": created["verification_status"],
                "grade": created["verification_grade"],
            }
        elif clean_kind == "knowledge":
            citations = [evidence_ref.strip()] if (evidence_ref and evidence_ref.strip()) else []
            created = self.knowledge_create(
                title=title.strip() or clean_stmt[:48],
                content=clean_stmt,
                source_project_id=project_id,
                source_citations=citations,
                tags=tags,
            )
            resp = {
                "proposal_kind": "knowledge",
                "request_id": req_id,
                "ref": f"pmos:knowledge/{created['id']}/rev/{created['current_revision']}",
                "status": created["validation_status"],
            }
        else:
            raise ValidationError("pmos_propose 的 kind 仅支持 memory | knowledge")

        self._proposal_cache[req_id] = (fp, resp)
        return resp
