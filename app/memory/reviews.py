"""每日总结（Daily Summary）与每周复盘（Weekly Review）生成服务。

基于 SQLite 真实业务增量自动汇总指定周期内的：
- 新录入原始材料、知识沉淀与图谱关系增长
- 个人记忆更新、当前活跃目标与近期关键决策
- 项目状态进展与新增高复用资产
- 未解决的知识冲突、待处理高敏审批与 AI 调用成本统计
结果持久化至 `review_reports` 表，并可同步输出至 Obsidian Vault `06-Experiences/`。
"""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.core.audit import AuditManager
from app.memory.models import ReviewReportRecord
from app.storage.database import DatabaseManager


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ReviewService:
    """每日总结与每周复盘生成器。"""

    def __init__(
        self,
        db: DatabaseManager,
        audit: AuditManager,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._audit = audit
        self._logger = logger or logging.getLogger("pmos.reviews")

    @staticmethod
    def _row_to_report(row: sqlite3.Row) -> ReviewReportRecord:
        return ReviewReportRecord(
            id=row["id"],
            review_type=row["review_type"],
            period_start=row["period_start"],
            period_end=row["period_end"],
            title=row["title"],
            summary_markdown=row["summary_markdown"],
            metrics=json.loads(row["metrics_json"] or "{}"),
            vault_note_path=row["vault_note_path"] or "",
            generated_by=row["generated_by"] or "system",
            created_at=row["created_at"],
        )

    def _collect_period_data(self, start_iso: str, end_iso: str) -> dict[str, Any]:
        with self._db.read_connection() as conn:
            sources = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, source_type, title, status, created_at FROM source_materials WHERE created_at >= ? AND created_at <= ? ORDER BY created_at DESC LIMIT 30",
                    (start_iso, end_iso),
                ).fetchall()
            ]
            knowledge_items = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, title, knowledge_type, validation_status, confidence, updated_at FROM knowledge WHERE updated_at >= ? AND updated_at <= ? ORDER BY updated_at DESC LIMIT 30",
                    (start_iso, end_iso),
                ).fetchall()
            ]
            memories = [
                dict(r)
                for r in conn.execute(
                    "SELECT memory_id, title, category, verification_status, expiration_status, updated_at FROM personal_memories WHERE updated_at >= ? AND updated_at <= ? ORDER BY updated_at DESC LIMIT 30",
                    (start_iso, end_iso),
                ).fetchall()
            ]
            active_goals = [
                dict(r)
                for r in conn.execute(
                    "SELECT memory_id, title, content, confidence FROM personal_memories WHERE category = 'goals' AND expiration_status IN ('active', 'expiring_soon') ORDER BY updated_at DESC LIMIT 15"
                ).fetchall()
            ]
            projects = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, name, status, progress_summary, updated_at FROM projects WHERE updated_at >= ? AND updated_at <= ? ORDER BY updated_at DESC LIMIT 20",
                    (start_iso, end_iso),
                ).fetchall()
            ]
            assets = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, name, asset_type, validation_status, updated_at FROM assets WHERE updated_at >= ? AND updated_at <= ? ORDER BY updated_at DESC LIMIT 20",
                    (start_iso, end_iso),
                ).fetchall()
            ]
            open_conflicts = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, conflict_summary, severity, created_at FROM knowledge_conflicts WHERE status = 'open' ORDER BY created_at DESC LIMIT 15"
                ).fetchall()
            ]
            pending_approvals = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM pending_approvals WHERE status = 'pending'"
                ).fetchone()["c"]
            )
            usage_row = conn.execute(
                """
                SELECT COUNT(*) AS calls,
                       COALESCE(SUM(total_tokens), 0) AS tokens,
                       COALESCE(SUM(COALESCE(actual_cost_usd, estimated_cost_usd)), 0.0) AS cost
                FROM ai_usage_records
                WHERE created_at >= ? AND created_at <= ?
                """,
                (start_iso, end_iso),
            ).fetchone()
            ai_stats = {
                "calls": int(usage_row["calls"]) if usage_row else 0,
                "tokens": int(usage_row["tokens"]) if usage_row else 0,
                "cost_usd": round(float(usage_row["cost"]), 6) if usage_row else 0.0,
            }

        return {
            "sources": sources,
            "knowledge": knowledge_items,
            "memories": memories,
            "active_goals": active_goals,
            "projects": projects,
            "assets": assets,
            "open_conflicts": open_conflicts,
            "pending_approvals": pending_approvals,
            "ai_stats": ai_stats,
        }

    @staticmethod
    def _render_markdown(
        *,
        review_type: str,
        title: str,
        period_start: str,
        period_end: str,
        data: dict[str, Any],
    ) -> str:
        label = "每日总结" if review_type == "daily" else "每周复盘"
        lines: list[str] = [
            f"# {title}",
            "",
            f"- 类型：{label}",
            f"- 统计区间：`{period_start}` 至 `{period_end}`",
            f"- 新增/更新：原始材料 {len(data['sources'])} 条 | 知识笔记 {len(data['knowledge'])} 条 | "
            f"个人记忆 {len(data['memories'])} 条 | 项目动态 {len(data['projects'])} 项 | 资产变更 {len(data['assets'])} 项",
            f"- 系统健康：未决冲突 {len(data['open_conflicts'])} 条 | 待审批高敏操作 {data['pending_approvals']} 项 | "
            f"AI 调用 {data['ai_stats']['calls']} 次（Tokens: {data['ai_stats']['tokens']}, 费用: ${data['ai_stats']['cost_usd']:.4f}）",
            "",
            "## 一、知识与材料沉淀",
        ]
        if data["knowledge"]:
            for k in data["knowledge"]:
                lines.append(
                    f"- **[[{k['title']}]]** (`{k['knowledge_type']}` · `{k['validation_status']}` · 置信度 {float(k['confidence']):.2f})"
                )
        else:
            lines.append("- 本周期暂无新增或更新的知识笔记。")

        if data["sources"]:
            lines.append("")
            lines.append("### 新收录原始材料")
            for s in data["sources"][:10]:
                lines.append(f"- `{s['source_type']}` {s['title']} ({s['status']})")

        lines.extend(["", "## 二、个人记忆进化与活跃目标"])
        if data["memories"]:
            for m in data["memories"]:
                lines.append(
                    f"- [{m['category']}] {m['title']}（可信度：`{m['verification_status']}`，状态：`{m['expiration_status']}`）"
                )
        else:
            lines.append("- 本周期暂无个人记忆变更。")

        if data["active_goals"]:
            lines.append("")
            lines.append("### 当前活跃目标追踪")
            for g in data["active_goals"][:8]:
                lines.append(f"- **{g['title']}**：{g['content'][:120]}")

        lines.extend(["", "## 三、项目与资产进展"])
        if data["projects"]:
            for p in data["projects"]:
                prog = p.get("progress_summary") or "（待补充进展）"
                lines.append(f"- **[[{p['name']}]]** (`{p['status']}`) — {prog[:120]}")
        else:
            lines.append("- 本周期暂无项目状态更新。")

        lines.extend(["", "## 四、待关注冲突与行动建议"])
        if data["open_conflicts"]:
            for c in data["open_conflicts"]:
                lines.append(f"- [冲突/{c['severity']}] {c['conflict_summary']}")
        else:
            lines.append("- 当前无未决知识矛盾，知识网络一致性良好。")
        if data["pending_approvals"] > 0:
            lines.append(f"- 当前有 {data['pending_approvals']} 条高敏操作等待审批，请前往「个人记忆中心」审阅。")

        return "\n".join(lines).strip() + "\n"

    def _save_report(
        self,
        *,
        review_type: str,
        period_start: str,
        period_end: str,
        title: str,
        markdown: str,
        metrics: dict[str, Any],
        actor: str,
    ) -> ReviewReportRecord:
        rid = str(uuid.uuid4())
        now = _utc_iso()

        def _insert(conn: sqlite3.Connection) -> ReviewReportRecord:
            conn.execute(
                """
                INSERT INTO review_reports (
                    id, review_type, period_start, period_end, title,
                    summary_markdown, metrics_json, vault_note_path, generated_by, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, ?)
                """,
                (
                    rid,
                    review_type,
                    period_start,
                    period_end,
                    title,
                    markdown,
                    json.dumps(metrics, ensure_ascii=False),
                    actor,
                    now,
                ),
            )
            self._audit.record_in_tx(
                conn,
                actor=actor,
                action=f"review.generate_{review_type}",
                target_type="review_report",
                target_id=rid,
                details={"period_start": period_start, "period_end": period_end},
            )
            row = conn.execute("SELECT * FROM review_reports WHERE id = ?", (rid,)).fetchone()
            assert row is not None
            return self._row_to_report(row)

        return self._db.write_transaction(_insert)

    def update_vault_path(self, report_id: str, vault_note_path: str) -> None:
        self._db.write_transaction(
            lambda conn: conn.execute(
                "UPDATE review_reports SET vault_note_path = ? WHERE id = ?",
                (vault_note_path, report_id),
            )
        )

    def generate_daily_summary(
        self,
        *,
        target_date: str | None = None,
        actor: str = "system",
    ) -> ReviewReportRecord:
        day = date.fromisoformat(target_date) if target_date else datetime.now(timezone.utc).date()
        start_iso = f"{day.isoformat()}T00:00:00+00:00"
        end_iso = f"{day.isoformat()}T23:59:59.999999+00:00"
        data = self._collect_period_data(start_iso, end_iso)
        title = f"每日总结 {day.isoformat()}"
        md = self._render_markdown(
            review_type="daily",
            title=title,
            period_start=day.isoformat(),
            period_end=day.isoformat(),
            data=data,
        )
        metrics = {
            "source_count": len(data["sources"]),
            "knowledge_count": len(data["knowledge"]),
            "memory_count": len(data["memories"]),
            "project_count": len(data["projects"]),
            "asset_count": len(data["assets"]),
            "open_conflicts": len(data["open_conflicts"]),
            "pending_approvals": data["pending_approvals"],
            "ai_stats": data["ai_stats"],
        }
        return self._save_report(
            review_type="daily",
            period_start=day.isoformat(),
            period_end=day.isoformat(),
            title=title,
            markdown=md,
            metrics=metrics,
            actor=actor,
        )

    def generate_weekly_review(
        self,
        *,
        end_date: str | None = None,
        days: int = 7,
        actor: str = "system",
    ) -> ReviewReportRecord:
        end_day = date.fromisoformat(end_date) if end_date else datetime.now(timezone.utc).date()
        start_day = end_day - timedelta(days=max(1, days) - 1)
        start_iso = f"{start_day.isoformat()}T00:00:00+00:00"
        end_iso = f"{end_day.isoformat()}T23:59:59.999999+00:00"
        data = self._collect_period_data(start_iso, end_iso)
        title = f"每周复盘 {start_day.isoformat()} ~ {end_day.isoformat()}"
        md = self._render_markdown(
            review_type="weekly",
            title=title,
            period_start=start_day.isoformat(),
            period_end=end_day.isoformat(),
            data=data,
        )
        metrics = {
            "source_count": len(data["sources"]),
            "knowledge_count": len(data["knowledge"]),
            "memory_count": len(data["memories"]),
            "project_count": len(data["projects"]),
            "asset_count": len(data["assets"]),
            "open_conflicts": len(data["open_conflicts"]),
            "pending_approvals": data["pending_approvals"],
            "ai_stats": data["ai_stats"],
        }
        return self._save_report(
            review_type="weekly",
            period_start=start_day.isoformat(),
            period_end=end_day.isoformat(),
            title=title,
            markdown=md,
            metrics=metrics,
            actor=actor,
        )

    def list_reports(
        self, *, review_type: str | None = None, limit: int = 50
    ) -> list[ReviewReportRecord]:
        if review_type:
            rows = self._db.query_all(
                "SELECT * FROM review_reports WHERE review_type = ? ORDER BY created_at DESC LIMIT ?",
                (review_type, limit),
            )
        else:
            rows = self._db.query_all(
                "SELECT * FROM review_reports ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
        return [self._row_to_report(r) for r in rows]
