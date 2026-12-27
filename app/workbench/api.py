"""Private ASGI application. Never mounted on the public HTTP server."""

import asyncio
import base64
from datetime import datetime, timezone
import json
import re
import time
import uuid
import inspect
import operator
from functools import reduce

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import TypeAdapter

from app.core import exceptions as errors
from . import assets, catalog, knowledge, models as m, records, steps, system
from .common import Context, Fault, State, digest, now, safe, screen
from .routes import ROUTES

READ_POST = {"open_session", "close_session", "find", "contact"}
CONFIRM = {
    "confirm_memory",
    "retire_memory",
    "delete_project",
    "rollback_memory",
    "merge",
    "decide",
    "archive_person",
    "archive_interaction",
    "contact",
    "schedule",
    "drive_schedule",
    "drive_backup",
    "set_channel",
    "run_channel",
    "run_suite",
    "pull",
    "toggle",
    "budget",
    "switch",
    "export",
    "resolve",
    "rollback_article",
    "check_candidate",
    "retry",
    "scan",
    "resolve_mirror",
    "resolve_vault",
    "set_backup_scope",
    "validate_asset",
    "repin_asset",
}


def consent(op, body):
    return op in CONFIRM or (op == "run_wiki" and bool(body.get("use_ai")))


def events_after(rt, after):
    rows = [
        dict(r)
        for r in rt.db.query_all("SELECT * FROM ui_events WHERE seq>? ORDER BY seq LIMIT 128", (after,))
    ]
    if rows and rows[0]["seq"] > after + 1:
        return [dict(seq=rows[-1]["seq"], topic="reset", at=now(), entity_id=None, rev=None)]
    return rows


def session(c):
    state = c.state
    if c.op == "close_session":
        state.revoke()
        return {"closed": True}
    if c.op == "receipt":
        with state.lock:
            local = state.local_receipts.get(c.ident)
        if local is not None:
            _, result = local
            return dict(request_id=c.ident, state="committed", target_id=result["id"],
                        result_rev=result["rev"], job_ids=[])
        row = c.one("SELECT * FROM operation_receipts WHERE id=?", c.ident)
        if not row:
            return dict(request_id=c.ident, state="unknown")
        return dict(
            request_id=c.ident,
            state="committed",
            target_id=row["target_id"],
            result_rev=row["result_rev"],
            job_ids=json.loads(row["job_ids"]),
        )
    if c.op == "open_session":
        state.revoke()
        state.born = state.last = time.monotonic()
    end = min(state.born + 28800, state.last + 1800) - time.monotonic()
    return dict(
        protocol=1,
        expires_at=datetime.fromtimestamp(time.time() + end, timezone.utc),
        app_version=c.rt.config.settings.version,
        capabilities=list(ROUTES),
        event_watermark=c.one("SELECT coalesce(max(seq),0) n FROM ui_events")["n"],
        worker_ready=c.rt.jobs.is_running,
    )


def stream(c, request):
    after = int(request.headers.get("Last-Event-ID", c.q.get("after", "0")))
    if after < 0:
        raise Fault()

    async def follow():
        nonlocal after
        idle = 0
        while c.state.valid:
            batch = await asyncio.to_thread(events_after, c.rt, after)
            for row in batch:
                after = row["seq"]
                yield f"id: {after}\nevent: {row['topic']}\ndata: {json.dumps(row)}\n\n"
            if not batch:
                if idle % 30 == 0:
                    yield ": keepalive\n\n"
                idle += 1
                await asyncio.sleep(0.5)

    return StreamingResponse(follow(), media_type="text/event-stream")


HANDLERS = {
    **catalog.HANDLERS,
    **assets.HANDLERS,
    **records.HANDLERS,
    **knowledge.HANDLERS,
    **steps.HANDLERS,
    **system.HANDLERS,
    **dict.fromkeys(["open_session", "session", "close_session", "receipt"], session),
    "stream": stream,
}
assert set(HANDLERS) == set(ROUTES), set(HANDLERS) ^ set(ROUTES)


def schema(name):
    if name == "None":
        return None
    if "|" in name:
        return reduce(operator.or_, map(schema, name.split("|")))
    if name.startswith("Page["):
        return m.Page[schema(name[5:-1])]
    if name.startswith("list["):
        return list[schema(name[5:-1])]
    return getattr(m, name)


def fail(exc, request_id):
    if isinstance(exc, Fault):
        f = exc
    elif isinstance(exc, (errors.EntityNotFoundError, errors.SourceNotFoundError)):
        f = Fault(404, "not_found", "没有找到这份记录")
    elif isinstance(exc, (errors.SecurityPolicyError, errors.PermissionDeniedError)):
        f = Fault(403, "blocked", "操作受限，请核对来源和权限")
    elif isinstance(exc, errors.DuplicateEntityError):
        f = Fault(409, "duplicate", "已有相同记录")
    elif isinstance(exc, (ValueError, errors.ValidationError, RequestValidationError)):
        f = Fault()
    else:
        f = Fault(500, "internal", "这次没有完成，请在「设置」的脱敏日志中查看")
    return JSONResponse(
        {**f.detail, "request_id": request_id}, status_code=f.status, headers={"Cache-Control": "no-store"}
    )


def create_workbench_app(rt, *, debug_errors=False):
    state = State(rt)
    state.responses = {}
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)
    app.state.workbench = state

    @app.middleware("http")
    async def private(req, call_next):
        req.state.rid = uuid.uuid4().hex
        if req.scope.get("workbench") is not state.key or "origin" in req.headers:
            return fail(Fault(403, "private", "仅限本机工作台"), req.state.rid)
        if int(req.headers.get("Content-Length", 0)) > 196608:
            return fail(Fault(413), req.state.rid)
        response = await call_next(req)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Request-Id"] = req.state.rid
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(req, exc):
        if req.url.path.endswith("/session/open"):
            return fail(Fault(409, "state_conflict", "请更新工作台"), req.state.rid)
        return fail(exc, req.state.rid)

    def register(r):
        op = r.op
        output = schema(r.output)
        validator = TypeAdapter(output)
        writing = r.method != "GET" and op not in READ_POST

        def endpoint(request: Request, **params):
            try:
                if op != "open_session" and not state.valid:
                    raise Fault(401, "session_expired", "工作台已锁定")
                body = params.pop("body", None)
                body = body.model_dump(exclude_unset=True) if body else {}
                if consent(op, body) and not request.scope.get("approved"):
                    raise Fault(403, "confirmation_required", "请先在本机逐项确认")
                args = request.query_params
                if set(args) - set(r.query.split(",")) or len(args.multi_items()) > 32:
                    raise Fault()
                q = {}
                for k, v in args.multi_items():
                    if len(v) > (120 if k in ("q", "query") else 256) or not v:
                        raise Fault()
                    if k in ("facet", "relationship_type", "relation_types"):
                        q.setdefault(k, []).append(v)
                    elif k in q:
                        raise Fault()
                    else:
                        q[k] = v
                screen(rt, [body, q])
                match = request.headers.get("If-Match")
                if match and not re.fullmatch(r'"r[1-9]\d{0,12}"', match):
                    raise Fault()
                rev = int(match[2:-1]) if match else None
                ctx = Context(state, op, params, q, body, rev)
                if op == "stream":
                    return stream(ctx, request)

                def handle():
                    data = HANDLERS[op](ctx)
                    if isinstance(data, StreamingResponse):
                        return data
                    valid = validator.validate_python(data)
                    return safe(rt, validator.dump_python(valid, mode="json"))

                if not writing:
                    if op in (
                        "preview",
                        "thumbnail",
                        "logs",
                        "inbox",
                        "vault",
                        "vault_comparison",
                        "diagnostics",
                    ):
                        result = handle()
                    else:
                        with rt.db.read_snapshot():
                            result = handle()
                    if isinstance(result, StreamingResponse):
                        return result
                    if op in ("open_session", "close_session"):
                        state.responses.clear()
                else:
                    rid = request.headers.get("Idempotency-Key", "")
                    if not re.fullmatch(r"[0-9a-fA-F-]{36}", rid) or str(uuid.UUID(rid)) != rid:
                        raise Fault(400, "missing_request_id", "需要有效的操作编号")
                    request.state.rid = rid
                    signature = digest([op, params, body, rev])
                    local_card = op in {"edit_person", "archive_person"} and str(ctx.ident).startswith("wx-")

                    def commit(conn):
                        if not state.valid:
                            raise Fault(401, "session_expired", "工作台已锁定")
                        # 微信名片的操作编号、目标及修改摘要仅在当前会话保留，随锁定清除。
                        with state.lock:
                            local = state.local_receipts.get(rid)
                        if local is not None:
                            if local[0] != signature:
                                raise Fault(409, "idempotency_conflict", "操作编号已使用")
                            return local[1]
                        prev = ctx.one("SELECT digest FROM operation_receipts WHERE id=?", rid)
                        if prev:
                            if prev["digest"] != signature:
                                raise Fault(409, "idempotency_conflict", "操作编号已使用")
                            if rid not in state.responses:
                                raise Fault(409, "already_committed", "操作已完成，请刷新查看")
                            ctx.status, value = state.responses[rid]
                            return value
                        if local_card:
                            with state.lock:
                                if not state.valid:
                                    raise Fault(401, "session_expired", "工作台已锁定")
                                value = handle()
                                state.local_receipts[rid] = (signature, value)
                                if len(state.local_receipts) > 96:
                                    state.local_receipts.pop(next(iter(state.local_receipts)))
                                return value
                        value = handle()
                        jobs = [i["job_id"] for i in value.get("items", [value]) if i.get("job_id")]
                        conn.execute(
                            """INSERT INTO operation_receipts(id,digest,target_id,result_rev,job_ids)
                          VALUES(?,?,?,?,?)""",
                            (
                                rid,
                                signature,
                                value.get("target_id") or value.get("id") or ctx.ident,
                                value.get("rev"),
                                json.dumps(jobs),
                            ),
                        )
                        return value

                    if (
                        op == "run_wiki"
                        and body.get("inbox_id")
                        and not ctx.one("SELECT 1 FROM operation_receipts WHERE id=?", rid)
                    ):
                        _, ctx.inbox_hash = steps.origin(rt, body["inbox_id"])
                    if op == "resolve_vault" and not ctx.one(
                        "SELECT 1 FROM operation_receipts WHERE id=?", rid
                    ):
                        ctx.observed = system.vault_comparison(ctx)
                    result = rt.db.atomic(commit)
                    if state.valid and not local_card:
                        state.responses[rid] = (ctx.status, result)
                        if len(state.responses) > 96:
                            state.responses.pop(next(iter(state.responses)))
                return JSONResponse(result, status_code=ctx.status or int(r.status))
            except Exception as exc:
                if debug_errors and not isinstance(exc, (Fault, errors.MemoryOSError)):
                    raise
                rt.logger.info("工作台 %s · %s", op, type(exc).__name__)
                return fail(exc, request.state.rid)

        param = inspect.Parameter
        keys = [param("request", param.POSITIONAL_OR_KEYWORD, annotation=Request)]
        for key in re.findall(r"{(\w+)}", r.path):
            keys.append(param(key, param.KEYWORD_ONLY, annotation=m.Rev if key == "number" else m.Id))
        if r.body != "None":
            keys.append(param("body", param.KEYWORD_ONLY, annotation=schema(r.body)))
        endpoint.__signature__ = inspect.Signature(keys)
        endpoint.__name__ = op
        app.add_api_route(
            "/api/v1" + r.path,
            endpoint,
            methods=[r.method],
            response_model=output,
            status_code=int(r.status),
        )

    for route in ROUTES.values():
        register(route)
    return app


class Host:
    """Python owns the dispatch capability. No URL, headers or auth fields from the page."""

    def __init__(self, runtime, debug_errors=False):
        self.app = create_workbench_app(runtime, debug_errors=debug_errors)
        self.state = self.app.state.workbench

    def revoke(self):
        self.state.revoke()
        self.state.responses.clear()

    def call(self, op, path=None, q=None, body=None, rev=None, requestId=None, *, approved=False):
        if op not in ROUTES or op == "stream":
            raise Fault()
        r = ROUTES[op]
        path = path or {}
        if set(path) != set(re.findall(r"{(\w+)}", r.path)) or any(
            not re.fullmatch("[a-zA-Z0-9_-]{1,96}", str(v)) for v in path.values()
        ):
            raise Fault()
        headers = {"Idempotency-Key": requestId or str(uuid.uuid4())}
        if rev is not None:
            headers["If-Match"] = f'"r{int(rev)}"'

        async def run():
            async def invoke(scope, receive, send):
                await self.app({**scope, "workbench": self.state.key, "approved": approved}, receive, send)

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=invoke), base_url="http://127.0.0.1", trust_env=False
            ) as client:
                result = await client.request(
                    r.method,
                    "/api/v1" + r.path.format(**path),
                    params=q or {},
                    json=None if r.body == "None" else body or {},
                    headers=headers,
                )
                if result.headers.get("Content-Type") == "image/webp":
                    data = {
                        "url": "data:image/webp;base64," + base64.b64encode(result.content).decode("ascii")
                    }
                else:
                    data = result.json()
                return {"status": result.status_code, "data": data}

        return asyncio.run(run())
