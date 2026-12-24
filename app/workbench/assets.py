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
from app.core.facets import format_categorized_tag
from app.core.version_manager import _uri_to_local_path
from app.workbench.common import Fault, need, screen, hit
from app.workbench.catalog import FACET, PUBLIC
from app.workbench.models import AssetType, ValidationStatus

_DECODERS = threading.BoundedSemaphore(2)
_TILE = f"""SELECT a.id,a.name,a.asset_type,a.project_id,a.updated_at,a.validation_status,
 a.user_rating,a.user_attitude_note,
 v.id version_id,v.version_number,{FACET} facet, coalesce(ev.rev,1) rev
 FROM assets a JOIN asset_versions v ON a.id=v.asset_id AND v.version_number=a.current_version
 LEFT JOIN entity_versions ev ON ev.kind='asset' AND ev.id=a.id WHERE {PUBLIC}"""


def preview_kind(r):
    if r["facet"] != "other" and r["facet"] != "skill":
        return "raster"
    if r["facet"] == "skill" or r["asset_type"] in ("source_code", "script", "ai_prompt"):
        return "excerpt"
    return "none"


def tile(r):
    return dict(r, preview=preview_kind(r))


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
    if "facet" in c.q:
        vals = c.q["facet"]
        if set(vals) - {"image", "svg", "slides", "model", "skill", "other"}:
            raise Fault()
        sql += " AND facet IN (" + ",".join("?" * len(vals)) + ")"
        args += vals
    if "q" in c.q:
        sql += " AND (instr(lower(a.name||a.description||a.usage_instructions||coalesce(a.user_attitude_note,'')),?) OR EXISTS(SELECT 1 FROM asset_tags WHERE asset_id=a.id AND instr(lower(tag),?)))"
        args.extend([c.q["q"].lower()] * 2)
    limit = number(c.q.get("limit", 48), 1, 100)
    key = digest([c.op, c.path, {k: v for k, v in c.q.items() if k != "cursor"}])
    watermark = c.one("SELECT max(seq) n FROM ui_events WHERE topic='asset'")["n"] or 0
    cur = c.q.get("cursor")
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
        sql += " AND (a.updated_at,a.id)<(?,?)"
        args += [updated, last]
    else:
        stamp = now()
        total = c.one("SELECT count(*) n FROM (" + sql + ")", *args)["n"]
    page = c.all(sql + " ORDER BY a.updated_at DESC,a.id DESC LIMIT ?", *args, limit + 1)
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
    return need(c.one(_TILE + " AND a.id=?", c.ident))


def asset(c):
    r = item(c)
    if c.op == "edit_asset":
        c.check(r["rev"])
        data = dict(c.body)
        add_tags = data.pop("add_tags", [])
        remove_tags = data.pop("remove_tags", [])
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
            if remove_tags:
                c.rt.assets.remove_tags(c.ident, remove_tags, actor=c.author)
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
            views=3 if asset["facet"] == "model" else int(preview_kind(asset) == "raster"),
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
        3 if r["facet"] == "model" else 1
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
