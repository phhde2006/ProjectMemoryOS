"""Notion 六库云端镜像同步引擎（NotionSyncEngine，规范第 11 节）。

核心同步规则：
1. 本地 SQLite + CAS 是唯一权威数据源；Notion 仅作云端镜像视图。
2. 覆盖全部 6 大实体库：Projects / Assets / Versions / Knowledge / Validation Records / Sources。
3. 幂等 Upsert：持久化保存内部 UUID <-> Notion Page ID 映射与内容指纹，增量跳过未变更记录。
4. 敏感内容强过滤：命中敏感分类或私钥/API Key 模式的记录标记 `blocked_sensitive`，绝不上传。
5. 大二进制策略：超阈值的二进制资产仅同步元数据、哈希与最新备份引用，不盲目上传大体积附件。
6. 冲突检测：更新已有远端页前先比对 `last_edited_time`；若远端被修改，标记 `conflict` 且绝不静默覆盖本地权威数据。
7. 故障恢复：Notion 不可用时持久化入 `pending_retry` 重试队列，本地数据毫发无损，连通后经 `retry_failed_syncs()` 自动补同步。
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.audit import AuditManager
from app.core.config import NotionConfig
from app.core.exceptions import ValidationError
from app.core.models import SecurityClassification, ValidationStatus
from app.notion.client import NotionAPIClient, NotionAuthError, NotionSyncError
from app.notion.schemas import (
    NOTION_DATABASE_TITLES,
    NotionEntityType,
    build_database_schema,
    compute_payload_fingerprint,
    extract_property_text,
    serialize_asset_properties,
    serialize_knowledge_properties,
    serialize_project_properties,
    serialize_source_properties,
    serialize_validation_properties,
    serialize_version_properties,
)
from app.security.screening import SensitiveContentScreener
from app.storage.database import DatabaseManager


class SyncMappingRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    entity_type: NotionEntityType
    entity_id: str
    database_id: str = ""
    remote_page_id: str = ""
    local_fingerprint: str = ""
    local_updated_at: str = ""
    remote_last_edited_time: str = ""
    synced_projection_json: str = ""
    sync_status: str
    retry_count: int = 0
    last_error: str = ""
    last_synced_at: str | None = None
    updated_at: str


class NotionSyncReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    synced_count: int = 0
    skipped_unchanged: int = 0
    blocked_sensitive: int = 0
    conflict_count: int = 0
    retry_queued_count: int = 0
    by_entity: dict[str, dict[str, int]] = Field(default_factory=dict)
    conflicts: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class NotionPullReport(BaseModel):
    """Notion 双向同步拉取结果报告（受控合入 + 冲突检测 + 敏感拦截）。"""

    model_config = ConfigDict(frozen=True)

    pulled_updated: int = 0
    skipped_unchanged: int = 0
    conflicts_detected: int = 0
    blocked_sensitive: int = 0
    conflicts: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso_utc(raw: str) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


_NOTION_PREVIEW_LIMIT = 1900


def _merge_notion_text_field(
    props: dict[str, Any],
    prop_name: str,
    local_value: str,
) -> tuple[str, bool, bool]:
    """三方安全合并单个 Notion 文本字段。

    返回 `(merged_value, changed, truncated_conflict)`：
    - 若 `prop_name` 不在远端属性中：视为未传，保持 `local_value`。
    - 若本地原文超过 1900 字（推送时被截断）：
      * 远端仍等于本地 1900 字预览 -> 远端未改此字段，完整保留 `local_value` 逐字节不变；
      * 远端不等于本地 1900 字预览 -> 禁止拿截断预览覆盖超长原文，返回 `truncated_conflict=True`。
    - 若本地原文未超 1900 字：区分未改动与显式清空（远端传空串时清空为 ""）。
    """
    if prop_name not in props:
        return local_value, False, False
    remote_val = extract_property_text(props, prop_name)
    if len(local_value) > _NOTION_PREVIEW_LIMIT:
        pushed_preview = local_value[:_NOTION_PREVIEW_LIMIT]
        if remote_val == pushed_preview:
            return local_value, False, False
        return local_value, False, True
    if remote_val == local_value:
        return local_value, False, False
    return remote_val, True, False


def _extract_editable_projection(
    entity_type: NotionEntityType,
    props: dict[str, Any],
) -> dict[str, str]:
    """抽取双向同步实体的可编辑字段投影，用于保存双方确认的同步基线与三方比对。"""
    if entity_type == NotionEntityType.PROJECTS:
        return {
            "Description": extract_property_text(props, "Description"),
            "Status": extract_property_text(props, "Status"),
        }
    if entity_type == NotionEntityType.KNOWLEDGE:
        return {
            "Content": extract_property_text(props, "Content"),
            "ApplicableConditions": extract_property_text(props, "ApplicableConditions"),
            "Limitations": extract_property_text(props, "Limitations"),
        }
    return {}


def _dump_projection(proj: dict[str, str]) -> str:
    if not proj:
        return ""
    return json.dumps(proj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _parse_projection(raw: str) -> dict[str, str]:
    text = (raw or "").strip()
    if not text:
        return {}
    try:
        loaded = json.loads(text)
    except Exception:
        return {}
    return {str(k): str(v) for k, v in loaded.items()} if isinstance(loaded, dict) else {}


def _remote_content_differs_from_local_preview(
    entity_type: NotionEntityType,
    props: dict[str, Any],
    local_row: sqlite3.Row,
) -> bool:
    """检测远端页面内容是否相对本地推送预览存在真实差异（用于同时间戳变更检测）。"""
    if entity_type == NotionEntityType.PROJECTS:
        if "Description" in props:
            local_desc = str(local_row["description"] or "")
            if extract_property_text(props, "Description") != local_desc[:_NOTION_PREVIEW_LIMIT]:
                return True
        if "Status" in props:
            r_status = extract_property_text(props, "Status")
            if r_status and r_status != str(local_row["status"] or ""):
                return True
        return False
    if entity_type == NotionEntityType.KNOWLEDGE:
        for prop_name, col_name in (
            ("Content", "content"),
            ("ApplicableConditions", "applicable_conditions"),
            ("Limitations", "limitations"),
        ):
            if prop_name in props:
                local_val = str(local_row[col_name] or "")
                if extract_property_text(props, prop_name) != local_val[:_NOTION_PREVIEW_LIMIT]:
                    return True
        return False
    return False


def _check_cloud_egress_text(screener: SensitiveContentScreener, text: str) -> str | None:
    """统一校验出站到 Notion 云端的文本（is_blocked 与 allow_cloud_sync=False 均拦截）。"""
    res = screener.screen_text(text)
    if res.is_blocked or not res.allow_cloud_sync:
        return f"内容触发出站安全策略（{res.classification.value}）: {', '.join(res.findings)}"
    return None


def _is_remote_edited_after_baseline(remote_edited: str, saved_baseline: str) -> bool:
    """判断 Notion 远端编辑时间是否真正晚于上次本地同步基准。

    Notion API 的 last_edited_time 常按分钟截断（如 ...:00.000Z）；
    当历史同步基准记录了带微秒的本地时间且远端时间 <= 基准时，不误判为远端独立编辑。
    """
    if not remote_edited or not saved_baseline:
        return False
    if remote_edited == saved_baseline:
        return False
    remote_dt = _parse_iso_utc(remote_edited)
    saved_dt = _parse_iso_utc(saved_baseline)
    if remote_dt is not None and saved_dt is not None:
        return remote_dt > saved_dt
    return remote_edited != saved_baseline


class NotionSyncEngine:
    """负责 Notion 六库初始化、增量幂等同步、冲突检测与失败重试恢复。"""

    def __init__(
        self,
        db: DatabaseManager,
        client: NotionAPIClient,
        screener: SensitiveContentScreener,
        audit: AuditManager,
        config: NotionConfig | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._client = client
        self._screener = screener
        self._audit = audit
        self._config = config or NotionConfig()
        self._logger = logger or logging.getLogger("pmos.notion.sync")

    # ------------------------------------------------------------------
    # 6 库登记与初始化
    # ------------------------------------------------------------------
    def get_registered_databases(self) -> dict[NotionEntityType, str]:
        result: dict[NotionEntityType, str] = {}
        # 先加载配置文件中的显式 ID
        for k, v in self._config.database_ids.items():
            if v and v.strip():
                try:
                    result[NotionEntityType(k.strip().lower())] = v.strip()
                except ValueError:
                    continue
        # 数据库持久化记录优先级高于空配置
        rows = self._db.query_all("SELECT entity_type, database_id FROM notion_databases")
        for row in rows:
            try:
                result[NotionEntityType(row["entity_type"])] = row["database_id"]
            except ValueError:
                continue
        return result

    def register_database_id(
        self,
        entity_type: NotionEntityType,
        database_id: str,
        *,
        parent_page_id: str = "",
        title: str | None = None,
    ) -> None:
        now = _utc_iso()
        db_title = title or NOTION_DATABASE_TITLES[entity_type]

        def _upsert(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO notion_databases (entity_type, database_id, title, parent_page_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(entity_type) DO UPDATE SET
                    database_id = excluded.database_id,
                    title = excluded.title,
                    parent_page_id = excluded.parent_page_id,
                    updated_at = excluded.updated_at
                """,
                (entity_type.value, database_id.strip(), db_title, parent_page_id.strip(), now, now),
            )

        self._db.write_transaction(_upsert)

    def setup_databases(
        self,
        parent_page_id: str | None = None,
        *,
        actor: str = "system",
    ) -> dict[NotionEntityType, str]:
        """在指定父页面下幂等创建全部 6 大 Notion 镜像数据库并持久化其 Database ID。"""
        existing = self.get_registered_databases()
        resolved_parent = (parent_page_id or self._config.parent_page_id or "").strip()

        for entity_type in NotionEntityType:
            if entity_type in existing and existing[entity_type]:
                continue
            if not resolved_parent:
                raise ValidationError(
                    f"缺少 Notion parent_page_id 且数据库 {entity_type.value} 尚未登记 ID，无法自动建库"
                )
            created = self._client.create_database(
                parent_page_id=resolved_parent,
                title=NOTION_DATABASE_TITLES[entity_type],
                properties=build_database_schema(entity_type),
            )
            db_id = str(created.get("id") or "").strip()
            if not db_id:
                raise NotionSyncError(f"Notion 建库响应缺少 id 字段 ({entity_type.value})")
            self.register_database_id(
                entity_type,
                db_id,
                parent_page_id=resolved_parent,
            )
            existing[entity_type] = db_id

        self._audit.record(
            actor=actor,
            action="notion.setup_databases",
            target_type="notion",
            target_id=resolved_parent or "configured",
            details={"databases": {k.value: v for k, v in existing.items()}},
        )
        return existing

    # ------------------------------------------------------------------
    # 同步状态查询
    # ------------------------------------------------------------------
    def list_mappings(
        self,
        *,
        entity_type: NotionEntityType | None = None,
        sync_status: str | None = None,
        limit: int = 500,
    ) -> list[SyncMappingRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if entity_type is not None:
            clauses.append("entity_type = ?")
            params.append(entity_type.value)
        if sync_status is not None:
            clauses.append("sync_status = ?")
            params.append(sync_status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        rows = self._db.query_all(
            f"SELECT * FROM notion_sync_mappings {where} ORDER BY updated_at DESC LIMIT ?",
            tuple(params),
        )
        return [self._row_to_mapping(r) for r in rows]

    def get_sync_summary(self) -> dict[str, Any]:
        rows = self._db.query_all(
            """
            SELECT sync_status, COUNT(*) AS cnt, MAX(last_synced_at) AS last_at
            FROM notion_sync_mappings
            GROUP BY sync_status
            """
        )
        by_status: dict[str, int] = {}
        total = 0
        last_at: str | None = None
        for r in rows:
            cnt = int(r["cnt"])
            by_status[r["sync_status"]] = cnt
            total += cnt
            if r["last_at"] and (last_at is None or r["last_at"] > last_at):
                last_at = r["last_at"]
        dbs = self.get_registered_databases()
        return {
            "notion_credential_configured": self._client.has_token(),
            "databases_configured": len(dbs),
            "database_ids": {k.value: v for k, v in dbs.items()},
            "total_records": total,
            "by_status": by_status,
            "last_synced_at": last_at,
        }

    # ------------------------------------------------------------------
    # 全量 / 增量同步与失败重试
    # ------------------------------------------------------------------
    def sync_all(
        self,
        *,
        full_sync: bool = False,
        force_local_authoritative: bool = False,
        parent_page_id: str | None = None,
        actor: str = "system",
        create_missing: bool = True,
    ) -> NotionSyncReport:
        """同步全部 6 大本地实体表至 Notion 云端镜像。"""
        if not self._client.has_token():
            raise NotionAuthError(
                "Blocked by external authorization: 尚未配置 Notion Token，无法执行云端镜像同步"
            )

        databases = self.get_registered_databases()
        if not all(databases.get(kind) for kind in NotionEntityType):
            # 可选备份方式的建库有独立确认。任务排队期间配置可能变化，使用前再检查一次。
            if not create_missing:
                raise NotionAuthError("Notion 镜像库尚未配齐，请先在备份页确认初始化")
            databases = self.setup_databases(parent_page_id=parent_page_id, actor=actor)

        latest_backup_ref = self._get_latest_backup_reference()
        stats: dict[str, dict[str, int]] = {
            et.value: {"synced": 0, "skipped": 0, "blocked": 0, "conflict": 0, "retry": 0}
            for et in NotionEntityType
        }
        conflicts: list[dict[str, Any]] = []
        errors: list[str] = []

        for entity_type in NotionEntityType:
            db_id = databases[entity_type]
            records = self._load_local_entities(entity_type, latest_backup_ref=latest_backup_ref)
            for item in records:
                outcome = self._sync_single_entity(
                    entity_type=entity_type,
                    entity_id=item["entity_id"],
                    database_id=db_id,
                    properties=item["properties"],
                    local_updated_at=item["updated_at"],
                    sensitive_blocked_reason=item.get("blocked_reason"),
                    full_sync=full_sync,
                    force_local_authoritative=force_local_authoritative,
                    actor=actor,
                )
                bucket = stats[entity_type.value]
                if outcome["state"] == "synced":
                    bucket["synced"] += 1
                elif outcome["state"] == "skipped":
                    bucket["skipped"] += 1
                elif outcome["state"] == "blocked":
                    bucket["blocked"] += 1
                elif outcome["state"] == "conflict":
                    bucket["conflict"] += 1
                    conflicts.append(outcome)
                else:
                    bucket["retry"] += 1
                    if outcome.get("error"):
                        errors.append(str(outcome["error"]))

        report = NotionSyncReport(
            synced_count=sum(v["synced"] for v in stats.values()),
            skipped_unchanged=sum(v["skipped"] for v in stats.values()),
            blocked_sensitive=sum(v["blocked"] for v in stats.values()),
            conflict_count=sum(v["conflict"] for v in stats.values()),
            retry_queued_count=sum(v["retry"] for v in stats.values()),
            by_entity=stats,
            conflicts=conflicts,
            errors=errors[:50],
        )
        self._audit.record(
            actor=actor,
            action="notion.sync_all",
            target_type="notion",
            target_id="all_databases",
            details={
                "full_sync": full_sync,
                "synced_count": report.synced_count,
                "skipped_unchanged": report.skipped_unchanged,
                "blocked_sensitive": report.blocked_sensitive,
                "conflict_count": report.conflict_count,
                "retry_queued_count": report.retry_queued_count,
            },
        )
        return report

    def retry_failed_syncs(
        self,
        *,
        force_local_authoritative: bool = False,
        actor: str = "system",
    ) -> NotionSyncReport:
        """专门重试处于 pending_retry / failed 状态的失败同步记录。"""
        if not self._client.has_token():
            raise NotionAuthError(
                "Blocked by external authorization: 尚未配置 Notion Token，无法重试同步"
            )
        databases = self.get_registered_databases()
        latest_backup_ref = self._get_latest_backup_reference()
        pending_rows = self._db.query_all(
            "SELECT * FROM notion_sync_mappings WHERE sync_status IN ('pending_retry', 'failed')"
        )
        pending_keys = {(row["entity_type"], row["entity_id"]) for row in pending_rows}

        stats: dict[str, dict[str, int]] = {
            et.value: {"synced": 0, "skipped": 0, "blocked": 0, "conflict": 0, "retry": 0}
            for et in NotionEntityType
        }
        conflicts: list[dict[str, Any]] = []
        errors: list[str] = []

        for entity_type in NotionEntityType:
            db_id = databases.get(entity_type)
            if not db_id:
                continue
            records = self._load_local_entities(entity_type, latest_backup_ref=latest_backup_ref)
            for item in records:
                if (entity_type.value, item["entity_id"]) not in pending_keys:
                    continue
                outcome = self._sync_single_entity(
                    entity_type=entity_type,
                    entity_id=item["entity_id"],
                    database_id=db_id,
                    properties=item["properties"],
                    local_updated_at=item["updated_at"],
                    sensitive_blocked_reason=item.get("blocked_reason"),
                    full_sync=True,
                    force_local_authoritative=force_local_authoritative,
                    actor=actor,
                )
                bucket = stats[entity_type.value]
                if outcome["state"] == "synced":
                    bucket["synced"] += 1
                elif outcome["state"] == "conflict":
                    bucket["conflict"] += 1
                    conflicts.append(outcome)
                elif outcome["state"] == "blocked":
                    bucket["blocked"] += 1
                else:
                    bucket["retry"] += 1
                    if outcome.get("error"):
                        errors.append(str(outcome["error"]))

        return NotionSyncReport(
            synced_count=sum(v["synced"] for v in stats.values()),
            skipped_unchanged=0,
            blocked_sensitive=sum(v["blocked"] for v in stats.values()),
            conflict_count=sum(v["conflict"] for v in stats.values()),
            retry_queued_count=sum(v["retry"] for v in stats.values()),
            by_entity=stats,
            conflicts=conflicts,
            errors=errors[:50],
        )

    # ------------------------------------------------------------------
    # 单条实体同步、冲突检测与持久化映射
    # ------------------------------------------------------------------
    def _sync_single_entity(
        self,
        *,
        entity_type: NotionEntityType,
        entity_id: str,
        database_id: str,
        properties: dict[str, Any],
        local_updated_at: str,
        sensitive_blocked_reason: str | None,
        full_sync: bool,
        force_local_authoritative: bool,
        actor: str,
        expected_remote: str | None = None,
        expected_remote_projection: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        # 1. 敏感内容强过滤（含最终序列化属性全字段出站终检，绝不允许上传）
        if sensitive_blocked_reason is None:
            from app.security.egress import EgressDestination, payload_passes_egress

            final_egress = payload_passes_egress(
                self._screener, properties, destination=EgressDestination.CLOUD_NOTION
            )
            if not final_egress.allowed:
                sensitive_blocked_reason = final_egress.reason

        if sensitive_blocked_reason:
            self._upsert_mapping(
                entity_type=entity_type,
                entity_id=entity_id,
                database_id=database_id,
                remote_page_id="",
                local_fingerprint="",
                local_updated_at=local_updated_at,
                remote_last_edited_time="",
                sync_status="blocked_sensitive",
                retry_count=0,
                last_error=sensitive_blocked_reason,
                last_synced_at=None,
            )
            self._audit.record(
                actor=actor,
                action="notion.blocked_sensitive",
                target_type=entity_type.value,
                target_id=entity_id,
                details={"reason": sensitive_blocked_reason},
            )
            return {"state": "blocked", "entity_type": entity_type.value, "entity_id": entity_id}

        fingerprint = compute_payload_fingerprint(properties)
        existing = self._get_mapping(entity_type, entity_id)

        # 2. 增量跳过（未变更且已同步）
        if (
            not full_sync
            and existing is not None
            and existing.sync_status == "synced"
            and existing.remote_page_id
            and existing.local_fingerprint == fingerprint
        ):
            return {"state": "skipped", "entity_type": entity_type.value, "entity_id": entity_id}

        # 3. 执行幂等 Upsert + 远端冲突检测
        try:
            if existing is not None and existing.remote_page_id:
                remote_page = self._client.retrieve_page(existing.remote_page_id)
                remote_edited = str(remote_page.get("last_edited_time") or "")
                remote_proj = _extract_editable_projection(entity_type, remote_page.get("properties") or {})
                outgoing_proj = _extract_editable_projection(entity_type, properties)
                if expected_remote and remote_edited != expected_remote:
                    raise ValidationError("远端在核对后又有变动，请重新读取")
                if (
                    expected_remote_projection is not None
                    and remote_proj != expected_remote_projection
                ):
                    raise ValidationError("远端内容在核对后已变化（含同时间戳改写），原裁决已作废，请重新核对")
                # 已有未解决冲突时，未显式强制本地权威则不得绕过冲突直接覆写远端
                if (
                    existing.sync_status == "conflict"
                    and existing.local_fingerprint
                    and not force_local_authoritative
                ):
                    self._save_comparison(entity_type, entity_id, remote_page)
                    return {
                        "state": "conflict",
                        "entity_type": entity_type.value,
                        "entity_id": entity_id,
                        "remote_page_id": existing.remote_page_id,
                        "reason": existing.last_error or "存在未解决的远端冲突，已拒绝覆盖",
                    }
                baseline_proj = _parse_projection(existing.synced_projection_json)
                time_advanced = bool(
                    existing.remote_last_edited_time
                    and remote_edited
                    and _is_remote_edited_after_baseline(remote_edited, existing.remote_last_edited_time)
                )
                is_bidirectional = entity_type in (NotionEntityType.PROJECTS, NotionEntityType.KNOWLEDGE)

                # 旧库升级无基线保护（同时覆盖直推、定时任务与中断任务恢复）：
                # 仅当远端与本地可编辑字段完全一致且时间戳未前进时才只读建立基线；
                # 任何差异一律保留双端快照并转入冲突队列，严禁无基线覆盖远端。
                if is_bidirectional and not baseline_proj and not force_local_authoritative:
                    if not time_advanced and remote_proj == outgoing_proj:
                        now_base = _utc_iso()
                        self._upsert_mapping(
                            entity_type=entity_type,
                            entity_id=entity_id,
                            database_id=database_id,
                            remote_page_id=existing.remote_page_id,
                            local_fingerprint=fingerprint,
                            local_updated_at=local_updated_at,
                            remote_last_edited_time=remote_edited or existing.remote_last_edited_time,
                            synced_projection_json=_dump_projection(outgoing_proj),
                            sync_status="synced",
                            retry_count=0,
                            last_error="",
                            last_synced_at=now_base,
                        )
                        return {
                            "state": "synced",
                            "entity_type": entity_type.value,
                            "entity_id": entity_id,
                            "page_id": existing.remote_page_id,
                            "baseline_initialized": True,
                        }
                    conflict_msg = (
                        f"旧映射缺少字段基线且本地与 Notion 远端内容存在差异"
                        f"（远端编辑时间 {remote_edited}）；已保留远端与本地双端快照并转入冲突队列，拒绝无基线覆盖。"
                    )
                    self._upsert_mapping(
                        entity_type=entity_type,
                        entity_id=entity_id,
                        database_id=database_id,
                        remote_page_id=existing.remote_page_id,
                        local_fingerprint=existing.local_fingerprint,
                        local_updated_at=local_updated_at,
                        remote_last_edited_time=existing.remote_last_edited_time,
                        synced_projection_json=existing.synced_projection_json,
                        sync_status="conflict",
                        retry_count=existing.retry_count,
                        last_error=conflict_msg,
                        last_synced_at=existing.last_synced_at,
                    )
                    self._audit.record(
                        actor=actor,
                        action="notion.conflict_detected",
                        target_type=entity_type.value,
                        target_id=entity_id,
                        details={
                            "remote_page_id": existing.remote_page_id,
                            "expected_remote_time": existing.remote_last_edited_time,
                            "actual_remote_time": remote_edited,
                            "missing_baseline_conflict": True,
                        },
                    )
                    self._save_comparison(entity_type, entity_id, remote_page)
                    return {
                        "state": "conflict",
                        "entity_type": entity_type.value,
                        "entity_id": entity_id,
                        "remote_page_id": existing.remote_page_id,
                        "reason": conflict_msg,
                    }

                # 冲突检测：远端编辑时间前进，或（针对双向实体）远端可编辑投影相对上次同步基线已变化（即使时间戳未变）
                remote_proj_changed = bool(
                    baseline_proj
                    and remote_proj
                    and any(
                        remote_proj.get(k, "") != baseline_proj.get(k, "")
                        and remote_proj.get(k, "") != outgoing_proj.get(k, "")
                        for k in baseline_proj
                    )
                )
                if (time_advanced or remote_proj_changed) and not force_local_authoritative:
                    conflict_msg = (
                        f"检测到 Notion 远端页面于 {remote_edited} 被独立编辑"
                        f"（上次本地同步基准：{existing.remote_last_edited_time}，"
                        f"{'时间戳前进' if time_advanced else '同时间戳字段投影变化'}）；"
                        "已保留本地 SQLite 权威数据，拒绝静默覆盖。"
                    )
                    self._upsert_mapping(
                        entity_type=entity_type,
                        entity_id=entity_id,
                        database_id=database_id,
                        remote_page_id=existing.remote_page_id,
                        local_fingerprint=existing.local_fingerprint,
                        local_updated_at=local_updated_at,
                        remote_last_edited_time=existing.remote_last_edited_time,
                        synced_projection_json=existing.synced_projection_json,
                        sync_status="conflict",
                        retry_count=existing.retry_count,
                        last_error=conflict_msg,
                        last_synced_at=existing.last_synced_at,
                    )
                    self._audit.record(
                        actor=actor,
                        action="notion.conflict_detected",
                        target_type=entity_type.value,
                        target_id=entity_id,
                        details={
                            "remote_page_id": existing.remote_page_id,
                            "expected_remote_time": existing.remote_last_edited_time,
                            "actual_remote_time": remote_edited,
                            "same_timestamp_projection_conflict": remote_proj_changed and not time_advanced,
                        },
                    )
                    self._save_comparison(entity_type, entity_id, remote_page)
                    return {
                        "state": "conflict",
                        "entity_type": entity_type.value,
                        "entity_id": entity_id,
                        "remote_page_id": existing.remote_page_id,
                        "reason": conflict_msg,
                    }

                updated_page = self._client.update_page(
                    page_id=existing.remote_page_id,
                    properties=properties,
                )
                page_id = str(updated_page.get("id") or existing.remote_page_id)
                new_remote_time = str(updated_page.get("last_edited_time") or _utc_iso())
            else:
                created_page = self._client.create_page(
                    database_id=database_id,
                    properties=properties,
                )
                page_id = str(created_page.get("id") or "")
                new_remote_time = str(created_page.get("last_edited_time") or _utc_iso())

            now = _utc_iso()
            confirmed_proj_json = _dump_projection(_extract_editable_projection(entity_type, properties))
            self._upsert_mapping(
                entity_type=entity_type,
                entity_id=entity_id,
                database_id=database_id,
                remote_page_id=page_id,
                local_fingerprint=fingerprint,
                local_updated_at=local_updated_at,
                remote_last_edited_time=new_remote_time,
                synced_projection_json=confirmed_proj_json,
                sync_status="synced",
                retry_count=0,
                last_error="",
                last_synced_at=now,
            )
            # 同步维护旧 sync_records 兼容视图（仅针对 assets）
            if entity_type == NotionEntityType.ASSETS:
                self._sync_legacy_asset_record(
                    asset_id=entity_id,
                    remote_page_id=page_id,
                    remote_version=new_remote_time,
                    sync_status="synced",
                    last_synced_at=now,
                )
            return {"state": "synced", "entity_type": entity_type.value, "entity_id": entity_id, "page_id": page_id}

        except NotionAuthError:
            raise
        except NotionSyncError as exc:
            prev_retries = existing.retry_count if existing is not None else 0
            self._upsert_mapping(
                entity_type=entity_type,
                entity_id=entity_id,
                database_id=database_id,
                remote_page_id=existing.remote_page_id if existing else "",
                local_fingerprint=existing.local_fingerprint if existing else "",
                local_updated_at=local_updated_at,
                remote_last_edited_time=existing.remote_last_edited_time if existing else "",
                sync_status="pending_retry",
                retry_count=prev_retries + 1,
                last_error=str(exc),
                last_synced_at=existing.last_synced_at if existing else None,
            )
            if entity_type == NotionEntityType.ASSETS:
                self._sync_legacy_asset_record(
                    asset_id=entity_id,
                    remote_page_id=existing.remote_page_id if existing else "",
                    remote_version="",
                    sync_status="pending_retry",
                    last_synced_at=None,
                )
            return {
                "state": "retry",
                "entity_type": entity_type.value,
                "entity_id": entity_id,
                "error": str(exc),
            }

    # ------------------------------------------------------------------
    # 本地 6 类实体数据读取与安全筛查
    # ------------------------------------------------------------------
    def _load_local_entities(
        self, entity_type: NotionEntityType, *, latest_backup_ref: str
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        max_attach_bytes = self._config.max_attachment_size_mb * 1024 * 1024

        with self._db.read_connection() as conn:
            if entity_type == NotionEntityType.PROJECTS:
                rows = conn.execute("SELECT * FROM projects ORDER BY created_at ASC").fetchall()
                for r in rows:
                    d = dict(r)
                    d["tech_stack"] = json.loads(d.get("tech_stack") or "[]")
                    blocked_reason = _check_cloud_egress_text(
                        self._screener,
                        "\n".join(
                            str(d.get(k, "") or "")
                            for k in (
                                "name",
                                "description",
                                "progress_summary",
                                "goals",
                                "plan_summary",
                                "technical_notes",
                                "retrospective",
                            )
                        ),
                    )
                    results.append(
                        {
                            "entity_id": d["id"],
                            "updated_at": d["updated_at"],
                            "blocked_reason": blocked_reason,
                            "properties": serialize_project_properties(d),
                        }
                    )
            elif entity_type == NotionEntityType.ASSETS:
                rows = conn.execute("SELECT * FROM assets ORDER BY created_at ASC").fetchall()
                for r in rows:
                    d = dict(r)
                    sec = SecurityClassification(d["security_classification"])
                    blocked_reason: str | None = None
                    tag_rows = conn.execute(
                        "SELECT tag FROM asset_tags WHERE asset_id = ?", (d["id"],)
                    ).fetchall()
                    tags = [tr["tag"] for tr in tag_rows]
                    if sec in (
                        SecurityClassification.SENSITIVE_EXCLUDED,
                        SecurityClassification.RESTRICTED,
                    ):
                        blocked_reason = f"安全分级为 {sec.value}，禁止云端同步"
                    else:
                        tags_text = " ".join(tags)
                        blocked_reason = _check_cloud_egress_text(
                            self._screener,
                            f"{d['name']}\n{d['description']}\n{d['usage_instructions']}\n"
                            f"{d.get('user_attitude_note', '')}\n{tags_text}",
                        )

                    rel_rows = conn.execute(
                        """
                        SELECT relation_type, target_asset_id FROM asset_relations WHERE source_asset_id = ?
                        """,
                        (d["id"],),
                    ).fetchall()
                    rel_summary = ", ".join(
                        f"{rr['relation_type']}:{rr['target_asset_id'][:8]}" for rr in rel_rows
                    )

                    # 大二进制与附件策略判断
                    ver_row = conn.execute(
                        "SELECT file_size FROM asset_versions WHERE asset_id = ? ORDER BY version_number DESC LIMIT 1",
                        (d["id"],),
                    ).fetchone()
                    file_size = int(ver_row["file_size"]) if ver_row else 0
                    loc = Path(d["source_location"]) if d.get("source_location") else None
                    ext = loc.suffix.lower() if loc else ""
                    if file_size > max_attach_bytes:
                        attach_policy = "metadata_and_backup_ref_only"
                    elif ext in {".png", ".jpg", ".jpeg", ".webp", ".svg", ".md", ".txt"}:
                        attach_policy = "preview_eligible"
                    else:
                        attach_policy = "metadata_only"

                    results.append(
                        {
                            "entity_id": d["id"],
                            "updated_at": d["updated_at"],
                            "blocked_reason": blocked_reason,
                            "properties": serialize_asset_properties(
                                d,
                                tags=tags,
                                related_summary=rel_summary,
                                backup_reference=latest_backup_ref,
                                attachment_policy=attach_policy,
                            ),
                        }
                    )
            elif entity_type == NotionEntityType.VERSIONS:
                rows = conn.execute(
                    """
                    SELECT av.*, a.name AS asset_name, a.security_classification AS sec_cls
                    FROM asset_versions av
                    JOIN assets a ON a.id = av.asset_id
                    ORDER BY av.created_at ASC
                    """
                ).fetchall()
                for r in rows:
                    d = dict(r)
                    sec = SecurityClassification(d["sec_cls"])
                    blocked = (
                        f"所属资产安全分级为 {sec.value}，禁止同步版本"
                        if sec
                        in (
                            SecurityClassification.SENSITIVE_EXCLUDED,
                            SecurityClassification.RESTRICTED,
                        )
                        else _check_cloud_egress_text(
                            self._screener,
                            f"{d.get('asset_name', '')}\n{d.get('change_description', '')}\n{d.get('storage_uri', '')}",
                        )
                    )
                    results.append(
                        {
                            "entity_id": d["id"],
                            "updated_at": d["created_at"],
                            "blocked_reason": blocked,
                            "properties": serialize_version_properties(d, asset_name=d["asset_name"]),
                        }
                    )
            elif entity_type == NotionEntityType.KNOWLEDGE:
                rows = conn.execute("SELECT * FROM knowledge ORDER BY created_at ASC").fetchall()
                for r in rows:
                    d = dict(r)
                    ka_rows = conn.execute(
                        "SELECT asset_id FROM knowledge_assets WHERE knowledge_id = ?", (d["id"],)
                    ).fetchall()
                    d["source_asset_ids"] = [kr["asset_id"] for kr in ka_rows]
                    blocked = _check_cloud_egress_text(
                        self._screener,
                        "\n".join(
                            [
                                str(d.get("title", "") or ""),
                                str(d.get("content", "") or ""),
                                str(d.get("applicable_conditions", "") or ""),
                                str(d.get("limitations", "") or ""),
                                str(d.get("source_citations", "") or ""),
                                str(d.get("core_concepts", "") or ""),
                            ]
                        ),
                    )
                    results.append(
                        {
                            "entity_id": d["id"],
                            "updated_at": d["updated_at"],
                            "blocked_reason": blocked,
                            "properties": serialize_knowledge_properties(d),
                        }
                    )
            elif entity_type == NotionEntityType.VALIDATION_RECORDS:
                rows = conn.execute(
                    """
                    SELECT vr.*, a.security_classification AS sec_cls
                    FROM validation_records vr
                    LEFT JOIN asset_versions av ON av.id = vr.asset_version_id
                    LEFT JOIN assets a ON a.id = av.asset_id
                    ORDER BY vr.created_at ASC
                    """
                ).fetchall()
                for r in rows:
                    d = dict(r)
                    sec_raw = d.get("sec_cls") or SecurityClassification.INTERNAL.value
                    sec = SecurityClassification(sec_raw)
                    blocked = (
                        f"所属资产安全分级为 {sec.value}，禁止云端同步验证记录"
                        if sec
                        in (
                            SecurityClassification.SENSITIVE_EXCLUDED,
                            SecurityClassification.RESTRICTED,
                        )
                        else _check_cloud_egress_text(
                            self._screener,
                            f"{d.get('details', '')}\n{d.get('environment', '')}\n{d.get('evidence_uri', '')}",
                        )
                    )
                    results.append(
                        {
                            "entity_id": d["id"],
                            "updated_at": d["created_at"],
                            "blocked_reason": blocked,
                            "properties": serialize_validation_properties(d),
                        }
                    )
            elif entity_type == NotionEntityType.SOURCES:
                rows = conn.execute("SELECT * FROM source_registry ORDER BY id ASC").fetchall()
                for r in rows:
                    d = dict(r)
                    blocked = _check_cloud_egress_text(self._screener, str(d.get("source_location") or ""))
                    results.append(
                        {
                            "entity_id": d["id"],
                            "updated_at": d.get("last_scanned_at") or "",
                            "blocked_reason": blocked,
                            "properties": serialize_source_properties(d),
                        }
                    )
        return results

    def _get_latest_backup_reference(self) -> str:
        row = self._db.query_one(
            """
            SELECT backup_path, archive_sha256, created_at
            FROM backup_records
            WHERE status = 'completed'
            ORDER BY created_at DESC
            LIMIT 1
            """
        )
        if row is None:
            return "no_backup_yet"
        return f"{Path(row['backup_path']).name} (sha256:{str(row['archive_sha256'])[:12]})"

    def _get_mapping(
        self, entity_type: NotionEntityType, entity_id: str
    ) -> SyncMappingRecord | None:
        row = self._db.query_one(
            "SELECT * FROM notion_sync_mappings WHERE entity_type = ? AND entity_id = ?",
            (entity_type.value, entity_id),
        )
        return self._row_to_mapping(row) if row is not None else None

    @staticmethod
    def _row_to_mapping(row: sqlite3.Row) -> SyncMappingRecord:
        return SyncMappingRecord(
            id=row["id"],
            entity_type=NotionEntityType(row["entity_type"]),
            entity_id=row["entity_id"],
            database_id=row["database_id"],
            remote_page_id=row["remote_page_id"],
            local_fingerprint=row["local_fingerprint"],
            local_updated_at=row["local_updated_at"],
            remote_last_edited_time=row["remote_last_edited_time"],
            synced_projection_json=(
                str(row["synced_projection_json"] or "")
                if "synced_projection_json" in row.keys()
                else ""
            ),
            sync_status=row["sync_status"],
            retry_count=int(row["retry_count"]),
            last_error=row["last_error"],
            last_synced_at=row["last_synced_at"],
            updated_at=row["updated_at"],
        )

    def _upsert_mapping(
        self,
        *,
        entity_type: NotionEntityType,
        entity_id: str,
        database_id: str,
        remote_page_id: str,
        local_fingerprint: str,
        local_updated_at: str,
        remote_last_edited_time: str,
        sync_status: str,
        retry_count: int,
        last_error: str,
        last_synced_at: str | None,
        synced_projection_json: str | None = None,
    ) -> None:
        now = _utc_iso()
        mapping_id = str(uuid.uuid4())
        proj_val = synced_projection_json if synced_projection_json is not None else ""
        keep_old_proj = synced_projection_json is None

        def _write(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO notion_sync_mappings (
                    id, entity_type, entity_id, database_id, remote_page_id,
                    local_fingerprint, local_updated_at, remote_last_edited_time,
                    synced_projection_json,
                    sync_status, retry_count, last_error, last_synced_at,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(entity_type, entity_id) DO UPDATE SET
                    database_id = excluded.database_id,
                    remote_page_id = CASE WHEN excluded.remote_page_id <> '' THEN excluded.remote_page_id ELSE notion_sync_mappings.remote_page_id END,
                    local_fingerprint = excluded.local_fingerprint,
                    local_updated_at = excluded.local_updated_at,
                    remote_last_edited_time = excluded.remote_last_edited_time,
                    synced_projection_json = CASE WHEN ? THEN notion_sync_mappings.synced_projection_json ELSE excluded.synced_projection_json END,
                    sync_status = excluded.sync_status,
                    retry_count = excluded.retry_count,
                    last_error = excluded.last_error,
                    last_synced_at = COALESCE(excluded.last_synced_at, notion_sync_mappings.last_synced_at),
                    updated_at = excluded.updated_at
                """,
                (
                    mapping_id,
                    entity_type.value,
                    entity_id,
                    database_id,
                    remote_page_id,
                    local_fingerprint,
                    local_updated_at,
                    remote_last_edited_time,
                    proj_val,
                    sync_status,
                    retry_count,
                    last_error[:500],
                    last_synced_at,
                    now,
                    now,
                    1 if keep_old_proj else 0,
                ),
            )

        self._db.write_transaction(_write)

    def _sync_legacy_asset_record(
        self,
        *,
        asset_id: str,
        remote_page_id: str,
        remote_version: str,
        sync_status: str,
        last_synced_at: str | None,
    ) -> None:
        def _write(conn: sqlite3.Connection) -> None:
            ver_row = conn.execute(
                "SELECT current_version FROM assets WHERE id = ?", (asset_id,)
            ).fetchone()
            local_ver = int(ver_row["current_version"]) if ver_row else 1
            conn.execute(
                """
                INSERT INTO sync_records (
                    id, asset_id, provider, remote_id, local_version,
                    remote_version, sync_status, last_synced_at
                )
                VALUES (?, ?, 'notion', ?, ?, ?, ?, ?)
                ON CONFLICT(asset_id, provider) DO UPDATE SET
                    remote_id = CASE WHEN excluded.remote_id <> '' THEN excluded.remote_id ELSE sync_records.remote_id END,
                    local_version = excluded.local_version,
                    remote_version = excluded.remote_version,
                    sync_status = excluded.sync_status,
                    last_synced_at = COALESCE(excluded.last_synced_at, sync_records.last_synced_at)
                """,
                (
                    str(uuid.uuid4()),
                    asset_id,
                    remote_page_id,
                    local_ver,
                    remote_version,
                    sync_status,
                    last_synced_at,
                ),
            )

        self._db.write_transaction(_write)

    # ------------------------------------------------------------------
    # v2.0 受控双向同步：从 Notion 拉取远端非敏感变更 + 冲突裁决
    # ------------------------------------------------------------------
    def _query_all_database_pages(self, db_id: str) -> list[dict[str, Any]]:
        """循环读取 Notion 数据库全部分页，避免仅拉取第一页 100 条。"""
        pages: list[dict[str, Any]] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()
        while True:
            resp = self._client.query_database(db_id, start_cursor=cursor, page_size=100)
            batch = resp.get("results") or []
            pages.extend(p for p in batch if isinstance(p, dict))
            if not resp.get("has_more"):
                break
            next_cursor = resp.get("next_cursor")
            if not next_cursor or str(next_cursor) in seen_cursors:
                break
            seen_cursors.add(str(next_cursor))
            cursor = str(next_cursor)
        return pages

    def pull_remote_changes(
        self,
        *,
        entity_types: tuple[NotionEntityType, ...] = (
            NotionEntityType.PROJECTS,
            NotionEntityType.KNOWLEDGE,
        ),
        actor: str = "notion_pull",
        accepted_page: dict[str, Any] | None = None,
    ) -> NotionPullReport:
        """双向同步拉取：三方字段级安全比对，严防 1900 字截断回写毁掉本地超长原文。"""
        if not self._client.has_token():
            raise NotionAuthError(
                "Blocked by external authorization: 尚未配置 Notion Token，无法执行双向拉取"
            )
        databases = self.get_registered_databases()
        pulled = 0
        skipped = 0
        blocked = 0
        conflicts: list[dict[str, Any]] = []
        errors: list[str] = []

        for et in entity_types:
            db_id = databases.get(et)
            if not db_id:
                continue
            try:
                if accepted_page:
                    pages = [accepted_page]
                else:
                    pages = self._query_all_database_pages(db_id)
            except NotionSyncError as exc:
                errors.append(f"{et.value} 拉取失败: {exc}")
                continue

            for page in pages:
                if not isinstance(page, dict):
                    continue
                page_id = str(page.get("id") or "")
                props = page.get("properties") or {}
                remote_edited = str(page.get("last_edited_time") or "")
                internal_uuid = extract_property_text(props, "InternalUUID")
                if not internal_uuid:
                    continue

                mapping = self._get_mapping(et, internal_uuid)
                if mapping is None or page_id != mapping.remote_page_id:
                    continue
                if not accepted_page and mapping.sync_status == "conflict":
                    self._save_comparison(et, internal_uuid, page)
                    conflicts.append({"entity_type": et.value, "entity_id": internal_uuid, "reason": "等待人工裁决"})
                    continue

                local_row = self._db.query_one(
                    f"SELECT * FROM {et.value} WHERE id = ?", (internal_uuid,)
                )
                if local_row is None:
                    continue
                local_updated = str(local_row["updated_at"])
                local_modified = bool(mapping.local_updated_at and local_updated > mapping.local_updated_at)

                remote_time_advanced = (
                    not mapping.remote_last_edited_time
                    or _is_remote_edited_after_baseline(remote_edited, mapping.remote_last_edited_time)
                )
                remote_proj = _extract_editable_projection(et, props)
                baseline_proj = _parse_projection(mapping.synced_projection_json)
                if baseline_proj:
                    remote_proj_changed = any(
                        remote_proj.get(k, "") != baseline_proj.get(k, "") for k in baseline_proj
                    )
                else:
                    remote_proj_changed = _remote_content_differs_from_local_preview(et, props, local_row)

                if not accepted_page and not remote_time_advanced:
                    if remote_proj_changed:
                        msg = (
                            f"{et.value} {internal_uuid} 在相同远端时间戳下检测到双端并发改写，已保留双方差异转入冲突队列"
                            if local_modified
                            else f"{et.value} {internal_uuid} 在相同远端时间戳下检测到正文变化，已转入分歧队列待核对"
                        )
                        self._upsert_mapping(
                            entity_type=et,
                            entity_id=internal_uuid,
                            database_id=db_id,
                            remote_page_id=page_id or mapping.remote_page_id,
                            local_fingerprint=mapping.local_fingerprint,
                            local_updated_at=local_updated,
                            remote_last_edited_time=mapping.remote_last_edited_time,
                            synced_projection_json=mapping.synced_projection_json,
                            sync_status="conflict",
                            retry_count=mapping.retry_count,
                            last_error=msg,
                            last_synced_at=mapping.last_synced_at,
                        )
                        self._save_comparison(et, internal_uuid, page)
                        conflicts.append({"entity_type": et.value, "entity_id": internal_uuid, "reason": msg})
                        continue
                    skipped += 1
                    continue

                if et == NotionEntityType.PROJECTS:
                    if not accepted_page and local_modified:
                        msg = f"项目 {internal_uuid} 本地与 Notion 远端双向均有改动，保留本地权威数据"
                        self._upsert_mapping(
                            entity_type=et,
                            entity_id=internal_uuid,
                            database_id=db_id,
                            remote_page_id=page_id or mapping.remote_page_id,
                            local_fingerprint=mapping.local_fingerprint,
                            local_updated_at=local_updated,
                            remote_last_edited_time=mapping.remote_last_edited_time,
                            sync_status="conflict",
                            retry_count=mapping.retry_count,
                            last_error=msg,
                            last_synced_at=mapping.last_synced_at,
                        )
                        self._save_comparison(et, internal_uuid, page)
                        conflicts.append({"entity_type": et.value, "entity_id": internal_uuid, "reason": msg})
                        continue

                    merged_desc, desc_changed, desc_trunc_conflict = _merge_notion_text_field(
                        props, "Description", str(local_row["description"] or "")
                    )
                    if desc_trunc_conflict:
                        msg = (
                            f"项目 {internal_uuid} 本地描述超过 Notion 1900 字预览上限，"
                            "远端修改了截断预览，已拒绝截断回写并转入冲突队列"
                        )
                        self._upsert_mapping(
                            entity_type=et,
                            entity_id=internal_uuid,
                            database_id=db_id,
                            remote_page_id=page_id or mapping.remote_page_id,
                            local_fingerprint=mapping.local_fingerprint,
                            local_updated_at=local_updated,
                            remote_last_edited_time=mapping.remote_last_edited_time,
                            sync_status="conflict",
                            retry_count=mapping.retry_count,
                            last_error=msg,
                            last_synced_at=mapping.last_synced_at,
                        )
                        self._save_comparison(et, internal_uuid, page)
                        conflicts.append({"entity_type": et.value, "entity_id": internal_uuid, "reason": msg})
                        continue

                    new_status = extract_property_text(props, "Status") if "Status" in props else ""
                    valid_status = (
                        new_status
                        if new_status in {"active", "archived", "paused", "completed", "deprecated"}
                        else str(local_row["status"])
                    )
                    status_changed = valid_status != str(local_row["status"])
                    if not desc_changed and not status_changed:
                        skipped += 1
                        continue

                    screen = self._screener.screen_text(merged_desc)
                    if screen.is_blocked:
                        blocked += 1
                        continue
                    now = _utc_iso()

                    def _apply_proj(conn: sqlite3.Connection) -> None:
                        changed = conn.execute(
                            "UPDATE projects SET description = ?, status = ?, updated_at = ? WHERE id = ? AND updated_at = ?",
                            (merged_desc, valid_status, now, internal_uuid, local_updated),
                        )
                        if not changed.rowcount:
                            raise ValidationError("本机内容已经变化，请重新核对")
                        self._audit.record_in_tx(
                            conn,
                            actor=actor,
                            action="notion.pull_project",
                            target_type="project",
                            target_id=internal_uuid,
                            details={
                                "remote_page_id": page_id,
                                "remote_edited": remote_edited,
                                "desc_changed": desc_changed,
                                "status_changed": status_changed,
                            },
                        )

                    self._db.write_transaction(_apply_proj)
                    refreshed = self._db.query_one("SELECT * FROM projects WHERE id = ?", (internal_uuid,))
                    assert refreshed is not None
                    d = dict(refreshed)
                    d["tech_stack"] = json.loads(d.get("tech_stack") or "[]")
                    proj_props = serialize_project_properties(d)
                    new_fp = compute_payload_fingerprint(proj_props)
                    self._upsert_mapping(
                        entity_type=et,
                        entity_id=internal_uuid,
                        database_id=db_id,
                        remote_page_id=page_id or mapping.remote_page_id,
                        local_fingerprint=new_fp,
                        local_updated_at=now,
                        remote_last_edited_time=remote_edited,
                        synced_projection_json=_dump_projection(_extract_editable_projection(et, proj_props)),
                        sync_status="synced",
                        retry_count=0,
                        last_error="",
                        last_synced_at=now,
                    )
                    pulled += 1

                elif et == NotionEntityType.KNOWLEDGE:
                    if not accepted_page and local_modified:
                        msg = f"知识 {internal_uuid} 本地与 Notion 远端双向均有改动，保留本地权威数据"
                        self._upsert_mapping(
                            entity_type=et,
                            entity_id=internal_uuid,
                            database_id=db_id,
                            remote_page_id=page_id or mapping.remote_page_id,
                            local_fingerprint=mapping.local_fingerprint,
                            local_updated_at=local_updated,
                            remote_last_edited_time=mapping.remote_last_edited_time,
                            sync_status="conflict",
                            retry_count=mapping.retry_count,
                            last_error=msg,
                            last_synced_at=mapping.last_synced_at,
                        )
                        self._save_comparison(et, internal_uuid, page)
                        conflicts.append({"entity_type": et.value, "entity_id": internal_uuid, "reason": msg})
                        continue

                    merged_content, content_changed, content_trunc_conflict = _merge_notion_text_field(
                        props, "Content", str(local_row["content"] or "")
                    )
                    merged_cond, cond_changed, cond_trunc_conflict = _merge_notion_text_field(
                        props, "ApplicableConditions", str(local_row["applicable_conditions"] or "")
                    )
                    merged_lim, lim_changed, lim_trunc_conflict = _merge_notion_text_field(
                        props, "Limitations", str(local_row["limitations"] or "")
                    )

                    if content_trunc_conflict or cond_trunc_conflict or lim_trunc_conflict:
                        msg = (
                            f"知识 {internal_uuid} 本地超长字段超过 Notion 1900 字预览上限，"
                            "已拒绝截断回写并转入冲突队列"
                        )
                        self._upsert_mapping(
                            entity_type=et,
                            entity_id=internal_uuid,
                            database_id=db_id,
                            remote_page_id=page_id or mapping.remote_page_id,
                            local_fingerprint=mapping.local_fingerprint,
                            local_updated_at=local_updated,
                            remote_last_edited_time=mapping.remote_last_edited_time,
                            sync_status="conflict",
                            retry_count=mapping.retry_count,
                            last_error=msg,
                            last_synced_at=mapping.last_synced_at,
                        )
                        self._save_comparison(et, internal_uuid, page)
                        conflicts.append({"entity_type": et.value, "entity_id": internal_uuid, "reason": msg})
                        continue

                    if not (content_changed or cond_changed or lim_changed):
                        skipped += 1
                        continue

                    screen = self._screener.screen_text(f"{merged_content}\n{merged_cond}\n{merged_lim}")
                    if screen.is_blocked:
                        blocked += 1
                        continue

                    reset_status: ValidationStatus | None = None
                    if content_changed and str(local_row["validation_status"]) == ValidationStatus.VERIFIED.value:
                        reset_status = ValidationStatus.UNVERIFIED

                    def _apply_know(conn: sqlite3.Connection) -> None:
                        from app.classification.knowledge_manager import KnowledgeManager
                        current = conn.execute("SELECT updated_at FROM knowledge WHERE id=?", (internal_uuid,)).fetchone()
                        if not current or current["updated_at"] != local_updated:
                            raise ValidationError("知识版本已变化，请重新核对")
                        KnowledgeManager(self._db, self._audit).update_knowledge(
                            internal_uuid,
                            content=merged_content if content_changed else None,
                            applicable_conditions=merged_cond if cond_changed else None,
                            limitations=merged_lim if lim_changed else None,
                            validation_status=reset_status,
                            actor=actor,
                            operation="update",
                            change_reason=(
                                "从 Notion 受控合入（正文已变更，验证状态重置为待复核）"
                                if reset_status is not None
                                else "从 Notion 受控合入"
                            ),
                        )

                    self._db.atomic(_apply_know)
                    refreshed = self._db.query_one("SELECT * FROM knowledge WHERE id = ?", (internal_uuid,))
                    assert refreshed is not None
                    now = refreshed["updated_at"]
                    kd = dict(refreshed)
                    kd["source_asset_ids"] = [
                        r["asset_id"]
                        for r in self._db.query_all(
                            "SELECT asset_id FROM knowledge_assets WHERE knowledge_id = ?",
                            (internal_uuid,),
                        )
                    ]
                    know_props = serialize_knowledge_properties(kd)
                    new_fp = compute_payload_fingerprint(know_props)
                    self._upsert_mapping(
                        entity_type=et,
                        entity_id=internal_uuid,
                        database_id=db_id,
                        remote_page_id=page_id or mapping.remote_page_id,
                        local_fingerprint=new_fp,
                        local_updated_at=now,
                        remote_last_edited_time=remote_edited,
                        synced_projection_json=_dump_projection(_extract_editable_projection(et, know_props)),
                        sync_status="synced",
                        retry_count=0,
                        last_error="",
                        last_synced_at=now,
                    )
                    pulled += 1

        return NotionPullReport(
            pulled_updated=pulled,
            skipped_unchanged=skipped,
            conflicts_detected=len(conflicts),
            blocked_sensitive=blocked,
            conflicts=conflicts,
            errors=errors[:30],
        )

    def _save_comparison(self, et, key, page):
        if et not in (NotionEntityType.PROJECTS, NotionEntityType.KNOWLEDGE):
            return
        mapping = self._get_mapping(et, key)
        data = page.get("properties") or {}
        if not mapping or mapping.remote_page_id != page.get("id") or extract_property_text(data, "InternalUUID") != key:
            return
        fields = {"description":"Description","status":"Status"} if et == NotionEntityType.PROJECTS else {
            "content":"Content","applicable_conditions":"ApplicableConditions","limitations":"Limitations"}
        row = self._db.query_one(f"SELECT * FROM {et.value} WHERE id=?", (key,))
        if not row:
            return
        changes = []
        for field, prop in fields.items():
            if prop not in data:
                continue
            before = str(row[field] or "")
            after = extract_property_text(data, prop)
            if len(before) > _NOTION_PREVIEW_LIMIT and after == before[:_NOTION_PREVIEW_LIMIT]:
                continue
            if before != after:
                if self._screener.screen_text(before + "\n" + after).is_blocked or len(before) + len(after) > 60000:
                    return
                changes.append({"field": field, "before": before, "after": after})
        remote_proj_json = _dump_projection(_extract_editable_projection(et, data))

        def save(conn):
            conn.execute(
                """
                INSERT OR REPLACE INTO notion_comparisons (
                    id, remote_stamp, local_stamp, changes, remote_projection_json
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    mapping.id,
                    page.get("last_edited_time", ""),
                    row["updated_at"],
                    json.dumps(changes, ensure_ascii=False),
                    remote_proj_json,
                ),
            )
            conn.execute("UPDATE notion_sync_mappings SET updated_at=? WHERE id=?", (_utc_iso(), mapping.id))
        self._db.write_transaction(save)

    def resolve_conflict(
        self, *, entity_type: NotionEntityType | str, entity_id: str,
        resolution: str = "keep_local", actor: str = "user", expected_rev: int | None = None,
    ) -> dict[str, Any]:
        """Resolve only the page that was reviewed. No database-wide force flag."""
        et = NotionEntityType(entity_type)
        mapping = self._get_mapping(et, entity_id)
        if not mapping or mapping.sync_status != "conflict" or et not in (NotionEntityType.PROJECTS, NotionEntityType.KNOWLEDGE):
            raise ValidationError("请先核对冲突页面")
        snapshot = self._db.query_one("""SELECT n.*,v.rev FROM notion_comparisons n JOIN entity_versions v
            ON v.kind='notion' AND v.id=n.id WHERE n.id=?""", (mapping.id,))
        if not snapshot or not snapshot["remote_stamp"] or (expected_rev and snapshot["rev"] != expected_rev):
            raise ValidationError("请先拉取最新对照")
        expected_remote_proj = _parse_projection(
            str(snapshot["remote_projection_json"] or "")
            if "remote_projection_json" in snapshot.keys()
            else ""
        )
        remote = self._client.retrieve_page(mapping.remote_page_id)
        current_remote_proj = _extract_editable_projection(et, remote.get("properties") or {})
        if (
            remote.get("last_edited_time") != snapshot["remote_stamp"]
            or remote.get("id") != mapping.remote_page_id
            or extract_property_text(remote.get("properties", {}), "InternalUUID") != entity_id
            or not expected_remote_proj
            or current_remote_proj != expected_remote_proj
        ):
            raise ValidationError("远端页面在核对后已变化（含同时间戳改写），原裁决已作废，请重新核对")
        def check_local(conn):
            row = conn.execute(f"SELECT updated_at FROM {et.value} WHERE id=?", (entity_id,)).fetchone()
            if not row or row["updated_at"] != snapshot["local_stamp"]:
                raise ValidationError("本机内容已变化，请重新核对")
        if resolution == "keep_local":
            records = self._load_local_entities(et, latest_backup_ref=self._get_latest_backup_reference())
            item = next((r for r in records if r["entity_id"] == entity_id), None)
            if not item or item.get("blocked_reason") or item["updated_at"] != snapshot["local_stamp"]:
                raise ValidationError("本机记录已经变化或禁止同步")
            result = self._sync_single_entity(
                entity_type=et,
                entity_id=entity_id,
                database_id=mapping.database_id,
                properties=item["properties"],
                local_updated_at=item["updated_at"],
                sensitive_blocked_reason=None,
                full_sync=True,
                force_local_authoritative=True,
                actor=actor,
                expected_remote=snapshot["remote_stamp"],
                expected_remote_projection=expected_remote_proj,
            )
            if result["state"] != "synced":
                raise ValidationError("单条同步未完成")
            return {"resolution": resolution, "report": result}
        if resolution!="accept_remote":
            raise ValidationError("请选择一侧内容")
        def accept(conn):
            check_local(conn)
            report=self.pull_remote_changes(entity_types=(et,),actor=actor,accepted_page=remote)
            if report.pulled_updated!=1:
                raise ValidationError("镜像没有通过导入检查")
            return {"resolution":resolution,"pull_report":report.model_dump()}
        return self._db.atomic(accept)
