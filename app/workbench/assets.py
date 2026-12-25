import hashlib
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
from app.workbench.common import Fault, need, screen, hit
from app.workbench.catalog import PUBLIC
from app.workbench.models import AssetType, ValidationStatus

_DECODERS = threading.BoundedSemaphore(2)
_TILE = f"""SELECT a.id,a.name,a.asset_type,a.project_id,a.source_location,a.updated_at,a.validation_status,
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


def preview_kind(r):
    facet = r["facet"]
    if facet in (AssetFacet.IMAGE.value, AssetFacet.PAPER_CHART.value, AssetFacet.SVG.value, AssetFacet.MODEL_3D.value, AssetFacet.SLIDES.value, "model"):
        return "raster"
    if facet in (AssetFacet.SKILL_CODE.value, "skill") or r["asset_type"] in ("source_code", "script", "ai_prompt"):
        return "excerpt"
    return "none"


def _attach_unified_facet(c, r: dict) -> dict:
    tag_rows = c.all("SELECT tag FROM asset_tags WHERE asset_id=?", r["id"])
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
    enriched["_is_bulk"] = is_bulk
    return enriched


def tile(r):
    clean = {k: v for k, v in r.items() if k not in ("source_location", "project_name", "_is_bulk")}
    return dict(clean, preview=preview_kind(clean))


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
    tag_rows_all = c.all("SELECT asset_id, tag FROM asset_tags")
    tags_by_asset: dict[str, list[str]] = {}
    for tr in tag_rows_all:
        tags_by_asset.setdefault(tr["asset_id"], []).append(tr["tag"])

    matched: list[dict] = []
    for row in all_rows:
        atags = tags_by_asset.get(row["id"], [])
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
        enriched = dict(row)
        enriched["facet"] = facet_val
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
    return dict(items=[tile(x) for x in page], total=total, next_cursor=nxt, as_of=stamp)


def item(c):
    row = need(c.one(_TILE + " AND a.id=?", c.ident))
    return _attach_unified_facet(c, row)


def asset(c):
    r = item(c)
    if c.op == "edit_asset":
        c.check(r["rev"])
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
        r = item(c)
    a = c.rt.assets.get_asset(c.ident)
    related = c.all(
        f"""SELECT a.id,a.name FROM assets a JOIN asset_relations l ON
        (l.source_asset_id=? AND l.target_asset_id=a.id) OR (l.target_asset_id=? AND l.source_asset_id=a.id)
        WHERE {PUBLIC} LIMIT 20""",
        c.ident,
        c.ident,
    )
    return dict(
        **tile(r),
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
        return dict(
            id=v["id"],
            version_number=v["version_number"],
            created_at=v["created_at"],
            file_size=v["file_size"],
            change_description=v["change_description"],
            validation_status=c.rt.validations.get_version_status(v["id"]),
            evidence_count=v["evidence_count"],
            archived_copy=c.rt.cas.exists(v["content_hash"]),
            preview=preview_kind(asset),
            views=3 if asset["facet"] in ("model", AssetFacet.MODEL_3D.value) else int(preview_kind(asset) == "raster"),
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


def read_local(path, limit):
    if not path.is_absolute() or path.drive.startswith("\\") or ":" in str(path)[2:] or ".." in path.parts:
        raise Fault(403, "unsafe_source", "只允许登记的本机文件")
    if any(p.is_symlink() or getattr(p, "is_junction", lambda: False)() for p in [path, *path.parents]):
        raise Fault(403, "unsafe_source", "不能预览链接文件")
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
        raw = f.read(limit + 1)
        if len(raw) > limit:
            raise Fault(413, "too_large", "文件超过预览上限")
        return raw


def get_verified(rt, v):
    sha = v["content_hash"]
    path = rt.cas.get_blob_path(sha)
    if not path.is_file():
        if v["storage_uri"].startswith("cas://"):
            raise Fault(410, "source_missing", "归档副本缺失")
        path = _uri_to_local_path(v["storage_uri"])
        if rt.screener.screen_path(path).is_blocked:
            raise Fault(403, "unsafe_source", "此文件不允许预览")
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
    kind = preview_kind(r)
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
    edit_asset=asset,
    versions=versions,
    evidence=evidence,
    validate_asset=validate,
    preview=preview,
    thumbnail=preview,
    reference=preview,
)
