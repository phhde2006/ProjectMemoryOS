"""Phase 1 检索引擎（Search & Retrieval Engine）。

支持规范第 10 节定义的全部 Phase 1 检索能力：
- 精确匹配（Asset ID / SHA-256 / 精确名称）
- 文件名与源路径匹配
- 项目维度检索
- 标签维度检索
- SQLite FTS5 全文检索（含自然语言安全分词与中文子串回退）
- 基于资产关联关系的检索

每条检索结果均返回完整 10 项规范化结构字段，并为 Phase 2 向量混合检索预留清晰扩展点。
"""

from __future__ import annotations

import logging
import re
import sqlite3
from pathlib import Path
from typing import Any

from app.core.models import (
    AssetType,
    ProjectStatus,
    ProjectSummary,
    RelatedAssetInfo,
    RelationType,
    ReusabilityInfo,
    SearchQuery,
    SearchResponse,
    SearchResultItem,
    ValidationStatus,
    VersionSummary,
)
from app.storage.database import DatabaseManager

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

_EN_STOPWORDS = frozenset(
    {
        "i",
        "a",
        "an",
        "the",
        "and",
        "or",
        "to",
        "of",
        "in",
        "on",
        "for",
        "with",
        "by",
        "at",
        "from",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "can",
        "could",
        "should",
        "would",
        "my",
        "me",
        "we",
        "our",
        "you",
        "your",
        "this",
        "that",
        "these",
        "those",
        "it",
        "its",
        "find",
        "search",
        "show",
        "get",
        "previously",
        "built",
        "most",
        "very",
        "some",
        "any",
        "all",
        "use",
        "reuse",
        "reusable",
        "need",
        "want",
    }
)


def _reusability_tier(score: float) -> str:
    if score >= 80.0:
        return "high"
    if score >= 50.0:
        return "medium"
    if score > 0.0:
        return "low"
    return "unscored"


def _extract_query_terms(text: str) -> tuple[list[str], list[str]]:
    """提取用于 FTS5 的安全词元列表与用于子串回退的原始关键词列表。"""
    raw_tokens = _TOKEN_RE.findall(text)
    fts_terms: list[str] = []
    like_terms: list[str] = []
    seen_fts: set[str] = set()
    seen_like: set[str] = set()

    meaningful_tokens = [
        tok for tok in raw_tokens if tok.lower() not in _EN_STOPWORDS and len(tok) >= 2
    ]
    if not meaningful_tokens:
        meaningful_tokens = [tok for tok in raw_tokens if tok]

    for tok in meaningful_tokens[:16]:
        lower = tok.lower()
        if lower not in seen_fts:
            seen_fts.add(lower)
            fts_terms.append(lower)
        # 轻量英语词形归一：scripts -> script, rendering -> render，提升自然语言召回率
        if tok.isascii() and tok.isalpha() and len(lower) >= 5:
            stem: str | None = None
            if lower.endswith("ies") and len(lower) >= 6:
                stem = lower[:-3] + "y"
            elif lower.endswith("ing") and len(lower) >= 6:
                stem = lower[:-3]
            elif lower.endswith("ed") and len(lower) >= 5:
                stem = lower[:-2]
            elif lower.endswith("s") and not lower.endswith("ss"):
                stem = lower[:-1]
            if stem and len(stem) >= 3 and stem not in seen_fts:
                seen_fts.add(stem)
                fts_terms.append(stem)

        if _CJK_RE.search(tok) or len(lower) >= 3:
            if lower not in seen_like:
                seen_like.add(lower)
                like_terms.append(tok)

    return fts_terms, like_terms


class SearchEngine:
    """Phase 1 结构化多维与 FTS5 全文检索引擎。"""

    def __init__(
        self,
        db: DatabaseManager,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._logger = logger or logging.getLogger("pmos.retrieval")

    def search(self, query: SearchQuery) -> SearchResponse:
        """按组合条件执行检索并返回规范化结构结果。"""
        with self._db.read_connection() as conn:
            candidate_scores: dict[str, float] = {}
            match_reasons: dict[str, list[str]] = {}
            restricted_id_sets: list[set[str]] = []

            def _add_reason(aid: str, reason: str, boost: float) -> None:
                candidate_scores[aid] = candidate_scores.get(aid, 0.0) + boost
                reasons = match_reasons.setdefault(aid, [])
                if reason not in reasons:
                    reasons.append(reason)

            # 1. 精确 ID 匹配
            if query.exact_id:
                row = conn.execute(
                    "SELECT id FROM assets WHERE id = ?", (query.exact_id.strip(),)
                ).fetchone()
                matched = {row["id"]} if row is not None else set()
                restricted_id_sets.append(matched)
                for aid in matched:
                    _add_reason(aid, "exact_id", 100.0)

            # 2. 精确 SHA-256 哈希匹配
            if query.content_hash:
                target_hash = query.content_hash.strip().lower()
                rows = conn.execute(
                    """
                    SELECT DISTINCT id FROM (
                        SELECT id FROM assets WHERE LOWER(content_hash) = ?
                        UNION
                        SELECT asset_id AS id FROM asset_versions WHERE LOWER(content_hash) = ?
                    )
                    """,
                    (target_hash, target_hash),
                ).fetchall()
                matched = {row["id"] for row in rows}
                restricted_id_sets.append(matched)
                for aid in matched:
                    _add_reason(aid, "content_hash", 95.0)

            # 3. 精确名称匹配
            if query.exact_name:
                rows = conn.execute(
                    "SELECT id FROM assets WHERE LOWER(name) = LOWER(?)",
                    (query.exact_name.strip(),),
                ).fetchall()
                matched = {row["id"] for row in rows}
                restricted_id_sets.append(matched)
                for aid in matched:
                    _add_reason(aid, "exact_name", 90.0)

            # 4. 文件名与源路径检索
            if query.filename:
                pattern = f"%{query.filename.strip()}%"
                rows = conn.execute(
                    """
                    SELECT id FROM assets
                    WHERE LOWER(name) LIKE LOWER(?) OR LOWER(source_location) LIKE LOWER(?)
                    """,
                    (pattern, pattern),
                ).fetchall()
                matched = {row["id"] for row in rows}
                restricted_id_sets.append(matched)
                for aid in matched:
                    _add_reason(aid, "filename", 60.0)

            # 5. 项目维度检索
            if query.project_id:
                rows = conn.execute(
                    "SELECT id FROM assets WHERE project_id = ?",
                    (query.project_id.strip(),),
                ).fetchall()
                matched = {row["id"] for row in rows}
                restricted_id_sets.append(matched)
                for aid in matched:
                    _add_reason(aid, "project_id", 40.0)

            if query.project_name:
                pattern = f"%{query.project_name.strip()}%"
                rows = conn.execute(
                    """
                    SELECT a.id
                    FROM assets a
                    JOIN projects p ON a.project_id = p.id
                    WHERE LOWER(p.name) LIKE LOWER(?)
                    """,
                    (pattern,),
                ).fetchall()
                matched = {row["id"] for row in rows}
                restricted_id_sets.append(matched)
                for aid in matched:
                    _add_reason(aid, "project_name", 45.0)

            # 6. 标签维度检索
            normalized_tags = [t.strip().lower() for t in query.tags if t and t.strip()]
            if normalized_tags:
                placeholders = ",".join("?" for _ in normalized_tags)
                if query.match_all_tags:
                    rows = conn.execute(
                        f"""
                        SELECT asset_id
                        FROM asset_tags
                        WHERE LOWER(tag) IN ({placeholders})
                        GROUP BY asset_id
                        HAVING COUNT(DISTINCT LOWER(tag)) = ?
                        """,
                        (*normalized_tags, len(set(normalized_tags))),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        f"""
                        SELECT DISTINCT asset_id
                        FROM asset_tags
                        WHERE LOWER(tag) IN ({placeholders})
                        """,
                        tuple(normalized_tags),
                    ).fetchall()
                matched = {row["asset_id"] for row in rows}
                restricted_id_sets.append(matched)
                for aid in matched:
                    _add_reason(aid, "tags", 50.0)

            # 7. 资产关联关系检索
            if query.related_to_asset_id:
                rel_id = query.related_to_asset_id.strip()
                rows = conn.execute(
                    """
                    SELECT target_asset_id AS related_id FROM asset_relations WHERE source_asset_id = ?
                    UNION
                    SELECT source_asset_id AS related_id FROM asset_relations WHERE target_asset_id = ?
                    """,
                    (rel_id, rel_id),
                ).fetchall()
                matched = {row["related_id"] for row in rows}
                restricted_id_sets.append(matched)
                for aid in matched:
                    _add_reason(aid, "relationship", 55.0)

            # 8. 结构化属性过滤（类型、验证状态、最低可复用评分）
            if (
                query.asset_type is not None
                or query.validation_status is not None
                or query.min_reusability_score is not None
            ):
                clauses: list[str] = []
                params: list[Any] = []
                if query.asset_type is not None:
                    clauses.append("asset_type = ?")
                    params.append(query.asset_type.value)
                if query.validation_status is not None:
                    clauses.append("validation_status = ?")
                    params.append(query.validation_status.value)
                if query.min_reusability_score is not None:
                    clauses.append("reusability_score >= ?")
                    params.append(float(query.min_reusability_score))
                rows = conn.execute(
                    f"SELECT id FROM assets WHERE {' AND '.join(clauses)}",
                    tuple(params),
                ).fetchall()
                matched = {row["id"] for row in rows}
                restricted_id_sets.append(matched)
                for aid in matched:
                    _add_reason(aid, "attribute_filter", 15.0)

            # 9. SQLite FTS5 全文检索 + 中文/子串安全回退
            if query.text and query.text.strip():
                text_matched = self._run_full_text_search(
                    conn,
                    query.text.strip(),
                    _add_reason,
                )
                restricted_id_sets.append(text_matched)

            # 合并约束集合
            if restricted_id_sets:
                final_ids = set.intersection(*restricted_id_sets)
            else:
                rows = conn.execute("SELECT id FROM assets").fetchall()
                final_ids = {row["id"] for row in rows}

            if not final_ids:
                return SearchResponse(total_count=0, items=[], query=query)

            items = self._hydrate_results(conn, final_ids, candidate_scores, match_reasons)
            items.sort(
                key=lambda item: (
                    item.rank_score,
                    1 if item.validation_status == ValidationStatus.VERIFIED else 0,
                    item.reusability_info.score,
                    item.version.created_at,
                ),
                reverse=True,
            )

            total_count = len(items)
            paged_items = items[query.offset : query.offset + query.limit]
            return SearchResponse(total_count=total_count, items=paged_items, query=query)

    def _run_full_text_search(
        self,
        conn: sqlite3.Connection,
        raw_text: str,
        add_reason: Any,
    ) -> set[str]:
        matched_ids: set[str] = set()
        fts_terms, like_terms = _extract_query_terms(raw_text)

        if fts_terms:
            fts_expr = " OR ".join(f'"{term}"*' for term in fts_terms)
            try:
                rows = conn.execute(
                    """
                    SELECT asset_id, bm25(assets_fts) AS bm25_score
                    FROM assets_fts
                    WHERE assets_fts MATCH ?
                    ORDER BY bm25_score ASC
                    """,
                    (fts_expr,),
                ).fetchall()
                for row in rows:
                    aid = row["asset_id"]
                    matched_ids.add(aid)
                    # SQLite bm25 值越小相关性越高（通常为负数）
                    relevance_boost = max(1.0, 40.0 - float(row["bm25_score"]) * 5.0)
                    add_reason(aid, "fts5", relevance_boost)
            except sqlite3.OperationalError as exc:
                self._logger.warning("FTS5 查询回退至子串匹配", extra={"error": str(exc)})

        # 子串匹配增强（覆盖 CJK 片段与精确子串）
        fallback_patterns = [raw_text] if _CJK_RE.search(raw_text) else []
        for term in like_terms:
            if term not in fallback_patterns:
                fallback_patterns.append(term)

        like_sql = """
            SELECT DISTINCT a.id
            FROM assets a
            LEFT JOIN projects p ON a.project_id = p.id
            LEFT JOIN asset_tags t ON a.id = t.asset_id
            WHERE LOWER(a.name) LIKE LOWER(?)
               OR LOWER(a.description) LIKE LOWER(?)
               OR LOWER(a.usage_instructions) LIKE LOWER(?)
               OR LOWER(a.source_location) LIKE LOWER(?)
               OR LOWER(COALESCE(p.name, '')) LIKE LOWER(?)
               OR LOWER(COALESCE(t.tag, '')) LIKE LOWER(?)
        """

        for pattern_term in fallback_patterns[:8]:
            like_param = f"%{pattern_term}%"
            rows = conn.execute(like_sql, (like_param,) * 6).fetchall()
            for row in rows:
                aid = row["id"]
                matched_ids.add(aid)
                add_reason(aid, "text_substring", 25.0 if pattern_term == raw_text else 20.0)

        # 中文无空格组合词增强（如 "品牌海报" -> 命中同时包含 "品牌" 与 "海报" 的资产）
        cjk_runs = re.findall(r"[\u4e00-\u9fff]{4,}", raw_text)
        for run in cjk_runs[:3]:
            bigrams: list[str] = []
            for idx in range(len(run) - 1):
                bg = run[idx : idx + 2]
                if bg not in bigrams:
                    bigrams.append(bg)
            bigram_hits: dict[str, int] = {}
            for bg in bigrams[:10]:
                like_param = f"%{bg}%"
                rows = conn.execute(like_sql, (like_param,) * 6).fetchall()
                for row in rows:
                    aid = row["id"]
                    bigram_hits[aid] = bigram_hits.get(aid, 0) + 1
            for aid, hit_count in bigram_hits.items():
                if hit_count >= 2:
                    matched_ids.add(aid)
                    add_reason(aid, "cjk_compound", 18.0 * hit_count)

        return matched_ids

    def _hydrate_results(
        self,
        conn: sqlite3.Connection,
        asset_ids: set[str],
        scores: dict[str, float],
        reasons: dict[str, list[str]],
    ) -> list[SearchResultItem]:
        placeholders = ",".join("?" for _ in asset_ids)
        id_tuple = tuple(asset_ids)

        asset_rows = conn.execute(
            f"""
            SELECT
                a.*,
                p.id AS proj_id,
                p.name AS proj_name,
                p.project_type AS proj_type,
                p.status AS proj_status
            FROM assets a
            LEFT JOIN projects p ON a.project_id = p.id
            WHERE a.id IN ({placeholders})
            """,
            id_tuple,
        ).fetchall()

        results: list[SearchResultItem] = []
        for row in asset_rows:
            aid = row["id"]
            version_row = conn.execute(
                """
                SELECT id, version_number, content_hash, file_size,
                       storage_uri, created_at, change_description
                FROM asset_versions
                WHERE asset_id = ?
                ORDER BY version_number DESC
                LIMIT 1
                """,
                (aid,),
            ).fetchone()
            assert version_row is not None

            tag_rows = conn.execute(
                "SELECT tag FROM asset_tags WHERE asset_id = ? ORDER BY tag ASC",
                (aid,),
            ).fetchall()

            rel_rows = conn.execute(
                """
                SELECT
                    r.relation_type,
                    'outgoing' AS direction,
                    a.id AS related_id,
                    a.name AS related_name,
                    a.asset_type AS related_type
                FROM asset_relations r
                JOIN assets a ON r.target_asset_id = a.id
                WHERE r.source_asset_id = ?
                UNION ALL
                SELECT
                    r.relation_type,
                    'incoming' AS direction,
                    a.id AS related_id,
                    a.name AS related_name,
                    a.asset_type AS related_type
                FROM asset_relations r
                JOIN assets a ON r.source_asset_id = a.id
                WHERE r.target_asset_id = ?
                ORDER BY related_name ASC
                """,
                (aid, aid),
            ).fetchall()

            project_summary: ProjectSummary | None = None
            if row["proj_id"] is not None:
                project_summary = ProjectSummary(
                    id=row["proj_id"],
                    name=row["proj_name"],
                    project_type=row["proj_type"],
                    status=ProjectStatus(row["proj_status"]),
                )

            source_location = row["source_location"] or ""
            source_path_exists: bool | None = None
            if source_location and not source_location.startswith(
                ("http://", "https://", "memory://", "github://")
            ):
                source_path_exists = Path(source_location).is_file()

            val_status = ValidationStatus(row["validation_status"])
            reusability_score = float(row["reusability_score"])

            # 轻量质量加权：在文本相关性相近时，优先推荐已验证且可复用性高的资产
            quality_bonus = (10.0 if val_status == ValidationStatus.VERIFIED else 0.0) + (
                reusability_score * 0.1
            )
            final_score = round(scores.get(aid, 0.0) + quality_bonus, 4)

            results.append(
                SearchResultItem(
                    asset_id=aid,
                    asset_name=row["name"],
                    description=row["description"],
                    project=project_summary,
                    asset_type=AssetType(row["asset_type"]),
                    validation_status=val_status,
                    reusability_info=ReusabilityInfo(
                        score=reusability_score,
                        tier=_reusability_tier(reusability_score),
                    ),
                    source_location=source_location,
                    storage_location=row["storage_location"],
                    version=VersionSummary(
                        version_id=version_row["id"],
                        version_number=int(version_row["version_number"]),
                        content_hash=version_row["content_hash"],
                        file_size=int(version_row["file_size"]),
                        storage_uri=version_row["storage_uri"],
                        created_at=version_row["created_at"],
                        change_description=version_row["change_description"],
                    ),
                    related_assets=[
                        RelatedAssetInfo(
                            asset_id=rel["related_id"],
                            asset_name=rel["related_name"],
                            asset_type=AssetType(rel["related_type"]),
                            relation_type=RelationType(rel["relation_type"]),
                            direction=rel["direction"],
                        )
                        for rel in rel_rows
                    ],
                    usage_instructions=row["usage_instructions"],
                    tags=[t["tag"] for t in tag_rows],
                    match_reasons=reasons.get(aid, ["list_all"]),
                    rank_score=final_score,
                    source_path_exists=source_path_exists,
                )
            )
        return results
