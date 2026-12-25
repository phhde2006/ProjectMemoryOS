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
from collections import Counter
from pathlib import Path
from typing import Any

from app.core.facets import (
    FACET_ORDER,
    AssetFacet,
    AssetScope,
    classify_asset_facet,
    expand_tag_category_aliases,
    filter_sub_tags,
    format_categorized_tag,
    is_bulk_archive_asset,
    parse_facet,
    parse_scope,
    parse_tag_spec,
    user_rating_weight_delta,
)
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


def _infer_query_facet_intents(raw_text: str) -> tuple[list[AssetFacet], list[str]]:
    """基于通用中英文词根/构词组合推断查询的业务分类意图与规范扩展词（非硬编码题库）。"""
    cleaned = (raw_text or "").strip()
    if not cleaned:
        return [], []
    low = cleaned.lower()
    facets: list[AssetFacet] = []
    expanded: list[str] = []

    def _add(facet: AssetFacet, terms: tuple[str, ...]) -> None:
        if facet not in facets:
            facets.append(facet)
        for t in terms:
            if t not in expanded:
                expanded.append(t)

    # 1. 科研与论文图例（科研/学术/论文/期刊/统计/实验 + 图/绘图/图表/可视化/插图/配图/曲线等）
    sci_domain = any(
        w in low
        for w in (
            "论文", "科研", "学术", "期刊", "实验", "统计", "数据选图", "nature",
            "science", "cns", "matplotlib", "ggplot", "sci", "顶刊", "综述",
        )
    )
    chart_noun = any(
        w in low
        for w in (
            "图例", "配图", "插图", "绘图", "图表", "可视化", "曲线", "散点",
            "柱状", "热力图", "箱线图", "小提琴", "折线", "对比图", "选图", "figure", "plot", "chart",
        )
    )
    if (sci_domain and (chart_noun or "图" in low)) or any(
        w in low for w in ("论文图", "科研图", "学术图", "统计图", "数据可视化", "按数据选图", "实验结果图")
    ):
        _add(AssetFacet.PAPER_CHART, ("论文图例", "科研", "图表", "按数据选图"))

    # 2. 演示文稿 / PPT
    if any(
        w in low
        for w in (
            "ppt", "pptx", "幻灯片", "投影片", "演示文稿", "演示稿", "演示模板", "汇报稿",
            "答辩课件", "答辩ppt", "演讲稿", "路演ppt", "课件", "slide", "deck", "汇报ppt",
        )
    ) or ("演讲" in low and any(w in low for w in ("投影", "片", "演示", "汇报", "稿"))):
        _add(AssetFacet.SLIDES, ("演示文稿", "PPT", "汇报"))

    # 3. 三维模型 / 3D
    if any(
        w in low
        for w in (
            "3d", "三维", "立体模型", "建模", "模型渲染", "stl", "obj", "glb",
            "gltf", "fbx", "blender", "three.js", "3d打印", "三维打印", "渲染模型",
        )
    ):
        _add(AssetFacet.MODEL_3D, ("三维", "3D", "模型"))

    # 4. SVG 矢量 / 图标
    if any(
        w in low
        for w in (
            "svg", "矢量", "可编辑图", "线稿", "矢量图标", "矢量插画", "icon",
            "图标", "logo", "徽标", "标志",
        )
    ):
        _add(AssetFacet.SVG, ("SVG", "矢量", "图标"))

    # 5. 图像与海报（排除纯科研论文图例场景）
    poster_hit = any(
        w in low
        for w in (
            "海报", "封面", "立绘", "原画", "角色图", "人物图", "宣传图",
            "banner", "横幅", "壁纸", "背景图", "视觉图", "人物插画", "角色插画", "角色海报",
        )
    )
    if poster_hit and AssetFacet.PAPER_CHART not in facets:
        _add(AssetFacet.IMAGE, ("海报", "立绘", "封面", "角色"))

    # 6. 技能与脚本
    if any(
        w in low
        for w in (
            "技能", "skill", "工作流", "workflow", "脚本", "script",
            "agent工具", "工具链", "自动化脚本", "提示词", "prompt", "插件",
        )
    ):
        _add(AssetFacet.SKILL_CODE, ("技能", "Skill", "工作流", "脚本"))

    # 7. 设计配套
    if any(w in low for w in ("配色", "调色板", "字体", "设计规范", "样机", "mockup", "设计套件")):
        _add(AssetFacet.DESIGN_PACK, ("设计", "配色", "规范"))

    # 8. 视觉短片
    if any(w in low for w in ("视频", "短片", "动画", "宣传片", "剪辑", "mp4", "webm")):
        _add(AssetFacet.VIDEO, ("视频", "短片", "动画"))

    return facets, expanded


_KNOWN_COMMON_ALNUM = frozenset(
    {
        "3d", "2d", "25d", "4k", "2k", "8k", "mp4", "mp3", "h264", "h265", "utf8",
        "fts5", "web3d", "es6", "html5", "css3", "vue3", "py3", "v1", "v2", "v3",
        "gpt4", "gpt4o", "o200k", "b1", "a1", "p0", "p1", "p2", "m1", "m2", "m3",
    }
)


def _extract_strict_identifier_tokens(raw_text: str) -> list[str]:
    """提取查询中明确的编码/编号/强标识符（如 QAZX98765、BUG_1024），作为不可被意图放宽绕过的硬条件。"""
    tokens: list[str] = []
    for tok in re.findall(r"[A-Za-z0-9_-]{5,}", raw_text or ""):
        low = tok.lower()
        if low in _KNOWN_COMMON_ALNUM:
            continue
        has_alpha = any(ch.isalpha() for ch in tok)
        has_digit = any(ch.isdigit() for ch in tok)
        if has_alpha and has_digit:
            if low not in {t.lower() for t in tokens}:
                tokens.append(tok)
    return tokens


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
            reason_scores: dict[str, dict[str, float]] = {}
            candidate_scores: dict[str, float] = {}
            match_reasons: dict[str, list[str]] = {}
            restricted_id_sets: list[set[str]] = []

            _TEXT_EVIDENCE_REASONS = frozenset(
                {"fts5", "text_substring", "cjk_compound", "intent_expanded"}
            )
            _TEXT_EVIDENCE_CAP = 95.0

            def _recompute_score(aid: str) -> float:
                per = reason_scores.get(aid)
                if not per:
                    return 0.0
                text_sum = sum(v for k, v in per.items() if k in _TEXT_EVIDENCE_REASONS)
                other_sum = sum(v for k, v in per.items() if k not in _TEXT_EVIDENCE_REASONS)
                return min(_TEXT_EVIDENCE_CAP, text_sum) + other_sum

            def _add_reason(aid: str, reason: str, boost: float) -> None:
                # 同一证据维度取最高分，且文本证据簇（fts5/子串/二元词/扩展词）合计封顶，防止同源叠加刷分压过目标分类
                per = reason_scores.setdefault(aid, {})
                prev = per.get(reason)
                if prev is None or boost > prev:
                    per[reason] = boost
                    candidate_scores[aid] = _recompute_score(aid)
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

            # 6. 标签维度检索（兼容纯标签名与 `分类:标签` / `项目:xxx`，对旧分类别名等价归一）
            def _resolve_tag_filter_ids(raw_tag: str) -> set[str]:
                text = raw_tag.strip()
                parsed = parse_tag_spec(text)
                has_explicit_cat = (
                    parsed is not None
                    and (":" in text or "：" in text)
                    and parsed[0].lower() != text.lower()
                )
                if has_explicit_cat and parsed is not None:
                    t_val, c_val = parsed
                    cat_aliases = expand_tag_category_aliases(c_val)
                    ph = ",".join("?" for _ in cat_aliases)
                    rows = conn.execute(
                        f"""
                        SELECT DISTINCT asset_id
                        FROM asset_tags
                        WHERE LOWER(tag) = LOWER(?) AND LOWER(category) IN ({ph})
                        """,
                        (t_val, *cat_aliases),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT DISTINCT asset_id FROM asset_tags WHERE LOWER(tag) = LOWER(?)",
                        (text,),
                    ).fetchall()
                return {row["asset_id"] for row in rows}

            raw_tags = [t.strip() for t in query.tags if t and t.strip()]
            if raw_tags:
                per_tag_sets = [_resolve_tag_filter_ids(t) for t in raw_tags]
                if query.match_all_tags:
                    matched = set.intersection(*per_tag_sets) if per_tag_sets else set()
                else:
                    matched = set.union(*per_tag_sets) if per_tag_sets else set()
                restricted_id_sets.append(matched)
                for aid in matched:
                    _add_reason(aid, "tags", 50.0)

            # 6b. 任意标签 OR 匹配与排除标签
            raw_any_tags = [t.strip() for t in query.any_tags if t and t.strip()]
            if raw_any_tags:
                any_sets = [_resolve_tag_filter_ids(t) for t in raw_any_tags]
                matched = set.union(*any_sets) if any_sets else set()
                restricted_id_sets.append(matched)
                for aid in matched:
                    _add_reason(aid, "any_tags", 35.0)

            raw_exclude_tags = [t.strip() for t in query.exclude_tags if t and t.strip()]
            excluded_ids: set[str] = set()
            if raw_exclude_tags:
                ex_sets = [_resolve_tag_filter_ids(t) for t in raw_exclude_tags]
                excluded_ids = set.union(*ex_sets) if ex_sets else set()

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

            # 8. 结构化属性过滤（类型、验证状态、当前版独立实测、最低可复用评分、用户权重评分、可见性与避雷过滤）
            if (
                query.asset_type is not None
                or query.validation_status is not None
                or query.require_version_verified
                or query.min_reusability_score is not None
                or query.min_user_rating is not None
                or query.max_user_rating is not None
                or query.only_rated
                or query.exclude_restricted
                or query.exclude_caution
            ):
                clauses: list[str] = []
                params: list[Any] = []
                if query.asset_type is not None:
                    clauses.append("asset_type = ?")
                    params.append(query.asset_type.value)
                if query.validation_status is not None:
                    clauses.append("validation_status = ?")
                    params.append(query.validation_status.value)
                if query.require_version_verified:
                    clauses.append(
                        """
                        EXISTS (
                            SELECT 1
                            FROM asset_versions av
                            JOIN validation_records vr ON vr.asset_version_id = av.id
                            WHERE av.asset_id = assets.id
                              AND av.version_number = assets.current_version
                              AND vr.result = 'passed'
                              AND vr.promotion_eligible = 1
                        )
                        AND NOT EXISTS (
                            SELECT 1
                            FROM asset_versions av_f
                            JOIN validation_records vr_f ON vr_f.asset_version_id = av_f.id
                            WHERE av_f.asset_id = assets.id
                              AND av_f.version_number = assets.current_version
                              AND vr_f.result = 'failed'
                        )
                        """
                    )
                if query.min_reusability_score is not None:
                    clauses.append("reusability_score >= ?")
                    params.append(float(query.min_reusability_score))
                if query.only_rated:
                    clauses.append("user_rating IS NOT NULL")
                if query.min_user_rating is not None:
                    clauses.append("user_rating >= ?")
                    params.append(int(query.min_user_rating))
                if query.max_user_rating is not None:
                    clauses.append("user_rating <= ?")
                    params.append(int(query.max_user_rating))
                if query.exclude_restricted:
                    clauses.append("security_classification IN ('public', 'internal')")
                if query.exclude_caution:
                    clauses.append("(user_rating IS NULL OR user_rating > 1)")
                    clauses.append("validation_status != 'rejected'")
                rows = conn.execute(
                    f"SELECT id FROM assets WHERE {' AND '.join(clauses)}",
                    tuple(params),
                ).fetchall()
                matched = {row["id"] for row in rows}
                restricted_id_sets.append(matched)
                for aid in matched:
                    _add_reason(aid, "attribute_filter", 15.0)

            # 9. SQLite FTS5 全文检索 + 明确编号硬约束 + 原文优先
            inferred_facets: list[AssetFacet] = []
            inferred_terms: list[str] = []
            strict_id_tokens: list[str] = []
            if query.text and query.text.strip():
                raw_q = query.text.strip()
                strict_id_tokens = _extract_strict_identifier_tokens(raw_q)
                inferred_facets, inferred_terms = _infer_query_facet_intents(raw_q)
                text_matched = self._run_full_text_search(
                    conn,
                    raw_q,
                    _add_reason,
                )
                if strict_id_tokens:
                    # 明确编码/编号作为硬条件：必须全部命中，绝不用同类资产掩盖未找到的编号
                    id_like_sql = """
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
                    strict_sets: list[set[str]] = []
                    for sid in strict_id_tokens:
                        sp = f"%{sid}%"
                        srows = conn.execute(id_like_sql, (sp,) * 6).fetchall()
                        strict_sets.append({r["id"] for r in srows})
                    strict_matched = set.intersection(*strict_sets) if strict_sets else set()
                    text_matched = text_matched & strict_matched if text_matched else strict_matched
                    for aid in text_matched:
                        _add_reason(aid, "exact_identifier", 140.0)
                restricted_id_sets.append(text_matched)

            # 合并约束集合
            if restricted_id_sets:
                final_ids = set.intersection(*restricted_id_sets)
            else:
                rows = conn.execute("SELECT id FROM assets").fetchall()
                final_ids = {row["id"] for row in rows}

            if excluded_ids:
                final_ids -= excluded_ids

            target_scope = parse_scope(query.scope, default=AssetScope.ALL)
            target_facet = parse_facet(query.facet)

            def _collect_filtered_meta(id_pool: set[str]) -> tuple[list[dict[str, Any]], dict[str, int], Counter[str]]:
                f_counts: dict[str, int] = {f.value: 0 for f in FACET_ORDER}
                s_counter: Counter[str] = Counter()
                if not id_pool:
                    return [], f_counts, s_counter
                m_rows = self._fetch_candidate_metadata(conn, id_pool)
                kept: list[dict[str, Any]] = []
                for m in m_rows:
                    r_scope = AssetScope.PPT_LIBRARY if m["is_bulk"] else AssetScope.CURATED
                    if target_scope != AssetScope.ALL and r_scope != target_scope:
                        continue
                    if target_facet is not None and m["facet"] != target_facet:
                        continue
                    kept.append(m)
                    f_counts[m["facet"].value] += 1
                    for t in set(m["tags"]):
                        s_counter[t] += 1
                return kept, f_counts, s_counter

            filtered_meta, facet_counts, sub_tag_counter = _collect_filtered_meta(final_ids)

            # 仅当无硬编码标识符冲突，且原文查询为空或明确业务分类意图未命中目标分类资产时，才用意图规范词补充放宽
            needs_intent_expand = False
            if query.text and query.text.strip() and inferred_facets and not strict_id_tokens:
                if not filtered_meta:
                    needs_intent_expand = True
                elif target_facet is None and not any(
                    m["facet"] in set(inferred_facets) for m in filtered_meta
                ):
                    needs_intent_expand = True

            if needs_intent_expand:
                non_text_sets = restricted_id_sets[:-1] if restricted_id_sets else []
                if non_text_sets:
                    base_pool = set.intersection(*non_text_sets)
                else:
                    base_pool = {r["id"] for r in conn.execute("SELECT id FROM assets").fetchall()}
                if excluded_ids:
                    base_pool -= excluded_ids

                expanded_ids: set[str] = set()
                if inferred_terms:
                    expanded_ids = self._run_intent_term_search(conn, inferred_terms)
                intent_target_facets = (
                    [target_facet]
                    if (target_facet is not None and target_facet in inferred_facets)
                    else list(inferred_facets)
                )
                # 仅将命中目标分类的扩展候选合并进来并记分（绝不给无关跨类资产乱加 intent_expanded 分）
                merged_pool = set(final_ids)
                if expanded_ids:
                    exp_meta = self._fetch_candidate_metadata(conn, expanded_ids & base_pool)
                    for em in exp_meta:
                        if em["facet"] in set(intent_target_facets):
                            _add_reason(em["id"], "intent_expanded", 22.0)
                            merged_pool.add(em["id"])
                if not merged_pool and base_pool:
                    # 仍为空时（如 facet=paper_chart + "论文配图" 或 "演讲用的投影片"），按目标分类兜底召回
                    fb_meta = self._fetch_candidate_metadata(conn, base_pool)
                    for fm in fb_meta:
                        if fm["facet"] in set(intent_target_facets):
                            _add_reason(fm["id"], "facet_intent_normalized", 35.0)
                            merged_pool.add(fm["id"])
                filtered_meta, facet_counts, sub_tag_counter = _collect_filtered_meta(merged_pool)

            if not filtered_meta:
                return SearchResponse(
                    total_count=0,
                    items=[],
                    query=query,
                    facet_counts=facet_counts,
                    top_tags=[],
                )

            # 10.5 高置信分类意图对齐加权（优先于非精确跨类子串命中与通用星级加分，防止跨类资产压过目标分类）
            if inferred_facets and target_facet is None:
                inferred_set = set(inferred_facets)
                for m in filtered_meta:
                    aid = m["id"]
                    if m["facet"] in inferred_set:
                        _add_reason(aid, "facet_intent_match", 120.0)
                    elif m["facet"] == AssetFacet.SKILL_CODE and AssetFacet.SKILL_CODE not in inferred_set:
                        candidate_scores[aid] = candidate_scores.get(aid, 0.0) - 25.0

            # 11. 在轻量化元数据上完成全集排序与分页切片，仅水合当前页 limit 条
            sort_mode = (query.sort_by or "relevance").strip().lower()

            def _sort_key(meta: dict[str, Any]) -> Any:
                aid = meta["id"]
                is_verified = 1 if meta["validation_status"] == ValidationStatus.VERIFIED.value else 0
                score = float(meta["reusability_score"])
                rating = meta["user_rating"]
                rating_delta = user_rating_weight_delta(rating)
                updated = meta["updated_at"] or ""
                if sort_mode == "updated":
                    return (updated, is_verified, score, aid)
                if sort_mode == "reusability":
                    return (score, rating if rating is not None else 0, is_verified, updated, aid)
                if sort_mode == "rating":
                    return (
                        1 if rating is not None else 0,
                        rating if rating is not None else 0,
                        is_verified,
                        score,
                        updated,
                        aid,
                    )
                if sort_mode == "verified":
                    return (is_verified, rating if rating is not None else 0, score, updated, aid)
                if sort_mode == "name":
                    return (meta["name"].lower(), aid)
                # relevance 默认排序：文本匹配度 + 质量加权 + 用户主观权重加权/降权
                quality_bonus = (10.0 if is_verified else 0.0) + (score * 0.1) + rating_delta
                rank_score = round(candidate_scores.get(aid, 0.0) + quality_bonus, 4)
                return (rank_score, rating if rating is not None else 0, is_verified, score, updated, aid)

            filtered_meta.sort(key=_sort_key, reverse=(sort_mode != "name"))
            total_count = len(filtered_meta)
            paged_meta = filtered_meta[query.offset : query.offset + query.limit]
            paged_ids = [m["id"] for m in paged_meta]

            if not paged_ids:
                return SearchResponse(
                    total_count=total_count,
                    items=[],
                    query=query,
                    facet_counts=facet_counts,
                    top_tags=filter_sub_tags(sub_tag_counter, limit=10),
                )

            hydrated = self._hydrate_results(conn, set(paged_ids), candidate_scores, match_reasons)
            by_id = {item.asset_id: item for item in hydrated}
            paged_items = [by_id[aid] for aid in paged_ids if aid in by_id]

            return SearchResponse(
                total_count=total_count,
                items=paged_items,
                query=query,
                facet_counts=facet_counts,
                top_tags=filter_sub_tags(sub_tag_counter, limit=10),
            )

    def _fetch_candidate_metadata(
        self,
        conn: sqlite3.Connection,
        final_ids: set[str],
    ) -> list[dict[str, Any]]:
        """批量拉取候选资产的轻量分类元数据，规避 SQLite IN 参数上限。"""
        base_sql = """
            SELECT
                a.id,
                a.name,
                a.asset_type,
                a.source_location,
                a.validation_status,
                a.reusability_score,
                a.user_rating,
                a.updated_at,
                p.name AS project_name,
                GROUP_CONCAT(t.tag, '\x1f') AS packed_tags
            FROM assets a
            LEFT JOIN projects p ON a.project_id = p.id
            LEFT JOIN asset_tags t ON a.id = t.asset_id
        """
        if len(final_ids) <= 500:
            placeholders = ",".join("?" for _ in final_ids)
            rows = conn.execute(
                f"{base_sql} WHERE a.id IN ({placeholders}) GROUP BY a.id",
                tuple(final_ids),
            ).fetchall()
        else:
            rows = conn.execute(f"{base_sql} GROUP BY a.id").fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            aid = row["id"]
            if len(final_ids) > 500 and aid not in final_ids:
                continue
            packed = row["packed_tags"] or ""
            tags = [tok for tok in packed.split("\x1f") if tok] if packed else []
            results.append(
                {
                    "id": aid,
                    "name": row["name"] or "",
                    "asset_type": row["asset_type"],
                    "source_location": row["source_location"] or "",
                    "validation_status": row["validation_status"],
                    "reusability_score": float(row["reusability_score"]),
                    "user_rating": int(row["user_rating"]) if row["user_rating"] is not None else None,
                    "updated_at": row["updated_at"] or "",
                    "project_name": row["project_name"],
                    "tags": tags,
                    "is_bulk": is_bulk_archive_asset(row["project_name"], tags),
                    "facet": classify_asset_facet(
                        row["asset_type"],
                        row["name"] or "",
                        row["source_location"] or "",
                        tags,
                    ),
                }
            )
        return results

    def _run_intent_term_search(
        self,
        conn: sqlite3.Connection,
        intent_terms: list[str],
    ) -> set[str]:
        """仅在原文未命中或目标分类缺失时调用，按意图规范词查找候选 ID（由外层仅对目标分类记分）。"""
        matched_ids: set[str] = set()
        like_sql = """
            SELECT DISTINCT a.id
            FROM assets a
            LEFT JOIN projects p ON a.project_id = p.id
            LEFT JOIN asset_tags t ON a.id = t.asset_id
            WHERE LOWER(a.name) LIKE LOWER(?)
               OR LOWER(a.description) LIKE LOWER(?)
               OR LOWER(a.usage_instructions) LIKE LOWER(?)
               OR LOWER(COALESCE(p.name, '')) LIKE LOWER(?)
               OR LOWER(COALESCE(t.tag, '')) LIKE LOWER(?)
        """
        for term in intent_terms[:4]:
            param = f"%{term}%"
            for row in conn.execute(like_sql, (param,) * 5).fetchall():
                matched_ids.add(row["id"])
        return matched_ids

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

        # 原文子串匹配（保持精准，不盲目混入泛化同义词污染精准检索）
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
               OR LOWER(COALESCE(a.user_attitude_note, '')) LIKE LOWER(?)
               OR LOWER(a.source_location) LIKE LOWER(?)
               OR LOWER(COALESCE(p.name, '')) LIKE LOWER(?)
               OR LOWER(COALESCE(t.tag, '')) LIKE LOWER(?)
        """

        for pattern_term in fallback_patterns[:6]:
            like_param = f"%{pattern_term}%"
            rows = conn.execute(like_sql, (like_param,) * 7).fetchall()
            for row in rows:
                aid = row["id"]
                matched_ids.add(aid)
                add_reason(aid, "text_substring", 25.0 if pattern_term == raw_text else 20.0)

        # 中文无空格组合词增强（如 "品牌海报" -> 命中同时包含 "品牌" 与 "海报" 的资产，控制长句 LIKE 次数）
        cjk_runs = re.findall(r"[\u4e00-\u9fff]{4,}", raw_text)
        for run in cjk_runs[:2]:
            bigrams: list[str] = []
            for idx in range(0, len(run) - 1, 2 if len(run) > 6 else 1):
                bg = run[idx : idx + 2]
                if bg not in bigrams:
                    bigrams.append(bg)
            bigram_hits: dict[str, int] = {}
            for bg in bigrams[:5]:
                like_param = f"%{bg}%"
                rows = conn.execute(like_sql, (like_param,) * 7).fetchall()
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
                "SELECT tag, category FROM asset_tags WHERE asset_id = ? ORDER BY category ASC, tag ASC",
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
            raw_user_rating = row["user_rating"] if "user_rating" in row.keys() else None
            user_rating = int(raw_user_rating) if raw_user_rating is not None else None
            user_attitude_note = (
                str(row["user_attitude_note"] or "") if "user_attitude_note" in row.keys() else ""
            )
            rated_at = row["rated_at"] if "rated_at" in row.keys() else None

            # 轻量质量加权 + 用户主观权重评分修正（5★/4★ 显著提权，1★ 避雷强降权）
            rating_delta = user_rating_weight_delta(user_rating)
            quality_bonus = (
                (10.0 if val_status == ValidationStatus.VERIFIED else 0.0)
                + (reusability_score * 0.1)
                + rating_delta
            )
            final_score = round(scores.get(aid, 0.0) + quality_bonus, 4)

            item_reasons = list(reasons.get(aid, ["list_all"]))
            if user_rating is not None:
                if user_rating >= 4 and "user_preferred" not in item_reasons:
                    item_reasons.append("user_preferred")
                elif user_rating == 1 and "user_caution_avoid" not in item_reasons:
                    item_reasons.append("user_caution_avoid")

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
                    user_rating=user_rating,
                    user_attitude_note=user_attitude_note,
                    rated_at=rated_at,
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
                    categorized_tags=[
                        format_categorized_tag(t["tag"], t["category"]) for t in tag_rows
                    ],
                    match_reasons=item_reasons,
                    rank_score=final_score,
                    source_path_exists=source_path_exists,
                )
            )
        return results
