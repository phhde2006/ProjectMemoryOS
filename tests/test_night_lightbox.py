"""灯箱契约与原生动作验收，只处理 pytest 临时目录内的合成素材。"""

import base64
import hashlib
import io
import struct

import pytest
from PIL import Image

from app.core.models import AssetType, ImportMode, SecurityClassification
from app.desktop.asset_actions import _ACTION, _commit_selection, _read_selection
from app.workbench.api import Host
from app.workbench.common import Fault


@pytest.fixture
def host(runtime, tmp_path):
    assert runtime.config.db_path.resolve().is_relative_to(tmp_path.resolve())
    assert runtime.config.cas_dir.resolve().is_relative_to(tmp_path.resolve())
    channel = Host(runtime, debug_errors=True)
    assert channel.call("open_session", body={"protocol": 1, "build": "lightbox-test"})["status"] == 200
    return channel


def request(host, op, expected=200, **kwargs):
    reply = host.call(op, **kwargs)
    assert reply["status"] == expected, (op, reply)
    return reply["data"]


def sample(width=40, height=30):
    stream = io.BytesIO()
    Image.new("RGB", (width, height), (30, 72, 110)).save(stream, format="PNG")
    return stream.getvalue()


def preview(host, aid, vid, view=None):
    query = {"version_id": vid, "size": 256} if not view else {"version_id": vid, "view": view, "size": 640}
    data = request(host, "preview" if view else "thumbnail", path={"asset_id": aid}, q=query)
    return Image.open(io.BytesIO(base64.b64decode(data["url"].split(",", 1)[1])))


@pytest.mark.parametrize("attrs,ratio", [
    ('width="400" height="300"', (4, 3)),
    ('viewBox="0 0 1600 900"', (16, 9)),
    ('width="140" height="280"', (1, 2)),
    ('width="2cm" height="1cm"', (2, 1)),
])
def test_lightbox_preserves_svg_dimensions(host, runtime, attrs, ratio):
    raw = f'<svg xmlns="http://www.w3.org/2000/svg" {attrs}><rect width="50" height="50"/></svg>'
    asset = runtime.assets.import_bytes(raw.encode(), name="标本.svg", asset_type=AssetType.SVG)
    rendered = preview(host, asset.asset.id, asset.version.id)
    assert max(rendered.size) == 256 and rendered.width * ratio[1] == rendered.height * ratio[0]
    assert request(host, "asset_source", path={"asset_id": asset.asset.id, "version_id": asset.version.id})["state"] == "archive"


def test_model_three_views_and_unsafe_svg(host, runtime):
    raw = b" " * 80 + struct.pack("<I12fH", 1, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 1, 0)
    item = runtime.assets.import_bytes(raw, name="三角形.stl", asset_type=AssetType.MODEL_3D)
    for view in (1, 2, 3):
        assert preview(host, item.asset.id, item.version.id, view).size == (640, 640)
    bad = runtime.assets.import_bytes(
        b'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><script/></svg>',
        name="不安全.svg", asset_type=AssetType.SVG,
    )
    request(host, "preview", 415, path={"asset_id": bad.asset.id}, q={"version_id": bad.version.id})


@pytest.mark.parametrize("mode", [ImportMode.REFERENCE, ImportMode.MANAGED_COPY])
def test_lightbox_origin_relocate_and_new_version(tmp_path, host, runtime, mode):
    src = tmp_path / "初次.png"
    raw = sample()
    src.write_bytes(raw)
    imported = runtime.assets.import_file(src, asset_type=AssetType.IMAGE, import_mode=mode)
    aid, vid = imported.asset.id, imported.version.id
    path = {"asset_id": aid, "version_id": vid}
    row = request(host, "asset", path={"asset_id": aid})
    before = request(host, "asset_source", path=path)
    assert before["state"] == "ok" and before["can_open"] and before["can_folder"]
    assert str(tmp_path) not in str(before)
    assert before["current_hash"] == before["initial_hash"] == hashlib.sha256(raw).hexdigest()
    src.write_bytes(sample(48, 27))
    drift = request(host, "asset_source", path=path)
    assert drift["state"] == "changed" and drift["can_locate"] and not drift["can_open"]
    assert drift["initial_hash"] != drift["current_hash"] and drift["modified_at"]
    if mode == ImportMode.REFERENCE:
        request(host, "preview", 409, path={"asset_id": aid}, q={"version_id": vid})
    else:
        assert preview(host, aid, vid).size == (40, 30)
    src.unlink()
    missing = request(host, "asset_source", path=path)
    assert missing["state"] == "missing" and missing["can_locate"]
    other = tmp_path / "不同.png"
    other.write_bytes(sample(32, 18))
    with pytest.raises(Fault):
        _commit_selection(host.state, aid, vid, row["rev"], "locate", other,
                          _read_selection(runtime, other, ".png")[0], lambda: True)
    same = tmp_path / "位置变更.png"
    same.write_bytes(raw)
    _commit_selection(host.state, aid, vid, row["rev"], "locate", same,
                      missing["initial_hash"], lambda: True)
    assert request(host, "asset_source", path=path)["state"] == "ok"
    assert preview(host, aid, vid).size == (40, 30)
    assert runtime.assets.get_asset(aid).source_location == str(same)
    old_record = runtime.db.query_one("SELECT storage_uri FROM asset_versions WHERE id=?", (vid,))[0]
    assert old_record == imported.version.storage_uri
    new = request(host, "asset", path={"asset_id": aid})
    assert new["rev"] > row["rev"]
    checksum = _read_selection(runtime, other, ".png")[0]
    for rev, allowed in ((row["rev"], True), (new["rev"], False)):
        with pytest.raises(Fault):
            _commit_selection(host.state, aid, vid, rev, "version", other, checksum, lambda: allowed)
    _commit_selection(host.state, aid, vid, new["rev"], "version", other, checksum, lambda: True)
    current = request(host, "asset", path={"asset_id": aid})
    assert current["version_number"] == 2 and current["version_id"] != vid
    assert preview(host, aid, current["version_id"]).size == (32, 18)
    assert same.read_bytes() == raw and other.read_bytes() == sample(32, 18)
    assert request(host, "versions", path={"asset_id": aid})["total"] == 2


def test_native_action_accepts_no_paths_or_executable(tmp_path, runtime, host):
    for action in ("asset-folder:C:/bad", "asset-open:pmos:asset/a/version/../../bad",
                   "asset-locate:pmos:asset/a/version/v/file", "asset-delete:pmos:asset/a/version/b"):
        assert _ACTION.fullmatch(action) is None
    with pytest.raises(Fault):
        _read_selection(runtime, tmp_path / "sample.exe", ".exe")
    fake = tmp_path / "fake.png"
    fake.write_bytes(b"MZfake")
    with pytest.raises(Fault):
        _read_selection(runtime, fake, ".png")
    meta = runtime.assets.import_bytes(
        sample(), name="受限.png", asset_type=AssetType.IMAGE, security_classification=SecurityClassification.RESTRICTED,
    )
    request(host, "asset_source", 404, path={"asset_id": meta.asset.id, "version_id": meta.version.id})


def test_repin_one_explicit_knowledge_reference_and_preserve_history(runtime, host):
    asset = runtime.assets.import_bytes(sample(), name="图例.png", asset_type=AssetType.IMAGE)
    aid, vid = asset.asset.id, asset.version.id
    path = {"asset_id": aid}
    first = f"pmos:asset/{aid}/version/{vid}"
    note = runtime.knowledge.create_knowledge(
        title="有明确版本的文献", content="资料不改", source_citations=[first, "另一项", first], source_asset_ids=[aid],
    )
    runtime.knowledge.create_knowledge(title="只关联素材", content="无版本", source_asset_ids=[aid], source_citations=["原文"])
    runtime.knowledge.create_knowledge(title="正文提及", content=first, source_citations=["段内 " + first])
    other = runtime.assets.import_bytes(sample(12, 14), name="无关.png", asset_type=AssetType.IMAGE)
    second = runtime.assets.add_version_from_bytes(aid, sample(32, 18))
    full = request(host, "asset", path=path)
    assert full["citation_count"] == 3 and full["outdated_count"] == 2 and full["outdated_versions"] == [1]
    links = request(host, "asset_citations", path=path)
    assert len([r for r in links["items"] if r["version_id"] is None]) == 1
    body = dict(knowledge_id=note.id, knowledge_rev=1, position=2, from_version_id=vid)
    target = dict(path, version_id=second.version.id)
    request(host, "repin_asset", 403, path=target, body=body, rev=full["rev"])
    request(host, "repin_asset", 404, path=target, body=dict(body, from_version_id=other.version.id),
            rev=full["rev"], approved=True)
    request(host, "repin_asset", 412, path=target, body=body, rev=full["rev"] + 1, approved=True)
    request(host, "repin_asset", 409, path=target, body=dict(body, position=1), rev=full["rev"], approved=True)
    request(host, "repin_asset", 422, path=target, body=dict(body, content="不应接收"), rev=full["rev"], approved=True)
    item = request(host, "repin_asset", path=target, body=body, rev=full["rev"], approved=True)
    assert item["knowledge_rev"] == 2
    recorded = runtime.knowledge.get_knowledge(note.id)
    assert recorded.content == "资料不改"
    assert recorded.source_citations == [first, "另一项", f"pmos:asset/{aid}/version/{second.version.id}"]
    assert request(host, "asset", path=path)["outdated_count"] == 1
    assert len(runtime.knowledge.list_revisions(note.id)) == 2
    request(host, "repin_asset", 412, path=target, body=body, rev=full["rev"], approved=True)


def test_rating_tags_and_label_limits(runtime, host):
    asset = runtime.assets.import_bytes(sample(), name="可编辑.png", asset_type=AssetType.IMAGE)
    path = {"asset_id": asset.asset.id}
    current = request(host, "asset", path=path)
    row = request(host, "edit_asset", path=path, rev=current["rev"],
                  body={"user_rating": 4, "user_attitude_note": "喜欢\n原有评语", "add_tags": ["样稿", "项目:海湾"]})
    assert row["user_rating"] == 4 and len(row["tag_items"]) == 2
    row = request(host, "edit_asset", path=path, rev=row["rev"], body={"clear_user_rating": True})
    assert row["user_rating"] is None and row["user_attitude_note"] == "喜欢\n原有评语"
    request(host, "edit_asset", 422, path=path, rev=row["rev"], body={"add_tags": [f"新标签{i}" for i in range(11)]})
    confirmed = request(host, "asset", path=path)
    assert len(confirmed["tag_items"]) == 2 and confirmed["rev"] == row["rev"]


def test_lightbox_preserves_redacted_fields(runtime, host):
    asset = runtime.assets.import_bytes(sample(), name="标本.png", asset_type=AssetType.IMAGE)
    path = {"asset_id": asset.asset.id}
    private_note = r"喜欢，请先检查 C:\synthetic\asset.png"
    runtime.assets.update_metadata(asset.asset.id, user_attitude_note=private_note)
    current = request(host, "asset", path=path)
    assert "user_attitude_note" in current["protected_fields"] and "synthetic" not in str(current)
    request(host, "edit_asset", 403, path=path, rev=current["rev"], body={"user_attitude_note": "中性"})
    result = request(host, "edit_asset", path=path, rev=current["rev"], body={"user_rating": 5})
    assert result["user_rating"] == 5
    assert runtime.assets.get_asset(asset.asset.id).user_attitude_note == private_note
