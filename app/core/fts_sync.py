"""SQLite FTS5 索引事务内同步辅助函数。"""

from __future__ import annotations

import json
import sqlite3


def sync_project_fts_in_tx(conn: sqlite3.Connection, project_id: str) -> None:
    """在写事务内刷新 projects_fts，并同步该工程下所有资产的 project_name 索引。"""
    conn.execute("DELETE FROM projects_fts WHERE project_id = ?", (project_id,))
    row = conn.execute(
        """
        SELECT id, name, description, project_type, tech_stack
        FROM projects
        WHERE id = ?
        """,
        (project_id,),
    ).fetchone()
    if row is None:
        return

    try:
        tech_items = json.loads(row["tech_stack"] or "[]")
        tech_text = " ".join(str(item) for item in tech_items) if isinstance(tech_items, list) else str(tech_items)
    except json.JSONDecodeError:
        tech_text = str(row["tech_stack"] or "")

    conn.execute(
        """
        INSERT INTO projects_fts (project_id, name, description, project_type, tech_stack)
        VALUES (?, ?, ?, ?, ?)
        """,
        (row["id"], row["name"], row["description"], row["project_type"], tech_text),
    )

    asset_rows = conn.execute(
        "SELECT id FROM assets WHERE project_id = ?",
        (project_id,),
    ).fetchall()
    for asset_row in asset_rows:
        sync_asset_fts_in_tx(conn, asset_row["id"])


def sync_asset_fts_in_tx(conn: sqlite3.Connection, asset_id: str) -> None:
    """在写事务内刷新单个资产在 assets_fts 中的全文索引文档。"""
    conn.execute("DELETE FROM assets_fts WHERE asset_id = ?", (asset_id,))
    row = conn.execute(
        """
        SELECT
            a.id,
            a.name,
            a.description,
            a.asset_type,
            a.source_location,
            a.usage_instructions,
            COALESCE(a.user_attitude_note, '') AS user_attitude_note,
            COALESCE(p.name, '') AS project_name
        FROM assets a
        LEFT JOIN projects p ON a.project_id = p.id
        WHERE a.id = ?
        """,
        (asset_id,),
    ).fetchone()
    if row is None:
        return

    tag_rows = conn.execute(
        "SELECT tag, category FROM asset_tags WHERE asset_id = ? ORDER BY tag ASC",
        (asset_id,),
    ).fetchall()
    tags_text = " ".join(f"{t['tag']} {t['category']}" for t in tag_rows)

    combined_desc = row["description"] or ""
    attitude_note = (row["user_attitude_note"] or "").strip()
    if attitude_note:
        combined_desc = f"{combined_desc}\n{attitude_note}".strip()

    conn.execute(
        """
        INSERT INTO assets_fts (
            asset_id,
            name,
            description,
            asset_type,
            source_location,
            usage_instructions,
            tags,
            project_name
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            row["id"],
            row["name"],
            combined_desc,
            row["asset_type"],
            row["source_location"],
            row["usage_instructions"],
            tags_text,
            row["project_name"],
        ),
    )
