import hashlib
from contextlib import contextmanager
from datetime import datetime, timezone
import re
import time
import secrets
from .common import number, digest, now
import os
from pathlib import Path
import subprocess
import sys
import threading

from fastapi.responses import StreamingResponse
from app.core.facets import (
    AssetFacet,
    AssetScope,
    classify_asset_facet,
    format_categorized_tag,
    is_bulk_archive_asset,
    parse_scope,
)
from app.core.version_manager import _uri_to_local_path
from app.workbench.common import Context, Fault, need, screen, hit, safe
from app.workbench.catalog import PUBLIC
from app.workbench.models import AssetType, ValidationStatus

_DECODERS = threading.BoundedSemaphore(2)
_TILE = f"""SELECT a.id,a.name,a.asset_type,a.project_id,a.source_location,a.updated_at,a.validation_status,
 CASE WHEN a.asset_type='agent_workflow' THEN a.description END AS _intro_source,
 a.user_rating,a.user_attitude_note,p.name project_name,
 v.id version_id,v.version_number, coalesce(ev.rev,1) rev
 FROM assets a JOIN asset_versions v ON a.id=v.asset_id AND v.version_number=a.current_version
 LEFT JOIN projects p ON p.id=a.project_id
 LEFT JOIN entity_versions ev ON ev.kind='asset' AND ev.id=a.id WHERE {PUBLIC}"""

_LEGACY_FACET_MAP: dict[str, set[str]] = {
    "model": {AssetFacet.MODEL_3D.value},
    "skill": {AssetFacet.SKILL_CODE.value},
    "other": {AssetFacet.DATA_DOC.value, AssetFacet.DESIGN_PACK.value, AssetFacet.VIDEO.value},
}
_VALID_FACET_KEYS: set[str] = {f.value for f in AssetFacet} | set(_LEGACY_FACET_MAP.keys())
_HARNESSES = {"codex": "Codex", "claude_code": "Claude Code", "antigravity": "Antigravity"}
_SKILL_FILTERS = {"skills", "universal", "other", *_HARNESSES, *(k + "_only" for k in _HARNESSES)}


def _skill_info(row, tag_rows):
    """仅用登记时的普通标签判定适用范围，避免从文件名、描述或项目标签猜测。"""
    if row["asset_type"] != AssetType.AGENT_WORKFLOW:
        return None, {"other"}
    tags = {t["tag"].strip().casefold() for t in tag_rows if t["category"] == "general"}
    if "skill" not in tags:
        return None, {"other"}
    exclusive = [k for k, name in _HARNESSES.items() if name.casefold() + " 专用" in tags]
    shared = [k for k, name in _HARNESSES.items() if name.casefold() in tags]
    if "通用" in tags and not exclusive:
        return "通用", {"skills", "universal", *_HARNESSES}
    if len(exclusive) == 1 and "通用" not in tags and not set(shared) - set(exclusive):
        key = exclusive[0]
        return _HARNESSES[key] + " 专用", {"skills", key, key + "_only"}
    if shared and not exclusive:
        return "、".join(_HARNESSES[k] for k in shared), {"skills", *shared}
    return "适用范围待确认", {"skills"}


def preview_kind(r, version=None):
    # 原件改名、换版本或移除标签后，历史版本仍按自身的来源判断。
    from urllib.parse import unquote, urlsplit

    uri = (version or {}).get("storage_uri") or ""
    try:
        source_name = Path(unquote(urlsplit(uri).path)).name.casefold()
    except (ValueError, UnicodeError, TypeError, AttributeError):
        # 来源格式不明时保持元数据可用，不产生可能泄露正文的预览。
        return "none"
    if (r.get("skill_scope") or Path(r.get("source_location") or "").name.casefold() == "skill.md"
            or source_name == "skill.md"):
        return "none"
    facet = r["facet"]
    if facet in (AssetFacet.IMAGE.value, AssetFacet.PAPER_CHART.value, AssetFacet.SVG.value, AssetFacet.MODEL_3D.value, AssetFacet.SLIDES.value, "model"):
        return "raster"
    if facet in (AssetFacet.SKILL_CODE.value, "skill") or r["asset_type"] in ("source_code", "script", "ai_prompt"):
        return "excerpt"
    return "none"


def _attach_unified_facet(c, r: dict) -> dict:
    tag_rows = c.all("SELECT tag, category FROM asset_tags WHERE asset_id=?", r["id"])
    tags = [tr["tag"] for tr in tag_rows]
    facet = classify_asset_facet(
        r["asset_type"],
        r["name"],
        r.get("source_location") or "",
        tags,
    ).value
    is_bulk = is_bulk_archive_asset(r.get("project_name"), tags)
    enriched = dict(r)
    enriched["facet"] = facet
    enriched["skill_scope"], _ = _skill_info(r, tag_rows)
    enriched["_is_bulk"] = is_bulk
    return enriched


def tile(rt, r):
    clean = {k: v for k, v in r.items() if not k.startswith("_") and k not in ("source_location", "project_name")}
    intro = None
    if r.get("skill_scope"):
        # 先检查完整说明再取首句，避免截短后漏过敏感字段。目录不读取技能原件。
        description = r.get("_intro_source") or ""
        if description.strip() and safe(rt, description) == description:
            first = re.split(r"[\r\n。！？；]|(?<=[.!?])\s", description.strip(), maxsplit=1)[0].strip()
            intro = (first[:63].rstrip() + "…" if len(first) > 64 else first) or None
    return dict(clean, skill_intro=intro, preview=preview_kind(r))


def assets(c):
    sql = _TILE
    args = []
    for k, enum in (
        ("project_id", str),
        ("asset_type", AssetType),
        ("validation_status", ValidationStatus),
    ):
        if k in c.q:
            sql += f" AND a.{k}=?"
            args.append(enum(c.q[k]))

    requested_facets: set[str] | None = None
    if "facet" in c.q:
        vals = c.q["facet"]
        if set(vals) - _VALID_FACET_KEYS:
            raise Fault()
        requested_facets = set()
        for v in vals:
            if v in _LEGACY_FACET_MAP:
                requested_facets |= _LEGACY_FACET_MAP[v]
            else:
                requested_facets.add(v)

    skill_scope = c.q.get("skill_scope")
    if skill_scope is not None and skill_scope not in _SKILL_FILTERS:
        raise Fault()
    raw_scope = c.q.get("scope")
    default_scope = AssetScope.ALL if "project_id" in c.q else AssetScope.CURATED
    try:
        target_scope = parse_scope(raw_scope, default=default_scope)
    except ValueError as exc:
        raise Fault() from exc

    if "q" in c.q:
        sql += " AND (instr(lower(a.name||a.description||a.usage_instructions||coalesce(a.user_attitude_note,'')),?) OR EXISTS(SELECT 1 FROM asset_tags WHERE asset_id=a.id AND instr(lower(tag),?)))"
        args.extend([c.q["q"].lower()] * 2)

    limit = number(c.q.get("limit", 48), 1, 100)
    key = digest([c.op, c.path, {k: v for k, v in c.q.items() if k != "cursor"}])
    watermark = c.one("SELECT max(seq) n FROM ui_events WHERE topic='asset'")["n"] or 0
    cur = c.q.get("cursor")
    cursor_bound = None
    if cur:
        with c.state.lock:
            entry = c.state.cursors.get(cur)
        if not entry or time.monotonic() - entry[0] > 300:
            raise Fault(410, "cursor_expired", "目录已过期，请刷新")
        _, owner, baseline, position, stamp = entry
        if owner != key:
            raise Fault()
        if baseline != watermark:
            raise Fault(409, "cursor_stale", "标本已有变化，请刷新")
        total, updated, last = position
        cursor_bound = (updated, last)
    else:
        stamp = now()
        total = None

    # 统一采用 facets.py 口径过滤作用域与 9 大业务分类，确保与经典端/MCP 零偏差
    all_rows = c.all(sql + " ORDER BY a.updated_at DESC,a.id DESC", *args)
    tag_rows_all = c.all("SELECT asset_id, tag, category FROM asset_tags")
    tags_by_asset: dict[str, list[dict]] = {}
    for tr in tag_rows_all:
        tags_by_asset.setdefault(tr["asset_id"], []).append(tr)

    matched: list[dict] = []
    for row in all_rows:
        tag_rows = tags_by_asset.get(row["id"], [])
        atags = [tr["tag"] for tr in tag_rows]
        is_bulk = is_bulk_archive_asset(row.get("project_name"), atags)
        row_scope = AssetScope.PPT_LIBRARY if is_bulk else AssetScope.CURATED
        if target_scope != AssetScope.ALL and row_scope != target_scope:
            continue
        facet_val = classify_asset_facet(
            row["asset_type"],
            row["name"],
            row.get("source_location") or "",
            atags,
        ).value
        if requested_facets is not None and facet_val not in requested_facets:
            continue
        label, scopes = _skill_info(row, tag_rows)
        if skill_scope and (facet_val != AssetFacet.SKILL_CODE or skill_scope not in scopes):
            continue
        enriched = dict(row)
        enriched["facet"] = facet_val
        enriched["skill_scope"] = label
        matched.append(enriched)

    if total is None:
        total = len(matched)
    if cursor_bound is not None:
        matched = [x for x in matched if (x["updated_at"], x["id"]) < cursor_bound]

    page = matched[: limit + 1]
    nxt = None
    if len(page) > limit:
        page.pop()
        last = page[-1]
        nxt = secrets.token_urlsafe(18)
        with c.state.lock:
            pool = c.state.cursors
            if len(pool) >= 512:
                pool.pop(next(iter(pool)))
            pool[nxt] = (time.monotonic(), key, watermark, (total, last["updated_at"], last["id"]), stamp)
    return dict(items=[tile(c.rt, x) for x in page], total=total, next_cursor=nxt, as_of=stamp)


def item(c):
    row = need(c.one(_TILE + " AND a.id=?", c.ident))
    return _attach_unified_facet(c, row)


def _citation_rows(c):
    """只识别独立的版本引用。普通关联保持无版本，验证记录不充当使用证据。"""
    return c.all(
        """WITH pins AS (
          SELECT k.id knowledge_id,k.current_revision knowledge_rev,k.title,k.updated_at,
                 v.id version_id,v.version_number,ref.key position
          FROM knowledge k,
            json_each(CASE WHEN json_valid(k.source_citations)
                      THEN k.source_citations ELSE '[]' END) ref
          JOIN asset_versions v ON v.asset_id=?
          WHERE ref.type='text' AND typeof(ref.key)='integer'
            AND ref.value='pmos:asset/'||v.asset_id||'/version/'||v.id
        ), links AS (
          SELECT k.id knowledge_id,k.current_revision knowledge_rev,k.title,k.updated_at,
                 NULL version_id,NULL version_number,NULL position
          FROM knowledge k
          WHERE (EXISTS(SELECT 1 FROM knowledge_assets a WHERE a.asset_id=? AND a.knowledge_id=k.id)
                OR EXISTS(SELECT 1 FROM json_each(CASE WHEN json_valid(k.source_citations)
                       THEN k.source_citations ELSE '[]' END) r
                       WHERE r.type='text' AND r.value='pmos:asset/'||?))
            AND NOT EXISTS (SELECT 1 FROM pins p WHERE p.knowledge_id=k.id)
        )
        SELECT * FROM pins UNION ALL SELECT * FROM links
        ORDER BY updated_at DESC,knowledge_id,position""",
        c.ident, c.ident, c.ident,
    )


def citations(c):
    asset_row = item(c)
    if c.op == "asset_citations":
        return c.page(_citation_rows(c))
    c.check(asset_row["rev"])
    target = selected(c, c.path["version_id"])
    previous = selected(c, c.body["from_version_id"])
    if target["id"] != asset_row["version_id"] or previous["id"] == target["id"]:
        raise Fault(409, "version_changed", "当前版本已有变化，请重新核对")
    note = need(c.rt.knowledge.get_knowledge(c.body["knowledge_id"]))
    if note.current_revision != c.body["knowledge_rev"]:
        raise Fault(412, "stale_revision", "笔记已修改，请重新查看引用")
    old = f"pmos:asset/{c.ident}/version/{previous['id']}"
    new = f"pmos:asset/{c.ident}/version/{target['id']}"
    pos = c.body["position"]
    refs = list(note.source_citations)
    if pos >= len(refs) or refs[pos] != old:
        raise Fault(409, "citation_changed", "引用已有变化，请重新核对")
    if safe(c.rt, note.title) != note.title:
        raise Fault(403, "protected_citation", "请在笔记原处核对引用")
    refs[pos] = new
    # 沿用笔记修订和镜像流程，网页仅能指定已存在的单个引用，无法传入正文或路径。
    from app.workbench.knowledge import article

    ctx = Context(
        c.state, "edit_article", {"knowledge_id": note.id}, {},
        {"source_citations": refs, "reason": f"更新一处素材引用到 v{target['version_number']}"},
        expected=note.current_revision,
    )
    ctx.author = c.author
    updated = article(ctx)
    return dict(knowledge_id=note.id, knowledge_rev=updated["rev"], version_id=target["id"])


def _protected_fields(rt, asset):
    # 页面里的脱敏值只读，避免把“本地文件”等占位符当成新的原文写回。
    return [key for key in ("name", "description", "usage_instructions", "user_attitude_note")
            if safe(rt, getattr(asset, key)) != getattr(asset, key)]


def asset(c):
    r = item(c)
    a = c.rt.assets.get_asset(c.ident)
    protected = _protected_fields(c.rt, a)
    if c.op == "edit_asset":
        c.check(r["rev"])
        if any(key in c.body for key in protected):
            raise Fault(403, "protected_asset_field", "此字段含受保护的原文，请在本机原生窗口核对。")
        data = dict(c.body)
        add_tags = data.pop("add_tags", [])
        remove_tags = data.pop("remove_tags", [])
        remove_tag_ids = data.pop("remove_tag_ids", [])
        replace_tags = data.pop("replace_tags", None)
        note_val = data.get("user_attitude_note")
        if note_val and str(note_val).strip():
            screen(c.rt, str(note_val))
        for candidate_tags in (add_tags, replace_tags or []):
            if candidate_tags:
                screen(c.rt, "\n".join(str(t) for t in candidate_tags))
        if data:
            c.rt.assets.update_metadata(c.ident, **data, actor=c.author)
        if replace_tags is not None:
            c.rt.assets.set_tags(c.ident, replace_tags, actor=c.author)
        else:
            if remove_tags or remove_tag_ids:
                _, removed_rows = c.rt.assets.remove_tags_checked(
                    c.ident,
                    remove_tags,
                    tag_ids=remove_tag_ids,
                    actor=c.author,
                )
                if removed_rows == 0:
                    raise Fault(409, "tag_not_removed", "指定标签不存在或已被移除，请刷新后重试")
            if add_tags:
                c.rt.assets.add_tags(c.ident, add_tags, actor=c.author)
        if (add_tags or replace_tags is not None) and c.one(
            "SELECT count(*) n FROM asset_tags WHERE asset_id=?", c.ident,
        )["n"] > 12:
            raise Fault(422, "too_many_tags", "每件素材最多 12 个标签，请先移除部分标签")
        r = item(c)
        a = c.rt.assets.get_asset(c.ident)
        protected = _protected_fields(c.rt, a)
    related = c.all(
        f"""SELECT a.id,a.name FROM assets a JOIN asset_relations l ON
        (l.source_asset_id=? AND l.target_asset_id=a.id) OR (l.target_asset_id=? AND l.source_asset_id=a.id)
        WHERE {PUBLIC} LIMIT 20""",
        c.ident,
        c.ident,
    )
    refs = _citation_rows(c)
    outdated = [row["version_number"] for row in refs
                if row["version_id"] and row["version_id"] != r["version_id"]]
    return dict(
        **tile(c.rt, r),
        project_name=r["project_name"],
        protected_fields=protected,
        citation_count=len(refs),
        outdated_count=len(outdated),
        outdated_versions=sorted(set(outdated)),
        description=a.description,
        usage_instructions=a.usage_instructions,
        rated_at=a.rated_at,
        tags=[format_categorized_tag(t.tag, t.category) for t in a.tags],
        tag_items=[
            dict(
                id=t.id,
                tag=t.tag,
                category=t.category,
                label=format_categorized_tag(t.tag, t.category),
            )
            for t in a.tags
        ],
        related=[hit("asset", x["id"], x["name"]) for x in related],
    )


def versions(c):
    asset = item(c)
    rows = c.all(
        """SELECT v.*,count(p.id) evidence_count FROM asset_versions v
        LEFT JOIN validation_records p ON p.asset_version_id=v.id WHERE v.asset_id=?
        GROUP BY v.id ORDER BY v.version_number DESC""",
        c.ident,
    )

    def version(v):
        kind = preview_kind(asset, v)
        return dict(
            id=v["id"],
            version_number=v["version_number"],
            created_at=v["created_at"],
            file_size=v["file_size"],
            change_description=v["change_description"],
            validation_status=c.rt.validations.get_version_status(v["id"]),
            evidence_count=v["evidence_count"],
            archived_copy=c.rt.cas.exists(v["content_hash"]),
            preview=kind,
            views=3 if asset["facet"] in ("model", AssetFacet.MODEL_3D.value) else int(kind == "raster"),
        )

    return c.page(rows, version)


def proof(p):
    data = dict(p)
    data.pop("evidence_uri", None)
    data["details"] = data["details"][:1000] or "旧记录未附说明"
    data["environment"] = data["environment"][:200]
    return data


def selected(c, key):
    return need(c.one("SELECT * FROM asset_versions WHERE id=? AND asset_id=?", key, c.ident))


def evidence(c):
    item(c)
    v = selected(c, c.path["version_id"])
    return c.page(
        c.all(
            "SELECT * FROM validation_records WHERE asset_version_id=? ORDER BY created_at DESC,id DESC",
            v["id"],
        ),
        proof,
    )


def validate(c):
    c.check(item(c)["rev"])
    selected(c, c.body["asset_version_id"])
    rec, status = c.rt.validations.record_validation(**c.body, actor=c.author)
    return dict(
        record=proof(rec.model_dump()),
        asset_id=c.ident,
        computed_status=status,
        rev=c.rev("asset", c.ident),
    )


IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif"})
STATIC_SUFFIXES = IMAGE_SUFFIXES | {
    ".svg", ".stl", ".txt", ".md", ".csv", ".json", ".pptx", ".docx", ".xlsx", ".pdf",
    ".avif", ".tif", ".tiff", ".psd", ".ai", ".eps", ".fig", ".mov", ".mp4", ".webm",
}


def check_local_path(path):
    """先做纯路径检查，再访问磁盘。拒绝网络盘、设备、文件流和链接跳转。"""
    if (not path.is_absolute() or path.drive.startswith("\\")
            or ":" in str(path)[2:] or ".." in path.parts or "\x00" in str(path)):
        raise Fault(403, "unsafe_source", "只允许登记的本机文件")
    if os.name == "nt":
        import ctypes

        if (not re.fullmatch("[A-Za-z]:", path.drive)
                or ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) not in (2, 3, 5, 6)
                or any(p.is_reserved() or p.name.endswith((".", " ")) for p in [path, *path.parents])):
            raise Fault(403, "unsafe_source", "只允许本机常规路径")
    if any(p.is_symlink() or getattr(p, "is_junction", lambda: False)() for p in [path, *path.parents]):
        raise Fault(403, "unsafe_source", "不能预览链接文件")


@contextmanager
def _open_local(path, limit):
    check_local_path(path)
    if not path.is_file():
        raise Fault(410, "source_missing", "原文件暂时无法读取")
    expected = path.resolve(strict=True)
    with path.open("rb") as f:
        if os.name == "nt":
            import ctypes, msvcrt

            buf = ctypes.create_unicode_buffer(32768)
            n = ctypes.windll.kernel32.GetFinalPathNameByHandleW(
                ctypes.c_void_p(msvcrt.get_osfhandle(f.fileno())), buf, len(buf), 0
            )
            if not 0 < n < len(buf) or Path(buf.value.removeprefix("\\\\?\\")) != expected:
                raise Fault(403, "unsafe_source", "文件位置已变")
        if os.fstat(f.fileno()).st_size > limit:
            raise Fault(413, "too_large", "文件超过预览上限")
        yield f


def read_local(path, limit):
    with _open_local(path, limit) as f:
        raw = f.read(limit + 1)
        if len(raw) > limit:
            raise Fault(413, "too_large", "文件超过预览上限")
        return raw


def registered_original(asset_row, version):
    """当前版本沿用资产的来源位置。不可变历史版本只能使用该版自己的文件引用。"""
    if asset_row["version_id"] == version["id"]:
        location = (asset_row.get("source_location") or "").strip()
        if location.startswith("file://") or (location and Path(location).is_absolute()):
            return _uri_to_local_path(location)
    uri = version["storage_uri"]
    if uri.startswith("file://"):
        return _uri_to_local_path(uri)
    return None


def check_original_path(rt, path):
    check_local_path(path)
    if rt.screener.screen_path(path).is_blocked:
        raise Fault(403, "unsafe_source", "此文件不允许访问")


def original_state(rt, asset_row, version):
    """原件与归档分开核对。只返回文件状态、校验值及可用操作，不传路径。"""
    sha = version["content_hash"]
    active = asset_row["version_id"] == version["id"]
    path = registered_original(asset_row, version)
    archived = rt.cas.exists(sha)
    suffix = (path or Path(asset_row["name"])).suffix.lower()
    data = dict(state="unavailable", initial_hash=sha, archived_copy=archived,
                can_version=active and suffix in STATIC_SUFFIXES)
    try:
        if path is None:
            if not archived:
                return {**data, "state": "missing", "reason": "archive"}
            path = rt.cas.get_blob_path(sha)
            archive_only = True
        else:
            archive_only = False
            check_original_path(rt, path)
            data["can_folder"] = path.parent.is_dir()
            data["can_locate"] = active and suffix in STATIC_SUFFIXES
        with _open_local(path, 256 * 1024**2) as f:
            start = os.fstat(f.fileno())
            h = hashlib.sha256()
            total = 0
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                total += len(chunk)
                if total > 256 * 1024**2:
                    raise Fault(413, "too_large", "文件超过校验上限")
                h.update(chunk)
            end = os.fstat(f.fileno())
            if (start.st_size, start.st_mtime_ns) != (end.st_size, end.st_mtime_ns) or total != end.st_size:
                return {**data, "reason": "busy"}
        value = h.hexdigest()
        data.update(current_hash=value, current_size=end.st_size,
                    modified_at=datetime.fromtimestamp(end.st_mtime, timezone.utc))
        if value != sha:
            return {**data, "state": "changed", "reason": "archive" if archive_only else None}
        # 原件大图始终经隔离进程转成 WebP。SVG 不交给系统文件关联或网页直接解析。
        data.update(state="archive" if archive_only else "ok", can_locate=False,
                    can_open=not archive_only and suffix in IMAGE_SUFFIXES | {".svg"}
                    and end.st_size <= (2 if suffix == ".svg" else 64) * 1024**2)
        return data
    except Fault as error:
        if error.status == 410:
            return {**data, "state": "missing", "reason": "missing"}
        return {**data, "reason": "large" if error.status == 413 else "blocked"}
    except (OSError, ValueError, OverflowError):
        return {**data, "reason": "failed"}


def asset_source(c):
    row = item(c)
    version = selected(c, c.path["version_id"])
    return original_state(c.rt, row, version)


def get_verified(rt, v):
    sha = v["content_hash"]
    path = rt.cas.get_blob_path(sha)
    if not path.is_file():
        if v["storage_uri"].startswith("cas://"):
            raise Fault(410, "source_missing", "归档副本缺失")
        # 只在当前登记版本定位原件；不更新历史版本的 URI 或校验和。
        row = rt.db.query_one(
            "SELECT source_location FROM assets WHERE id=? AND current_version=?",
            (v["asset_id"], v["version_number"]),
        )
        path = registered_original(
            dict(version_id=v["id"] if row else "", source_location=row["source_location"] if row else ""), v
        )
        if path is None:
            raise Fault(410, "source_missing", "原件未登记")
        check_original_path(rt, path)
    raw = read_local(path, 64 * 1024**2)
    if hashlib.sha256(raw).hexdigest() != sha:
        raise Fault(409, "source_drift", "这一版的原件已变，不能拿新版代替")
    return raw


def preview(c):
    r = item(c)
    if not c.q.get("version_id"):
        raise Fault()
    v = selected(c, c.q["version_id"])
    if c.op == "reference":
        return dict(
            asset_id=c.ident,
            version_id=v["id"],
            version_number=v["version_number"],
            text=f"pmos:asset/{c.ident}/version/{v['id']}",
        )
    small = c.op == "thumbnail"
    size = int(c.q.get("size", 256 if small else 1280))
    view = int(c.q.get("view", 1))
    if size not in ((256, 640, 1280) if small else (640, 1280, 1920)) or not 1 <= view <= (
        3 if r["facet"] in ("model", AssetFacet.MODEL_3D.value) else 1
    ):
        raise Fault()
    kind = preview_kind(r, v)
    if kind == "none" or (kind == "excerpt" and small):
        raise Fault(415, "unsupported_preview", "这种文件暂时没有安全预览")
    raw = get_verified(c.rt, v)
    if kind == "excerpt":
        if len(raw) > 262144:
            raise Fault(413, "too_large", "文字超过预览上限")
        screen(c.rt, raw.decode("utf-8"))
        return dict(
            version_id=v["id"], text=raw[:12288].decode("utf-8", "ignore"), truncated=len(raw) > 12288
        )
    if r["facet"] == "svg":
        screen(c.rt, raw.decode("utf-8"))
    key = (c.ident, v["id"], size, view, r["facet"])
    with c.state.lock:
        data = c.state.cache.get(key)
    if data is None:
        if not _DECODERS.acquire(timeout=3):
            raise Fault(429, "busy", "正在处理别的预览")
        try:
            args = [sys.executable]
            if getattr(sys, "frozen", False):
                args = [str(Path(sys.executable).with_name("pmos.exe")), "--render-workbench"]
            else:
                # The VBS launcher may have bootstrapped site-packages from the base pythonw.
                venv = Path(os.environ.get("VIRTUAL_ENV", sys.prefix))
                python = venv / "Scripts" / "python.exe"
                if python.is_file():
                    args[0] = str(python)
                args += ["-I", "-B", str(Path(__file__).with_name("render.py"))]
            result = subprocess.run(
                [*args, r["facet"], str(size), str(view)],
                input=raw,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                env={
                    k: v
                    for k, v in os.environ.items()
                    if k.upper() in ("SYSTEMROOT", "TEMP", "TMP", "SYSTEMDRIVE", "WINDIR")
                },
            )
            data = result.stdout
            if result.returncode == 3 or len(data) > 8 * 1024**2:
                raise Fault(413, "too_large", "超出安全预览上限")
            if result.returncode or data[8:12] != b"WEBP":
                raise Fault(415, "unsupported_preview", "无法生成安全预览")
        except subprocess.TimeoutExpired:
            raise Fault(415, "unsupported_preview", "预览处理超时")
        finally:
            _DECODERS.release()
        with c.state.lock:
            if c.state.valid:
                c.state.cache[key] = data
                while sum(map(len, c.state.cache.values())) > 32 * 1024**2 or len(c.state.cache) > 192:
                    c.state.cache.pop(next(iter(c.state.cache)))
    return StreamingResponse(
        (data[i : i + 65536] for i in range(0, len(data), 65536)),
        media_type="image/webp",
        headers={"Content-Length": str(len(data))},
    )


HANDLERS = dict(
    assets=assets,
    asset=asset,
    asset_source=asset_source,
    asset_citations=citations,
    repin_asset=citations,
    edit_asset=asset,
    versions=versions,
    evidence=evidence,
    validate_asset=validate,
    preview=preview,
    thumbnail=preview,
    reference=preview,
)
