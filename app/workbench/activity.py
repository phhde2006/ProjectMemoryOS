"""Record only dispatch metadata. Nested tool calls form one activity."""

import functools
import threading
import time
import uuid
from datetime import datetime, timezone

from app.core.exceptions import PermissionDeniedError, SecurityPolicyError
from app.mcp.permissions import CORE_TOOL_REQUIRED_PERMISSION, TOOL_REQUIRED_PERMISSION


def observe(tools, runtime):
    ctx = threading.local()

    def instrument(name, method, required):
        @functools.wraps(method)
        def call(*args, **kwargs):
            if getattr(ctx, "active", False):
                return method(*args, **kwargs)
            ctx.active = True
            started = time.monotonic()
            state = "allowed"
            try:
                return method(*args, **kwargs)
            except (PermissionDeniedError, SecurityPolicyError) as exc:
                state = "pending" if "approval_id=" in str(exc) else "blocked"
                raise
            except Exception:
                state = "failed"
                raise
            finally:
                ctx.active = False
                action = (
                    "read"
                    if required.value == "read"
                    else ("run" if required.value == "admin" else "write")
                )
                alias = tools.client_name.lower()
                client = next(
                    (c for c in ("Codex", "Antigravity", "Gemini", "ChatGPT", "Claude") if c.lower() in alias),
                    "其他来源",
                )
                record = (
                    uuid.uuid4().hex,
                    datetime.now(timezone.utc).isoformat(),
                    client,
                    name,
                    required.value,
                    tools.permission_level.value,
                    state,
                    action,
                    int((time.monotonic() - started) * 1000),
                    None if state == "allowed" else state,
                )
                try:
                    runtime.db.write_transaction(
                        lambda c: c.execute(
                            "INSERT INTO agent_activity VALUES (?,?,?,?,?,?,?,?,?,?)", record
                        )
                    )
                except Exception:
                    runtime.logger.warning("活动摘要未记录")

        return call

    all_observed = {**TOOL_REQUIRED_PERMISSION, **CORE_TOOL_REQUIRED_PERMISSION}
    for name, level in all_observed.items():
        if hasattr(tools, name):
            setattr(tools, name, instrument(name, getattr(tools, name), level))
