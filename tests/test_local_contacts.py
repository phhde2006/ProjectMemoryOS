"""使用合成名片和临时目录验证本机加密名册，不接触实际通讯录。"""

import base64
from io import BytesIO
import json
import os
from pathlib import Path
import uuid

import pytest
from PIL import Image

from app.core.config import ConfigManager
from app.core.container import MemoryOSRuntime
from app.security.local_contacts import ContactConflict, LocalContacts, LocalContactsError
from app.workbench.api import Host


pytestmark = pytest.mark.skipif(os.name != "nt", reason="真实 DPAPI 仅支持 Windows")


def sample(i=1):
    buf = BytesIO()
    Image.new("RGB", (800, 100), (35, 45, i)).save(buf, format="PNG")
    return dict(id="wx-" + uuid.uuid4().hex, name=f"合成测试名片🪴{i}", nickname=f"别称☀️{i}",
                needs_review=True, image=base64.b64encode(buf.getvalue()).decode(),
                created_at="2026-01-01T00:00:00Z")


def test_local_contacts_store(tmp_path):
    row = sample()
    placeholder = {**sample(2), "name": "微信联系人 002", "nickname": ""}
    store = LocalContacts(tmp_path)
    assert store.summaries() == [] and not store.path.exists()
    for invalid in [[row, row], [{**row, "extra": "多余字段"}], [{**row, "image": "not-a-png"}]]:
        with pytest.raises(LocalContactsError) as error:
            store.initialize(invalid)
        assert row["name"] not in str(error.value) and not store.path.exists()
    assert store.initialize([row, placeholder]) == 2
    ciphertext = store.path.read_bytes()
    assert all(row[key].encode() not in ciphertext for key in ("name", "nickname", "image", "id"))
    with pytest.raises(FileExistsError):
        store.initialize([sample(3)])
    assert store.path.read_bytes() == ciphertext
    assert all("image" not in r for r in store.summaries())
    assert store.get(placeholder["id"])["image"] == placeholder["image"]
    changed = store.update(row["id"], 1, name="更正后的姓名🌈", needs_review=False)
    assert changed["rev"] == 2 and not changed["needs_review"] and "image" not in changed
    with pytest.raises(ContactConflict):
        store.update(row["id"], 1, name="过期改动")
    assert LocalContacts(tmp_path).get(row["id"])["name"] == "更正后的姓名🌈"
    assert [p.name for p in store.path.parent.iterdir()] == ["wechat-contacts.dpapi"]


def test_local_contacts_error_preserves_original(tmp_path, monkeypatch):
    store, row = LocalContacts(tmp_path), sample()
    store.initialize([row])
    before = store.path.read_bytes()

    def unavailable(*_):
        raise OSError("不应进入错误响应的敏感内容")

    monkeypatch.setattr("app.security.local_contacts.os.replace", unavailable)
    with pytest.raises(LocalContactsError) as error:
        store.update(row["id"], 1, nickname="未保存")
    assert store.path.read_bytes() == before and "敏感内容" not in str(error.value)
    assert not list(store.path.parent.glob("*.tmp"))


@pytest.fixture
def local_host(tmp_path):
    env = {f"PMOS_{k.upper()}_DIR": str(tmp_path / k) for k in ("data", "vault", "logs", "config", "backups")}
    env["PMOS_MIGRATIONS_DIR"] = str(Path(__file__).resolve().parents[1] / "migrations")
    cfg = ConfigManager.load(project_root=tmp_path, env=env)
    assert all(p.resolve().is_relative_to(tmp_path) for p in (
        cfg.db_path, cfg.data_dir, cfg.cas_dir, cfg.config_dir, cfg.vault_dir, cfg.logs_dir, cfg.backups_dir,
    ))
    rt = MemoryOSRuntime(cfg, start_jobs=False)
    try:
        host = Host(rt, debug_errors=True)
        assert host.call("open_session", body={"protocol": 1, "build": "qa"})["status"] == 200
        yield host, LocalContacts(cfg.data_dir)
    finally:
        rt.close()


def test_workbench_local_only_selection_and_edits(local_host, tmp_path):
    host, store = local_host
    rt = host.state.rt
    row, other = sample(), sample(2)
    store.initialize([row, other])
    normal = host.call("add_person", body={"name": "普通测试角色", "relationship_type": "classmate"})["data"]
    page = host.call("people", q={"limit": 2})["data"]
    assert page["total"] == 3 and page["items"][0] == normal
    assert page["items"][1]["closeness"] is None and page["items"][1]["needs_review"]
    assert page["items"][1]["display_name"] == row["name"]
    assert "image" not in str(page) and row["nickname"] not in str(page)
    next_query = {"limit": 2, "cursor": page["next_cursor"]}
    assert host.call("people", q=next_query)["data"]["items"][0]["id"] == other["id"]
    assert host.call("people", q={"min_closeness": 1})["data"]["items"] == [normal]
    assert host.call("people", q={"relationship_type": ["classmate"]})["data"]["items"] == [normal]
    assert host.call("people", q={"relationship_type": ["wechat"]})["data"]["total"] == 2
    assert host.call("people", q={"relationship_type": ["wechat", "classmate"]})["data"]["total"] == 3
    for term in (row["name"], row["nickname"]):
        assert host.call("people", q={"q": term})["data"]["items"] == [page["items"][1]]
        assert host.call("find", body={"text": term})["data"] == []
    path = {"person_id": row["id"]}
    card = host.call("person", path=path)["data"]
    assert card["mirror"] == "off" and card["profile"]["image"] == row["image"]
    assert card["profile"]["nickname"] == row["nickname"] and other["image"] not in str(card)
    assert host.call("contact", path=path, approved=True)["status"] == 404
    assert host.call("interactions", path=path)["status"] == 404
    assert host.call("edit_person", path=path, body={"closeness": 5}, rev=1)["status"] == 422
    assert host.call("edit_person", path={"person_id": normal["id"]}, body={"needs_review": False}, rev=1)["status"] == 422
    rename = {"name": "更正合成称呼✨", "nickname": "修正别称✨"}
    edit = host.call("edit_person", path=path, body=rename, rev=1)
    assert edit["status"] == 200 and edit["data"]["display_name"] == rename["name"]
    assert host.call("people", q=next_query)["status"] == 409
    assert host.call("edit_person", path=path, body=rename, rev=1)["status"] == 412
    assert not host.call("edit_person", path=path, body={"needs_review": False}, rev=2)["data"]["needs_review"]
    args = dict(path=path, rev=3, body={"archived": True})
    assert host.call("archive_person", **args)["status"] == 403
    assert host.call("archive_person", approved=True, **args)["data"]["status"] == "archived"
    assert host.call("people")["data"]["total"] == 2
    assert host.call("people", q={"include_archived": True})["data"]["total"] == 3
    assert host.call("archive_person", path=path, rev=4, body={"archived": False}, approved=True)["data"]["status"] == "active"
    assert rt.people.get_person(row["id"]) is None
    assert not rt.db.query_one("SELECT 1 FROM person_interactions")
    assert not rt.db.query_one("SELECT 1 FROM mirror_outbox WHERE id=?", (row["id"],))
    assert row["image"] not in str(host.state.responses)
    for file in tmp_path.rglob("*"):
        if file.is_file() and file != store.path:
            data = file.read_bytes()
            assert all(value.encode() not in data for value in (row["name"], row["nickname"], row["image"], *rename.values()))
    host.revoke()
    assert host.call("person", path=path)["status"] == 401


def test_local_receipts_expire_without_being_included_in_database_backups(local_host):
    host, store = local_host
    row = sample()
    store.initialize([row])
    path = {"person_id": row["id"]}
    base = {"path": path, "requestId": str(uuid.uuid4()), "rev": 1}
    edit = {"nickname": "仅限当前名片"}
    first = host.call("edit_person", body=edit, **base)
    assert first["status"] == 200 and first["data"]["rev"] == 2
    assert host.call("edit_person", body=edit, **base) == first
    assert host.call("edit_person", body={"needs_review": False}, **base)["status"] == 409
    rid = {"request_id": base["requestId"]}
    assert host.call("receipt", path=rid)["data"]["result_rev"] == 2
    archive = host.call("archive_person", body={"archived": True}, approved=True, path=path, rev=2)
    assert archive["status"] == 200 and archive["data"]["rev"] == 3
    assert not host.state.rt.db.query_one("SELECT 1 FROM operation_receipts WHERE target_id LIKE 'wx-%'")
    assert not host.state.responses
    assert len(host.state.local_receipts) == 2
    host.revoke()
    assert not host.state.local_receipts
    assert host.call("open_session", body={"protocol": 1, "build": "qa"})["status"] == 200
    assert host.call("receipt", path=rid)["data"]["state"] == "unknown"
    assert store.get(row["id"])["status"] == "archived"


def test_damaged_local_file_does_not_block_regular_people(local_host):
    host, store = local_host
    normal = host.call("add_person", body={"name": "普通名片"})["data"]
    store.initialize([sample()])
    store.path.write_bytes(b"invalid synthetic ciphertext")
    assert host.call("people")["data"]["items"] == [normal]
    result = host.call("people", q={"relationship_type": ["wechat"]})
    assert result["status"] == 409 and "ciphertext" not in json.dumps(result)
