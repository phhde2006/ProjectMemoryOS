"""Project Memory OS 统一业务分类（Facet）、作用域分舱（Scope）与 AI 精简投影底座。

第一要义（先 AI，再我）：
- 所有分类、作用域隔离与精简投影规则由本模块唯一定义，桌面端、检索引擎与 MCP Server 共享同一口径。
- 将低级大宗模板库（如百度网盘 PPT 素材归档）隔离至 `ppt_library` 分舱，专供 AI 按需索引；
  日常桌面端与默认通用检索聚焦 `curated` 核心精选资产。
"""

from __future__ import annotations

import os
from collections import Counter
from enum import StrEnum
from pathlib import Path
from typing import Any, Iterable

from app.core.models import AssetType, SearchResultItem
from app.storage.database import DatabaseManager


class AssetScope(StrEnum):
    """资产库作用域分舱。"""

    CURATED = "curated"
    PPT_LIBRARY = "ppt_library"
    ALL = "all"


class AssetFacet(StrEnum):
    """9 大互斥中文业务分类。"""

    SKILL_CODE = "skill_code"
    PAPER_CHART = "paper_chart"
    SVG = "svg"
    MODEL_3D = "model_3d"
    IMAGE = "image"
    DESIGN_PACK = "design_pack"
    SLIDES = "slides"
    DATA_DOC = "data_doc"
    VIDEO = "video"


FACET_ORDER: tuple[AssetFacet, ...] = (
    AssetFacet.SKILL_CODE,
    AssetFacet.PAPER_CHART,
    AssetFacet.SVG,
    AssetFacet.MODEL_3D,
    AssetFacet.IMAGE,
    AssetFacet.DESIGN_PACK,
    AssetFacet.SLIDES,
    AssetFacet.DATA_DOC,
    AssetFacet.VIDEO,
)

FACET_LABELS: dict[str, str] = {
    AssetFacet.SKILL_CODE.value: "AI 技能与脚本",
    AssetFacet.PAPER_CHART.value: "科研与论文图例",
    AssetFacet.SVG.value: "矢量图 SVG",
    AssetFacet.MODEL_3D.value: "三维模型与渲染",
    AssetFacet.IMAGE.value: "图像海报与立绘",
    AssetFacet.DESIGN_PACK.value: "字体与设计配套",
    AssetFacet.SLIDES.value: "演示文稿 PPT",
    AssetFacet.DATA_DOC.value: "数据表与参考文档",
    AssetFacet.VIDEO.value: "视觉短片",
}

FACET_DESCRIPTIONS: dict[str, str] = {
    AssetFacet.SKILL_CODE.value: "自建 Skills、Agent 工作流、Python/JS 脚本、可复用组件与源码包",
    AssetFacet.PAPER_CHART.value: "论文图例库、按数据选图与科研配图参考",
    AssetFacet.SVG.value: "纯矢量图与图表模板（自动纠偏历史错标为 image 的 .svg）",
    AssetFacet.MODEL_3D.value: "可编辑三维工程（.blend）、通用模型（.glb/.stl）与渲染成图",
    AssetFacet.IMAGE.value: "海报插画、角色立绘、三视图与各类视觉位图",
    AssetFacet.DESIGN_PACK.value: "字体（TTF/OTF）、素材压缩包（ZIP）与交互网页原型（HTML）",
    AssetFacet.SLIDES.value: "演示文稿与 PPT 模板（.pptx/.ppt/.potx）",
    AssetFacet.DATA_DOC.value: "数据表（CSV/XLSX）、报告文档（DOCX/PDF/MD）与配置文本",
    AssetFacet.VIDEO.value: "视觉短片与动态演示录像（MP4/WebM）",
}

# 用户 1~5 星主观权重评分体系（未评分 = None）
USER_RATING_LABELS: dict[int, str] = {
    1: "避雷弃用",
    2: "慎用参考",
    3: "普通可用",
    4: "推荐复用",
    5: "主力首选",
}

USER_RATING_DESCRIPTIONS: dict[int, str] = {
    1: "严禁直接套用，仅作反面参考或历史留档",
    2: "存在明显短板，需人工改造后才可谨慎参考",
    3: "质量正常，按场景按需使用",
    4: "质量可靠，推荐优先复用",
    5: "核心主力资产，同类需求强烈首选",
}

# 权重分对 AI 相关性检索排序的加权/降权修正值
USER_RATING_WEIGHT_DELTAS: dict[int, float] = {
    1: -45.0,
    2: -12.0,
    3: 0.0,
    4: 12.0,
    5: 24.0,
}


def normalize_user_rating(value: int | None) -> int | None:
    """校验并规范化 1~5 星整数评分（允许 None 表示未评分）。"""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not (1 <= value <= 5):
        raise ValueError("user_rating 必须是 1 到 5 之间的整数，或留空表示未评分")
    return int(value)


def user_rating_label(rating: int | None) -> str:
    if rating is None:
        return "未评"
    return USER_RATING_LABELS.get(int(rating), f"{rating}星")


def format_user_rating_stars(rating: int | None) -> str:
    if rating is None:
        return "—"
    r = max(1, min(5, int(rating)))
    return "★" * r + "☆" * (5 - r)


def format_user_rating_badge(rating: int | None) -> str:
    if rating is None:
        return "未评"
    r = max(1, min(5, int(rating)))
    return f"{r}★ {USER_RATING_LABELS.get(r, '')}".strip()


def user_rating_weight_delta(rating: int | None) -> float:
    if rating is None:
        return 0.0
    return USER_RATING_WEIGHT_DELTAS.get(int(rating), 0.0)


def build_user_attitude_caution(rating: int | None, note: str = "") -> str:
    """当用户标为低分（尤其是 1★ 避雷弃用）时，生成面向 AI 的明确警示语。"""
    cleaned_note = " ".join((note or "").split())
    if rating == 1:
        suffix = f" 评语：{cleaned_note}" if cleaned_note else ""
        return f"【避雷警示】用户已将该资产标为 1★（避雷弃用），请勿直接复用或默认推荐！{suffix}"
    if rating == 2:
        suffix = f" 评语：{cleaned_note}" if cleaned_note else ""
        return f"【慎用提示】用户已将该资产标为 2★（慎用参考），复用前请先说明局限并征求确认。{suffix}"
    return ""


def build_user_attitude_payload(
    rating: int | None,
    note: str = "",
    rated_at: str | None = None,
) -> dict[str, Any]:
    """构建面向 MCP/API 详情响应的结构化用户态度摘要。"""
    cleaned_note = (note or "").strip()
    return {
        "user_rating": rating,
        "rating_label": user_rating_label(rating),
        "stars": format_user_rating_stars(rating),
        "user_attitude_note": cleaned_note,
        "rated_at": rated_at,
        "weight_delta": user_rating_weight_delta(rating),
        "caution": build_user_attitude_caution(rating, cleaned_note),
    }

_SKILL_ASSET_TYPES = frozenset(
    {
        AssetType.AGENT_WORKFLOW.value,
        AssetType.SCRIPT.value,
        AssetType.REUSABLE_COMPONENT.value,
        AssetType.SOURCE_CODE.value,
        AssetType.MCP_CONFIG.value,
        AssetType.AI_PROMPT.value,
    }
)
_MODEL_EXTS = frozenset({".blend", ".glb", ".gltf", ".stl", ".obj", ".fbx"})
_VIDEO_EXTS = frozenset({".mp4", ".webm", ".mov", ".mkv"})
_SLIDE_EXTS = frozenset({".pptx", ".ppt", ".potx", ".ppsx", ".key"})
_DESIGN_EXTS = frozenset(
    {".ttf", ".otf", ".woff", ".woff2", ".zip", ".rar", ".7z", ".html", ".htm", ".psd", ".ai", ".fig"}
)
_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff"})

_BULK_PROJECT_MARKERS = ("百度网盘ppt", "大宗模板")
_BULK_TAG_MARKERS = frozenset({"百度网盘ppt素材", "大宗模板索引"})

_NOISE_TAGS = frozenset(
    {
        "百度网盘ppt素材",
        "大宗模板索引",
        "ppt",
        "pptx",
        "ppt模板",
        "演示文稿",
        "16:9",
        "位图",
        "svg",
        "01_演示文稿_ppt",
        "02_三维模型与渲染_3d",
        "03_矢量图与图表模板_svg",
        "04_海报插画与角色立绘_png",
    }
)


def parse_scope(value: AssetScope | str | None, *, default: AssetScope = AssetScope.ALL) -> AssetScope:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if isinstance(value, AssetScope):
        return value
    return AssetScope(value.strip().lower())


def parse_facet(value: AssetFacet | str | None) -> AssetFacet | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, AssetFacet):
        return value
    return AssetFacet(value.strip().lower())


def extract_ext(name: str | None, source_location: str | None) -> str:
    candidate = (source_location or "").strip() or (name or "").strip()
    if not candidate:
        return ""
    _, ext = os.path.splitext(candidate)
    if not ext and name:
        _, ext = os.path.splitext(name.strip())
    return ext.lower()


def is_bulk_archive_asset(project_name: str | None, tags: Iterable[str] = ()) -> bool:
    """判定资产是否属于低级大宗模板索引库（如百度网盘 PPT 模板库）。"""
    pname = (project_name or "").strip().lower()
    if pname and any(marker in pname for marker in _BULK_PROJECT_MARKERS):
        return True
    for t in tags:
        if t and t.strip().lower() in _BULK_TAG_MARKERS:
            return True
    return False


def classify_asset_facet(
    asset_type: AssetType | str,
    name: str = "",
    source_location: str = "",
    tags: Iterable[str] = (),
) -> AssetFacet:
    """按严格互斥优先级将资产归入 9 大业务分类之一。"""
    at = asset_type.value if isinstance(asset_type, AssetType) else str(asset_type or "").strip().lower()
    nm = (name or "").strip().lower()
    src = (source_location or "").strip().lower()
    ext = extract_ext(nm, src)
    tags_lower = {t.strip().lower() for t in tags if t and t.strip()}

    # 1. AI 技能与脚本代码
    if (
        at in _SKILL_ASSET_TYPES
        or nm.endswith("skill.md")
        or src.endswith("skill.md")
        or "自建skill" in tags_lower
        or "配套脚本" in tags_lower
    ):
        return AssetFacet.SKILL_CODE

    # 2. 科研与论文图例（独立拆分）
    if "论文图例库" in tags_lower or "按数据选图" in tags_lower:
        return AssetFacet.PAPER_CHART

    # 3. 三维模型与渲染
    if at in (AssetType.MODEL_3D.value, AssetType.RENDER_OUTPUT.value) or ext in _MODEL_EXTS:
        return AssetFacet.MODEL_3D

    # 4. 矢量图 SVG（自动找回历史错标为 image 的 .svg 文件）
    if at == AssetType.SVG.value or ext == ".svg":
        return AssetFacet.SVG

    # 5. 视觉短片
    if at == AssetType.VIDEO.value or ext in _VIDEO_EXTS:
        return AssetFacet.VIDEO

    # 6. 演示文稿 PPT
    if ext in _SLIDE_EXTS:
        return AssetFacet.SLIDES

    # 7. 字体与设计配套
    if at == AssetType.DESIGN_ASSET.value or ext in _DESIGN_EXTS:
        return AssetFacet.DESIGN_PACK

    # 8. 图像海报与立绘
    if at == AssetType.IMAGE.value or ext in _IMAGE_EXTS:
        return AssetFacet.IMAGE

    # 9. 数据表与参考文档
    return AssetFacet.DATA_DOC


def _empty_facet_counts() -> dict[str, int]:
    return {f.value: 0 for f in FACET_ORDER}


def filter_sub_tags(tag_counter: Counter[str], *, limit: int = 12) -> list[dict[str, Any]]:
    """过滤纯格式噪音标签，返回用于二级细分的 Top N 标签统计。"""
    cleaned = [(tag, cnt) for tag, cnt in tag_counter.most_common() if tag.lower() not in _NOISE_TAGS]
    if not cleaned:
        cleaned = tag_counter.most_common()
    return [{"tag": tag, "count": cnt} for tag, cnt in cleaned[:limit]]


def compute_asset_taxonomy(
    db: DatabaseManager,
    *,
    scope: AssetScope | str | None = None,
    facet: AssetFacet | str | None = None,
    top_tag_limit: int = 12,
) -> dict[str, Any]:
    """单次只读查询计算全域作用域分布、9 大分类计数与当前二级高频子标签。"""
    target_scope = parse_scope(scope, default=AssetScope.ALL)
    target_facet = parse_facet(facet)

    scope_counts = {
        AssetScope.CURATED.value: 0,
        AssetScope.PPT_LIBRARY.value: 0,
        AssetScope.ALL.value: 0,
    }
    facet_counts = _empty_facet_counts()
    facets_by_scope = {
        AssetScope.CURATED.value: _empty_facet_counts(),
        AssetScope.PPT_LIBRARY.value: _empty_facet_counts(),
    }
    sub_tag_counter: Counter[str] = Counter()

    with db.read_connection() as conn:
        rows = conn.execute(
            """
            SELECT
                a.id,
                a.asset_type,
                a.name,
                a.source_location,
                p.name AS project_name,
                GROUP_CONCAT(t.tag, '\x1f') AS packed_tags
            FROM assets a
            LEFT JOIN projects p ON a.project_id = p.id
            LEFT JOIN asset_tags t ON a.id = t.asset_id
            GROUP BY a.id
            """
        ).fetchall()

    for row in rows:
        packed = row["packed_tags"] or ""
        tags = [tok for tok in packed.split("\x1f") if tok] if packed else []
        is_bulk = is_bulk_archive_asset(row["project_name"], tags)
        row_scope = AssetScope.PPT_LIBRARY if is_bulk else AssetScope.CURATED
        row_facet = classify_asset_facet(
            row["asset_type"],
            row["name"] or "",
            row["source_location"] or "",
            tags,
        )

        scope_counts[AssetScope.ALL.value] += 1
        scope_counts[row_scope.value] += 1
        facets_by_scope[row_scope.value][row_facet.value] += 1

        if target_scope == AssetScope.ALL or target_scope == row_scope:
            facet_counts[row_facet.value] += 1
            if target_facet is None or target_facet == row_facet:
                for tag in set(tags):
                    sub_tag_counter[tag] += 1

    return {
        "total_assets": scope_counts[AssetScope.ALL.value],
        "scope": target_scope.value,
        "facet": target_facet.value if target_facet else None,
        "scope_counts": scope_counts,
        "facet_counts": facet_counts,
        "facets_by_scope": facets_by_scope,
        "facet_labels": dict(FACET_LABELS),
        "facet_descriptions": dict(FACET_DESCRIPTIONS),
        "sub_tags": filter_sub_tags(sub_tag_counter, limit=top_tag_limit),
    }


def _brief_text(text: str | None, max_len: int = 80) -> str:
    compact = " ".join((text or "").split())
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 1].rstrip() + "…"


def compact_search_item(item: SearchResultItem) -> dict[str, Any]:
    """将完整 SearchResultItem 投影为省 Token 的 AI 索引条目（约 200~260 字符）。"""
    proj_name = item.project.name if item.project else None
    facet = classify_asset_facet(item.asset_type, item.asset_name, item.source_location, item.tags)
    is_bulk = is_bulk_archive_asset(proj_name, item.tags)
    filtered_tags = [t for t in item.tags if t.lower() not in _NOISE_TAGS]
    display_tags = (filtered_tags or item.tags)[:6]
    ext = extract_ext(item.asset_name, item.source_location)

    payload: dict[str, Any] = {
        "asset_id": item.asset_id,
        "asset_name": item.asset_name,
        "facet": facet.value,
        "facet_label": FACET_LABELS.get(facet.value, facet.value),
        "asset_type": item.asset_type.value,
        "validation_status": item.validation_status.value,
        "reusability_score": round(float(item.reusability_info.score), 1),
        "version_number": item.version.version_number,
        "project_name": proj_name,
        "tags": display_tags,
        "description_brief": _brief_text(item.description, 80),
        "source_ext": ext,
        "is_bulk_archive": is_bulk,
    }
    if item.user_rating is not None:
        payload["user_rating"] = item.user_rating
        payload["user_rating_label"] = user_rating_label(item.user_rating)
    if item.user_attitude_note and item.user_attitude_note.strip():
        payload["user_attitude_note"] = _brief_text(item.user_attitude_note, 80)
    caution = build_user_attitude_caution(item.user_rating, item.user_attitude_note)
    if caution:
        payload["attitude_warning"] = caution
    if item.source_path_exists is not None:
        payload["source_path_exists"] = item.source_path_exists
    return payload


def resolve_doc_path(filename: str) -> Path | None:
    """定位 docs/ 下文档路径（兼容源码运行与 PyInstaller 冻结运行）。"""
    from app.core.config import get_bundle_root

    candidates = [
        get_bundle_root() / "docs" / filename,
        Path(__file__).resolve().parents[2] / "docs" / filename,
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None
