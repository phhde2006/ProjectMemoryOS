"""项目管理服务（Project Manager）。"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from app.core.audit import AuditManager
from app.core.exceptions import EntityNotFoundError, ValidationError
from app.core.fts_sync import sync_project_fts_in_tx
from app.core.models import Project, ProjectOrigin, ProjectStatus
from app.storage.database import DatabaseManager

_TOKEN_RE = re.compile(r"[A-Za-z0-9_\u4e00-\u9fff]+")


class ProjectManager:
    """负责项目的创建、查询、更新与全文搜索。"""

    def __init__(
        self,
        db: DatabaseManager,
        audit: AuditManager,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._audit = audit
        self._logger = logger or logging.getLogger("pmos.projects")

    @staticmethod
    def _row_to_project(row: sqlite3.Row) -> Project:
        tech_stack = json.loads(row["tech_stack"] or "[]")
        keys = set(row.keys())
        return Project(
            id=row["id"],
            name=row["name"],
            description=row["description"],
            project_type=row["project_type"],
            tech_stack=tech_stack if isinstance(tech_stack, list) else [],
            status=ProjectStatus(row["status"]),
            origin=ProjectOrigin(row["origin"]),
            goals=row["goals"] if "goals" in keys else "",
            plan_summary=row["plan_summary"] if "plan_summary" in keys else "",
            progress_summary=row["progress_summary"] if "progress_summary" in keys else "",
            technical_notes=row["technical_notes"] if "technical_notes" in keys else "",
            retrospective=row["retrospective"] if "retrospective" in keys else "",
            vault_note_path=row["vault_note_path"] if "vault_note_path" in keys else "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def create_project(
        self,
        *,
        name: str,
        description: str = "",
        project_type: str = "general",
        tech_stack: list[str] | None = None,
        status: ProjectStatus = ProjectStatus.ACTIVE,
        origin: ProjectOrigin = ProjectOrigin.LOCAL,
        actor: str = "system",
    ) -> Project:
        cleaned_name = name.strip()
        if not cleaned_name:
            raise ValidationError("项目名称不能为空")

        normalized_stack = [item.strip() for item in (tech_stack or []) if item and item.strip()]
        project_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()

        def _insert(conn: sqlite3.Connection) -> Project:
            conn.execute(
                """
                INSERT INTO projects (
                    id, name, description, project_type, tech_stack,
                    status, origin, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    cleaned_name,
                    description.strip(),
                    project_type.strip() or "general",
                    json.dumps(normalized_stack, ensure_ascii=False),
                    status.value,
                    origin.value,
                    now,
                    now,
                ),
            )
            sync_project_fts_in_tx(conn, project_id)
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="project.create",
                target_type="project",
                target_id=project_id,
                details={
                    "name": cleaned_name,
                    "project_type": project_type,
                    "origin": origin.value,
                },
            )
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            assert row is not None
            return self._row_to_project(row)

        project = self._db.write_transaction(_insert)
        self._logger.info("已创建项目", extra={"project_id": project.id, "project_name": project.name})
        return project

    def get_project(self, project_id: str) -> Project | None:
        row = self._db.query_one("SELECT * FROM projects WHERE id = ?", (project_id,))
        return self._row_to_project(row) if row is not None else None

    def get_project_by_name(self, name: str) -> Project | None:
        row = self._db.query_one(
            "SELECT * FROM projects WHERE LOWER(name) = LOWER(?) ORDER BY created_at DESC LIMIT 1",
            (name.strip(),),
        )
        return self._row_to_project(row) if row is not None else None

    def list_projects(
        self,
        *,
        status: ProjectStatus | None = None,
        project_type: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Project]:
        conditions: list[str] = []
        params: list[Any] = []
        if status is not None:
            conditions.append("status = ?")
            params.append(status.value)
        if project_type is not None:
            conditions.append("project_type = ?")
            params.append(project_type)

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params.extend([limit, offset])
        rows = self._db.query_all(
            f"""
            SELECT * FROM projects
            {where_clause}
            ORDER BY updated_at DESC, created_at DESC
            LIMIT ? OFFSET ?
            """,
            tuple(params),
        )
        return [self._row_to_project(row) for row in rows]

    def update_project(
        self,
        project_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        project_type: str | None = None,
        tech_stack: list[str] | None = None,
        status: ProjectStatus | None = None,
        origin: ProjectOrigin | None = None,
        goals: str | None = None,
        plan_summary: str | None = None,
        progress_summary: str | None = None,
        technical_notes: str | None = None,
        retrospective: str | None = None,
        vault_note_path: str | None = None,
        actor: str = "system",
    ) -> Project:
        now = datetime.now(timezone.utc).isoformat()

        def _update(conn: sqlite3.Connection) -> Project:
            existing = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            if existing is None:
                raise EntityNotFoundError(f"项目不存在: {project_id}")

            keys = set(existing.keys())
            new_name = existing["name"] if name is None else name.strip()
            if not new_name:
                raise ValidationError("项目名称不能为空")

            new_desc = existing["description"] if description is None else description.strip()
            new_type = existing["project_type"] if project_type is None else (project_type.strip() or "general")
            new_stack = (
                existing["tech_stack"]
                if tech_stack is None
                else json.dumps(
                    [item.strip() for item in tech_stack if item and item.strip()],
                    ensure_ascii=False,
                )
            )
            new_status = existing["status"] if status is None else status.value
            new_origin = existing["origin"] if origin is None else origin.value

            if "goals" in keys:
                new_goals = existing["goals"] if goals is None else goals.strip()
                new_plan = existing["plan_summary"] if plan_summary is None else plan_summary.strip()
                new_progress = existing["progress_summary"] if progress_summary is None else progress_summary.strip()
                new_tech = existing["technical_notes"] if technical_notes is None else technical_notes.strip()
                new_retro = existing["retrospective"] if retrospective is None else retrospective.strip()
                new_vpath = existing["vault_note_path"] if vault_note_path is None else vault_note_path.strip()
                conn.execute(
                    """
                    UPDATE projects
                    SET name = ?, description = ?, project_type = ?, tech_stack = ?,
                        status = ?, origin = ?, goals = ?, plan_summary = ?,
                        progress_summary = ?, technical_notes = ?, retrospective = ?,
                        vault_note_path = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        new_name,
                        new_desc,
                        new_type,
                        new_stack,
                        new_status,
                        new_origin,
                        new_goals,
                        new_plan,
                        new_progress,
                        new_tech,
                        new_retro,
                        new_vpath,
                        now,
                        project_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE projects
                    SET name = ?, description = ?, project_type = ?, tech_stack = ?,
                        status = ?, origin = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_name, new_desc, new_type, new_stack, new_status, new_origin, now, project_id),
                )
            sync_project_fts_in_tx(conn, project_id)
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action="project.update",
                target_type="project",
                target_id=project_id,
                details={
                    "name": new_name, "status": new_status,
                    # 记录实际变更的字段名，审计日志不收录私人正文。
                    "changed_fields": [
                        field for field, value in (
                            ("progress_summary", progress_summary), ("plan_summary", plan_summary)
                        )
                        if field in keys and value is not None and value.strip() != existing[field]
                    ],
                },
            )
            updated = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            assert updated is not None
            return self._row_to_project(updated)

        return self._db.write_transaction(_update)

    def search_projects(self, query: str, limit: int = 50) -> list[Project]:
        cleaned = query.strip()
        if not cleaned:
            return self.list_projects(limit=limit)

        tokens = _TOKEN_RE.findall(cleaned)
        matched_ids: list[str] = []

        if tokens:
            fts_expr = " OR ".join(f'"{tok}"*' for tok in tokens[:12])
            fts_rows = self._db.query_all(
                """
                SELECT project_id
                FROM projects_fts
                WHERE projects_fts MATCH ?
                ORDER BY bm25(projects_fts) ASC
                LIMIT ?
                """,
                (fts_expr, limit),
            )
            matched_ids.extend(row["project_id"] for row in fts_rows)

        like_pattern = f"%{cleaned}%"
        like_rows = self._db.query_all(
            """
            SELECT id FROM projects
            WHERE name LIKE ? OR description LIKE ? OR project_type LIKE ? OR tech_stack LIKE ?
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (like_pattern, like_pattern, like_pattern, like_pattern, limit),
        )
        for row in like_rows:
            if row["id"] not in matched_ids:
                matched_ids.append(row["id"])

        if not matched_ids:
            return []

        placeholders = ",".join("?" for _ in matched_ids[:limit])
        rows = self._db.query_all(
            f"SELECT * FROM projects WHERE id IN ({placeholders})",
            tuple(matched_ids[:limit]),
        )
        by_id = {row["id"]: self._row_to_project(row) for row in rows}
        return [by_id[pid] for pid in matched_ids[:limit] if pid in by_id]
