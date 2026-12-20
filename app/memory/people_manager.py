"""人际关系表（Personal CRM）强类型领域模型与核心服务（PeopleManager）。

基于既有 SQLite `people_entities` 表（迁移 006 预留、迁移 007 扩展）及 `person_interactions` 表，
提供面向个人的遇识人物档案管理：
- 记录基本档案、关系圈子、亲密度（1–5）、初识场景、生日与联系方式备注
- 记录喜好（likes）、雷区/忌讳（dislikes）、性格与个人特点（traits）、工作/协作偏好（work_preferences）、沟通风格
- 支持关联项目与关联个人记忆（用于 Obsidian `04-People/` 双链与 Galaxy View 3D 星图）
- 支持轻量化互动/见面记录时间线（自动更新最近联系日期）
- 支持 FTS5 + 中文子串组合检索（无空格中文词亦可精准召回）
- 严格遵循敏感密钥拦截、审计日志记录与零破坏软归档（archive/restore）
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.audit import AuditManager
from app.core.exceptions import EntityNotFoundError, SecurityPolicyError, ValidationError
from app.security.screening import SensitiveContentScreener
from app.storage.database import DatabaseManager

_FTS_CLEAN_RE = re.compile(r'["\'\(\)\*\:\^\-\+\{\}\[\]~]+')


class RelationshipType(StrEnum):
    CLASSMATE = "classmate"  # 同学 / 室友
    MENTOR = "mentor"        # 老师 / 导师
    FRIEND = "friend"        # 朋友 / 挚友
    FAMILY = "family"        # 家人 / 亲戚
    COLLEAGUE = "colleague"  # 同事 / 合作者
    SENIOR = "senior"        # 学长 / 学姐 / 学弟学妹
    INDUSTRY = "industry"    # 行业前辈 / 同行
    OTHER = "other"          # 其他


RELATIONSHIP_TYPE_LABELS: dict[str, str] = {
    RelationshipType.CLASSMATE.value: "同学",
    RelationshipType.MENTOR.value: "老师 / 导师",
    RelationshipType.FRIEND.value: "朋友",
    RelationshipType.FAMILY.value: "家人",
    RelationshipType.COLLEAGUE.value: "同事 / 合作者",
    RelationshipType.SENIOR.value: "学长学姐 / 校友",
    RelationshipType.INDUSTRY.value: "行业前辈 / 同行",
    RelationshipType.OTHER.value: "其他",
}


class PersonStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class PersonRecord(BaseModel):
    """单个人物档案的完整强类型记录。"""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    nickname: str = ""
    organization: str = ""
    role: str = ""
    relationship: str = ""
    relationship_type: RelationshipType = RelationshipType.OTHER
    closeness: int = Field(default=3, ge=1, le=5)
    status: PersonStatus = PersonStatus.ACTIVE
    how_met: str = ""
    first_met_date: str = ""
    last_contact_date: str = ""
    birthday: str = ""
    contact_info: str = ""
    likes: str = ""
    dislikes: str = ""
    traits: str = ""
    work_preferences: str = ""
    communication_style: str = ""
    notes: str = ""
    tags: list[str] = Field(default_factory=list)
    related_project_ids: list[str] = Field(default_factory=list)
    related_memory_ids: list[str] = Field(default_factory=list)
    vault_note_path: str = ""
    vault_checksum: str = ""
    created_at: str
    updated_at: str

    @property
    def relationship_label(self) -> str:
        return RELATIONSHIP_TYPE_LABELS.get(self.relationship_type.value, "其他")

    @property
    def display_name(self) -> str:
        if self.nickname and self.nickname.strip() and self.nickname.strip() != self.name.strip():
            return f"{self.name}（{self.nickname.strip()}）"
        return self.name


class PersonInteractionRecord(BaseModel):
    """单次互动 / 见面 / 沟通记录。"""

    model_config = ConfigDict(frozen=True)

    id: str
    person_id: str
    interaction_date: str
    channel: str = "线下见面"
    summary: str
    follow_up: str = ""
    mood: str = ""
    created_at: str


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _parse_json_list(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if not raw:
        return []
    try:
        parsed = json.loads(str(raw))
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()]
    except (json.JSONDecodeError, TypeError):
        pass
    return []


def _parse_rel_type(raw: RelationshipType | str | None) -> RelationshipType:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return RelationshipType.OTHER
    if isinstance(raw, RelationshipType):
        return raw
    cleaned = raw.strip().lower()
    # 允许直接传中文圈子名
    reverse_map = {
        "同学": RelationshipType.CLASSMATE,
        "老师": RelationshipType.MENTOR,
        "导师": RelationshipType.MENTOR,
        "老师 / 导师": RelationshipType.MENTOR,
        "朋友": RelationshipType.FRIEND,
        "家人": RelationshipType.FAMILY,
        "同事": RelationshipType.COLLEAGUE,
        "合作者": RelationshipType.COLLEAGUE,
        "同事 / 合作者": RelationshipType.COLLEAGUE,
        "学长": RelationshipType.SENIOR,
        "学姐": RelationshipType.SENIOR,
        "校友": RelationshipType.SENIOR,
        "学长学姐 / 校友": RelationshipType.SENIOR,
        "前辈": RelationshipType.INDUSTRY,
        "同行": RelationshipType.INDUSTRY,
        "行业前辈 / 同行": RelationshipType.INDUSTRY,
        "其他": RelationshipType.OTHER,
    }
    if cleaned in reverse_map:
        return reverse_map[cleaned]
    try:
        return RelationshipType(cleaned)
    except ValueError:
        valid = ", ".join(rt.value for rt in RelationshipType)
        raise ValidationError(f"无效的关系圈子 {raw!r}，允许值: {valid}")


def _row_to_person(row: sqlite3.Row) -> PersonRecord:
    raw_rt = str(row["relationship_type"] or "other")
    try:
        rt = RelationshipType(raw_rt)
    except ValueError:
        rt = RelationshipType.OTHER
    raw_st = str(row["status"] or "active")
    try:
        st = PersonStatus(raw_st)
    except ValueError:
        st = PersonStatus.ACTIVE
    closeness = int(row["closeness"] if row["closeness"] is not None else 3)
    closeness = max(1, min(5, closeness))
    return PersonRecord(
        id=str(row["id"]),
        name=str(row["name"]),
        nickname=str(row["nickname"] or ""),
        organization=str(row["organization"] or ""),
        role=str(row["role"] or ""),
        relationship=str(row["relationship"] or ""),
        relationship_type=rt,
        closeness=closeness,
        status=st,
        how_met=str(row["how_met"] or ""),
        first_met_date=str(row["first_met_date"] or ""),
        last_contact_date=str(row["last_contact_date"] or ""),
        birthday=str(row["birthday"] or ""),
        contact_info=str(row["contact_info"] or ""),
        likes=str(row["likes"] or ""),
        dislikes=str(row["dislikes"] or ""),
        traits=str(row["traits"] or ""),
        work_preferences=str(row["work_preferences"] or ""),
        communication_style=str(row["communication_style"] or ""),
        notes=str(row["notes"] or ""),
        tags=_parse_json_list(row["tags"]),
        related_project_ids=_parse_json_list(row["related_project_ids"]),
        related_memory_ids=_parse_json_list(row["related_memory_ids"]),
        vault_note_path=str(row["vault_note_path"] or ""),
        vault_checksum=str(row["vault_checksum"] or ""),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _row_to_interaction(row: sqlite3.Row) -> PersonInteractionRecord:
    return PersonInteractionRecord(
        id=str(row["id"]),
        person_id=str(row["person_id"]),
        interaction_date=str(row["interaction_date"]),
        channel=str(row["channel"] or "线下见面"),
        summary=str(row["summary"]),
        follow_up=str(row["follow_up"] or ""),
        mood=str(row["mood"] or ""),
        created_at=str(row["created_at"]),
    )


class PeopleManager:
    """个人人际关系表（Personal CRM）核心管理器。"""

    def __init__(
        self,
        db: DatabaseManager,
        audit: AuditManager,
        screener: SensitiveContentScreener,
        *,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._audit = audit
        self._screener = screener
        self._logger = logger or logging.getLogger("pmos.people")

    # ------------------------------------------------------------------
    # 内部校验与 FTS5 索引维护
    # ------------------------------------------------------------------
    def _screen_fields(self, *values: str) -> None:
        combined = "\n".join(v for v in values if v)
        if not combined.strip():
            return
        res = self._screener.screen_text(combined)
        if res.is_blocked:
            raise SecurityPolicyError(
                f"检测到疑似明文密钥或私钥（{', '.join(res.findings)}），禁止写入人际关系表。"
            )

    @staticmethod
    def _refresh_fts_in_tx(conn: sqlite3.Connection, rec: PersonRecord) -> None:
        conn.execute("DELETE FROM people_fts WHERE person_id = ?", (rec.id,))
        conn.execute(
            """
            INSERT INTO people_fts (
                person_id, name, nickname, organization, role, relationship,
                likes, dislikes, traits, work_preferences, communication_style,
                how_met, notes, tags
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rec.id,
                rec.name,
                rec.nickname,
                rec.organization,
                rec.role,
                rec.relationship,
                rec.likes,
                rec.dislikes,
                rec.traits,
                rec.work_preferences,
                rec.communication_style,
                rec.how_met,
                rec.notes,
                " ".join(rec.tags),
            ),
        )

    # ------------------------------------------------------------------
    # 人物 CRUD 与软归档
    # ------------------------------------------------------------------
    def create_person(
        self,
        *,
        name: str,
        nickname: str = "",
        organization: str = "",
        role: str = "",
        relationship: str = "",
        relationship_type: RelationshipType | str = RelationshipType.OTHER,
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
        actor: str = "user",
    ) -> PersonRecord:
        cleaned_name = (name or "").strip()
        if not cleaned_name:
            raise ValidationError("姓名不能为空")
        if not (1 <= int(closeness) <= 5):
            raise ValidationError("亲密度必须在 1 到 5 之间")
        parsed_rt = _parse_rel_type(relationship_type)
        clean_tags = _parse_json_list(tags or [])
        clean_projects = _parse_json_list(related_project_ids or [])
        clean_memories = _parse_json_list(related_memory_ids or [])

        self._screen_fields(
            cleaned_name, nickname, organization, role, relationship, how_met,
            contact_info, likes, dislikes, traits, work_preferences,
            communication_style, notes,
        )

        now = _utc_iso()
        pid = str(uuid.uuid4())
        rec = PersonRecord(
            id=pid,
            name=cleaned_name,
            nickname=nickname.strip(),
            organization=organization.strip(),
            role=role.strip(),
            relationship=relationship.strip(),
            relationship_type=parsed_rt,
            closeness=int(closeness),
            status=PersonStatus.ACTIVE,
            how_met=how_met.strip(),
            first_met_date=first_met_date.strip(),
            last_contact_date=last_contact_date.strip(),
            birthday=birthday.strip(),
            contact_info=contact_info.strip(),
            likes=likes.strip(),
            dislikes=dislikes.strip(),
            traits=traits.strip(),
            work_preferences=work_preferences.strip(),
            communication_style=communication_style.strip(),
            notes=notes.strip(),
            tags=clean_tags,
            related_project_ids=clean_projects,
            related_memory_ids=clean_memories,
            created_at=now,
            updated_at=now,
        )

        def _tx(conn: sqlite3.Connection) -> PersonRecord:
            conn.execute(
                """
                INSERT INTO people_entities (
                    id, name, nickname, organization, role, relationship,
                    relationship_type, closeness, status,
                    how_met, first_met_date, last_contact_date, birthday, contact_info,
                    likes, dislikes, traits, work_preferences, communication_style,
                    notes, tags, related_project_ids, related_memory_ids,
                    vault_note_path, vault_checksum, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', ?, ?)
                """,
                (
                    rec.id, rec.name, rec.nickname, rec.organization, rec.role, rec.relationship,
                    rec.relationship_type.value, rec.closeness, rec.status.value,
                    rec.how_met, rec.first_met_date, rec.last_contact_date, rec.birthday, rec.contact_info,
                    rec.likes, rec.dislikes, rec.traits, rec.work_preferences, rec.communication_style,
                    rec.notes,
                    json.dumps(rec.tags, ensure_ascii=False),
                    json.dumps(rec.related_project_ids, ensure_ascii=False),
                    json.dumps(rec.related_memory_ids, ensure_ascii=False),
                    rec.created_at, rec.updated_at,
                ),
            )
            self._refresh_fts_in_tx(conn, rec)
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="person_create",
                target_type="person",
                target_id=rec.id,
                details={"name": rec.name, "relationship_type": rec.relationship_type.value},
            )
            return rec

        return self._db.write_transaction(_tx)

    def get_person(self, person_id: str) -> PersonRecord | None:
        row = self._db.query_one("SELECT * FROM people_entities WHERE id = ?", (person_id,))
        return _row_to_person(row) if row is not None else None

    def update_person(
        self,
        person_id: str,
        *,
        name: str | None = None,
        nickname: str | None = None,
        organization: str | None = None,
        role: str | None = None,
        relationship: str | None = None,
        relationship_type: RelationshipType | str | None = None,
        closeness: int | None = None,
        status: PersonStatus | str | None = None,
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
        actor: str = "user",
    ) -> PersonRecord:
        existing = self.get_person(person_id)
        if existing is None:
            raise EntityNotFoundError(f"未找到人物记录: {person_id}")

        new_name = existing.name if name is None else name.strip()
        if not new_name:
            raise ValidationError("姓名不能为空")
        new_closeness = existing.closeness if closeness is None else int(closeness)
        if not (1 <= new_closeness <= 5):
            raise ValidationError("亲密度必须在 1 到 5 之间")
        new_rt = existing.relationship_type if relationship_type is None else _parse_rel_type(relationship_type)
        if status is None:
            new_status = existing.status
        elif isinstance(status, PersonStatus):
            new_status = status
        else:
            try:
                new_status = PersonStatus(status.strip().lower())
            except ValueError as exc:
                raise ValidationError(f"无效的人物状态 {status!r}，允许值: active, archived") from exc

        updated = existing.model_copy(
            update={
                "name": new_name,
                "nickname": existing.nickname if nickname is None else nickname.strip(),
                "organization": existing.organization if organization is None else organization.strip(),
                "role": existing.role if role is None else role.strip(),
                "relationship": existing.relationship if relationship is None else relationship.strip(),
                "relationship_type": new_rt,
                "closeness": new_closeness,
                "status": new_status,
                "how_met": existing.how_met if how_met is None else how_met.strip(),
                "first_met_date": existing.first_met_date if first_met_date is None else first_met_date.strip(),
                "last_contact_date": existing.last_contact_date if last_contact_date is None else last_contact_date.strip(),
                "birthday": existing.birthday if birthday is None else birthday.strip(),
                "contact_info": existing.contact_info if contact_info is None else contact_info.strip(),
                "likes": existing.likes if likes is None else likes.strip(),
                "dislikes": existing.dislikes if dislikes is None else dislikes.strip(),
                "traits": existing.traits if traits is None else traits.strip(),
                "work_preferences": existing.work_preferences if work_preferences is None else work_preferences.strip(),
                "communication_style": existing.communication_style if communication_style is None else communication_style.strip(),
                "notes": existing.notes if notes is None else notes.strip(),
                "tags": existing.tags if tags is None else _parse_json_list(tags),
                "related_project_ids": (
                    existing.related_project_ids
                    if related_project_ids is None
                    else _parse_json_list(related_project_ids)
                ),
                "related_memory_ids": (
                    existing.related_memory_ids
                    if related_memory_ids is None
                    else _parse_json_list(related_memory_ids)
                ),
                "updated_at": _utc_iso(),
            }
        )

        self._screen_fields(
            updated.name, updated.nickname, updated.organization, updated.role,
            updated.relationship, updated.how_met, updated.contact_info,
            updated.likes, updated.dislikes, updated.traits,
            updated.work_preferences, updated.communication_style, updated.notes,
        )

        def _tx(conn: sqlite3.Connection) -> PersonRecord:
            conn.execute(
                """
                UPDATE people_entities SET
                    name = ?, nickname = ?, organization = ?, role = ?, relationship = ?,
                    relationship_type = ?, closeness = ?, status = ?,
                    how_met = ?, first_met_date = ?, last_contact_date = ?, birthday = ?, contact_info = ?,
                    likes = ?, dislikes = ?, traits = ?, work_preferences = ?, communication_style = ?,
                    notes = ?, tags = ?, related_project_ids = ?, related_memory_ids = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    updated.name, updated.nickname, updated.organization, updated.role, updated.relationship,
                    updated.relationship_type.value, updated.closeness, updated.status.value,
                    updated.how_met, updated.first_met_date, updated.last_contact_date, updated.birthday, updated.contact_info,
                    updated.likes, updated.dislikes, updated.traits, updated.work_preferences, updated.communication_style,
                    updated.notes,
                    json.dumps(updated.tags, ensure_ascii=False),
                    json.dumps(updated.related_project_ids, ensure_ascii=False),
                    json.dumps(updated.related_memory_ids, ensure_ascii=False),
                    updated.updated_at,
                    updated.id,
                ),
            )
            self._refresh_fts_in_tx(conn, updated)
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="person_update",
                target_type="person",
                target_id=updated.id,
                details={"name": updated.name, "status": updated.status.value},
            )
            return updated

        return self._db.write_transaction(_tx)

    def archive_person(self, person_id: str, *, archived: bool = True, actor: str = "user") -> PersonRecord:
        target_status = PersonStatus.ARCHIVED if archived else PersonStatus.ACTIVE
        return self.update_person(person_id, status=target_status, actor=actor)

    def list_people(
        self,
        *,
        relationship_type: RelationshipType | str | None = None,
        min_closeness: int | None = None,
        include_archived: bool = False,
        limit: int = 300,
    ) -> list[PersonRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_archived:
            clauses.append("status = 'active'")
        if relationship_type is not None and str(relationship_type).strip():
            clauses.append("relationship_type = ?")
            params.append(_parse_rel_type(relationship_type).value)
        if min_closeness is not None and int(min_closeness) > 0:
            clauses.append("closeness >= ?")
            params.append(int(min_closeness))

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(int(limit), 1000)))
        rows = self._db.query_all(
            f"""
            SELECT * FROM people_entities
            {where_sql}
            ORDER BY closeness DESC, last_contact_date DESC, updated_at DESC
            LIMIT ?
            """,
            tuple(params),
        )
        return [_row_to_person(r) for r in rows]

    def search_people(
        self,
        query: str,
        *,
        relationship_type: RelationshipType | str | None = None,
        min_closeness: int | None = None,
        include_archived: bool = False,
        limit: int = 100,
    ) -> list[PersonRecord]:
        q = (query or "").strip()
        if not q:
            return self.list_people(
                relationship_type=relationship_type,
                min_closeness=min_closeness,
                include_archived=include_archived,
                limit=limit,
            )

        candidates = self.list_people(
            relationship_type=relationship_type,
            min_closeness=min_closeness,
            include_archived=include_archived,
            limit=1000,
        )
        if not candidates:
            return []

        # 1. FTS5 召回（用于词元级匹配）
        fts_hits: set[str] = set()
        cleaned = _FTS_CLEAN_RE.sub(" ", q).strip()
        if cleaned:
            fts_expr = " OR ".join(f'"{tok}"' for tok in cleaned.split() if tok)
            if fts_expr:
                try:
                    rows = self._db.query_all(
                        "SELECT person_id FROM people_fts WHERE people_fts MATCH ? LIMIT 200",
                        (fts_expr,),
                    )
                    fts_hits = {str(r["person_id"]) for r in rows}
                except sqlite3.OperationalError:
                    fts_hits = set()

        # 2. 中文子串 & 多词评分兜底（确保“拿铁”“先说结论”等无空格中文子串必中）
        terms = [t.lower() for t in q.split() if t.strip()]
        scored: list[tuple[int, PersonRecord]] = []
        for rec in candidates:
            name_hay = f"{rec.name} {rec.nickname}".lower()
            full_hay = " ".join(
                [
                    rec.name, rec.nickname, rec.organization, rec.role, rec.relationship,
                    rec.relationship_label, rec.how_met, rec.likes, rec.dislikes,
                    rec.traits, rec.work_preferences, rec.communication_style,
                    rec.notes, " ".join(rec.tags),
                ]
            ).lower()
            score = 0
            if rec.id in fts_hits:
                score += 5
            if all(t in full_hay for t in terms):
                score += 10
            if any(t in name_hay for t in terms):
                score += 20
            if score > 0:
                scored.append((score, rec))

        scored.sort(
            key=lambda item: (item[0], item[1].closeness, item[1].last_contact_date, item[1].updated_at),
            reverse=True,
        )
        return [rec for _score, rec in scored[: max(1, min(int(limit), 500))]]

    # ------------------------------------------------------------------
    # 互动 / 见面记录时间线
    # ------------------------------------------------------------------
    def add_interaction(
        self,
        *,
        person_id: str,
        summary: str,
        interaction_date: str | None = None,
        channel: str = "线下见面",
        follow_up: str = "",
        mood: str = "",
        actor: str = "user",
    ) -> PersonInteractionRecord:
        person = self.get_person(person_id)
        if person is None:
            raise EntityNotFoundError(f"未找到人物记录: {person_id}")
        clean_summary = (summary or "").strip()
        if not clean_summary:
            raise ValidationError("互动记录内容不能为空")
        self._screen_fields(clean_summary, follow_up, channel, mood)

        idate = (interaction_date or "").strip() or _today_str()
        now = _utc_iso()
        iid = str(uuid.uuid4())
        rec = PersonInteractionRecord(
            id=iid,
            person_id=person_id,
            interaction_date=idate,
            channel=(channel or "线下见面").strip() or "线下见面",
            summary=clean_summary,
            follow_up=(follow_up or "").strip(),
            mood=(mood or "").strip(),
            created_at=now,
        )

        def _tx(conn: sqlite3.Connection) -> PersonInteractionRecord:
            conn.execute(
                """
                INSERT INTO person_interactions (
                    id, person_id, interaction_date, channel, summary, follow_up, mood, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.id, rec.person_id, rec.interaction_date, rec.channel,
                    rec.summary, rec.follow_up, rec.mood, rec.created_at,
                ),
            )
            # 若本次互动日期不早于当前最近联系日期，则自动更新 last_contact_date
            if not person.last_contact_date or rec.interaction_date >= person.last_contact_date:
                conn.execute(
                    "UPDATE people_entities SET last_contact_date = ?, updated_at = ? WHERE id = ?",
                    (rec.interaction_date, now, person_id),
                )
            else:
                conn.execute(
                    "UPDATE people_entities SET updated_at = ? WHERE id = ?",
                    (now, person_id),
                )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="person_interaction_add",
                target_type="person",
                target_id=person_id,
                details={"interaction_id": rec.id, "interaction_date": rec.interaction_date, "channel": rec.channel},
            )
            return rec

        return self._db.write_transaction(_tx)

    def list_interactions(self, person_id: str, *, limit: int = 100) -> list[PersonInteractionRecord]:
        rows = self._db.query_all(
            """
            SELECT * FROM person_interactions
                WHERE person_id = ? AND archived_at IS NULL
            ORDER BY interaction_date DESC, created_at DESC
            LIMIT ?
            """,
            (person_id, max(1, min(int(limit), 500))),
        )
        return [_row_to_interaction(r) for r in rows]

    def delete_interaction(self, interaction_id: str, *, actor: str = "user") -> bool:
        row = self._db.query_one("SELECT * FROM person_interactions WHERE id = ?", (interaction_id,))
        if row is None:
            return False
        pid = str(row["person_id"])

        def _tx(conn: sqlite3.Connection) -> bool:
            conn.execute("UPDATE person_interactions SET archived_at=? WHERE id = ?", (_utc_iso(), interaction_id))
            conn.execute("""UPDATE people_entities SET last_contact_date=max(manual_last_contact_date,
                coalesce((SELECT max(interaction_date) FROM person_interactions
                WHERE person_id=? AND archived_at IS NULL),'')),updated_at=? WHERE id=?""",(pid,_utc_iso(),pid))
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="person_interaction_delete",
                target_type="person",
                target_id=pid,
                details={"interaction_id": interaction_id},
            )
            return True

        return self._db.write_transaction(_tx)

    def get_stats(self) -> dict[str, int]:
        active_row = self._db.query_one(
            "SELECT COUNT(*) AS cnt FROM people_entities WHERE status = 'active'"
        )
        archived_row = self._db.query_one(
            "SELECT COUNT(*) AS cnt FROM people_entities WHERE status = 'archived'"
        )
        core_row = self._db.query_one(
            "SELECT COUNT(*) AS cnt FROM people_entities WHERE status = 'active' AND closeness >= 4"
        )
        contacted_row = self._db.query_one(
            "SELECT COUNT(*) AS cnt FROM people_entities WHERE status = 'active' AND last_contact_date != ''"
        )
        inter_row = self._db.query_one("SELECT COUNT(*) AS cnt FROM person_interactions WHERE archived_at IS NULL")
        return {
            "total_active": int(active_row["cnt"]) if active_row else 0,
            "total_archived": int(archived_row["cnt"]) if archived_row else 0,
            "core_circle": int(core_row["cnt"]) if core_row else 0,
            "with_contact_date": int(contacted_row["cnt"]) if contacted_row else 0,
            "total_interactions": int(inter_row["cnt"]) if inter_row else 0,
        }
