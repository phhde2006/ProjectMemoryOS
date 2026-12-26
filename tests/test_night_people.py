"""人脉回归只使用临时库、合成联系人和本机私有通道。"""

from pathlib import Path
from uuid import uuid4

import pytest

from app.core.config import ConfigManager
from app.core.container import MemoryOSRuntime
from app.workbench.api import Host


@pytest.fixture
def people_host(tmp_path):
    env = {
        f"PMOS_{kind.upper()}_DIR": str(tmp_path / kind)
        for kind in ("data", "vault", "config", "logs", "backups")
    }
    env["PMOS_MIGRATIONS_DIR"] = str(Path(__file__).resolve().parents[1] / "migrations")
    cfg = ConfigManager.load(project_root=tmp_path, env=env)
    assert all(
        p.resolve().is_relative_to(tmp_path)
        for p in (cfg.db_path, cfg.cas_dir, cfg.config_dir, cfg.vault_dir, cfg.logs_dir, cfg.backups_dir)
    )
    runtime = MemoryOSRuntime(cfg, start_jobs=False)
    try:
        host = Host(runtime, debug_errors=True)
        ok(host, "open_session", body={"protocol": 1, "build": "people-qa"})
        yield host
    finally:
        runtime.close()


def ok(host, op, **params):
    response = host.call(op, **params)
    assert response["status"] in (200, 201, 202), (op, response["status"])
    return response["data"]


def test_name_and_nickname_in_filtered_roster_and_archive(people_host):
    host = people_host
    assert ok(host, "people")["total"] == 0
    name = "海岛望远镜小组"
    p = ok(
        host,
        "add_person",
        body={
            "name": name,
            "nickname": "山雀",
            "organization": "自然观察社",
            "role": "插画师",
            "closeness": 5,
            "relationship_type": "classmate",
        },
    )
    path = {"person_id": p["id"]}
    assert p["name"] == name and p["display_name"] == "山雀"
    for word in (name, "山雀", "观察社", "插画师"):
        result = ok(host, "people", q={"q": word, "relationship_type": ["classmate"]})
        assert result["total"] == 1 and result["items"][0] == p
    assert ok(host, "people", q={"relationship_type": ["friend"]})["total"] == 0
    args = {"path": path, "rev": p["rev"], "body": {"archived": True}}
    assert host.call("archive_person", **args)["status"] == 403
    archived = ok(host, "archive_person", **args, approved=True)
    assert ok(host, "people")["total"] == 0
    assert ok(host, "people", q={"include_archived": True})["items"] == [archived]
    assert archived["status"] == "archived"
    restored = ok(
        host, "archive_person", path=path, rev=archived["rev"], body={"archived": False}, approved=True
    )
    assert restored["status"] == "active" and ok(host, "people")["items"] == [restored]


def test_roster_cursor_preserves_every_card_at_both_widths(people_host):
    host = people_host
    expected = {
        host.state.rt.people.create_person(name=f"合成名片{i:02d}", closeness=5).id for i in range(41)
    }
    for limit in (10, 20):
        query = {"limit": limit, "include_archived": True}
        seen = []
        while True:
            page = ok(host, "people", q=query)
            assert page["total"] == len(expected)
            assert len(page["items"]) == min(limit, len(expected) - len(seen))
            seen.extend(p["id"] for p in page["items"])
            if not page["next_cursor"]:
                break
            query["cursor"] = page["next_cursor"]
        assert len(seen) == len(expected) and set(seen) == expected


def test_contact_requires_fresh_consent_and_never_enters_read_models(people_host):
    host = people_host
    secret = "临时联络码" + uuid4().hex[:12]
    p = ok(host, "add_person", body={"name": "山雀", "contact_info": secret})
    path = {"person_id": p["id"]}
    card = ok(host, "person", path=path)
    assert card["contact_hidden"] and card["profile"]["contact_info"] == ""
    assert host.call("contact", path=path)["status"] == 403
    assert ok(host, "contact", path=path, approved=True) == {"contact_info": secret, "hide_after_seconds": 30}
    assert host.call("contact", path=path)["status"] == 403
    assert ok(host, "find", body={"text": secret}) == []
    assert ok(host, "people", q={"q": secret})["total"] == 0
    outputs = [
        p,
        card,
        ok(host, "people"),
        ok(host, "find", body={"text": "山雀"}),
        ok(host, "orrery"),
        host.state.cache,
        host.state.responses,
    ]
    assert all(secret not in str(data) for data in outputs)
    assert not host.state.rt.db.query_one("SELECT 1 FROM audit_logs WHERE instr(details, ?)", (secret,))
    assert all(
        secret.encode() not in p.read_bytes() for p in host.state.rt.config.logs_dir.rglob("*") if p.is_file()
    )
    host.revoke()
    assert host.call("contact", path=path, approved=True)["status"] == 401


def test_timeline_recent_five_edit_archive_and_restore(people_host):
    host = people_host
    p = ok(host, "add_person", body={"name": "归舟"})
    path = {"person_id": p["id"]}
    rev = p["rev"]
    for day in range(1, 8):
        result = ok(
            host,
            "add_interaction",
            path=path,
            rev=rev,
            body={"interaction_date": f"2024-06-{day:02d}", "summary": f"校对第{day}张图"},
        )
        rev = result["person_rev"]
    log = ok(host, "interactions", path=path, q={"limit": 5})
    assert log["total"] == 7 and len(log["items"]) == 5 and log["next_cursor"]
    assert [i["summary"] for i in log["items"]] == [f"校对第{n}张图" for n in range(7, 2, -1)]
    latest = log["items"][0]
    address = {**path, "interaction_id": latest["id"]}
    updated = ok(host, "edit_interaction", path=address, rev=latest["rev"], body={"summary": "完成校对"})
    assert updated["interaction"]["summary"] == "完成校对"
    archived = ok(
        host,
        "archive_interaction",
        path=address,
        rev=updated["interaction"]["rev"],
        body={"archived": True},
        approved=True,
    )
    assert archived["last_contact_date"] == "2024-06-06"
    assert ok(host, "interactions", path=path)["total"] == 6
    assert ok(host, "interactions", path=path, q={"include_archived": True})["items"][0]["archived"]
    restored = ok(
        host,
        "archive_interaction",
        path=address,
        rev=archived["interaction"]["rev"],
        body={"archived": False},
        approved=True,
    )
    assert restored["last_contact_date"] == "2024-06-07"
