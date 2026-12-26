"""原生只读导入使用独立试验库，原件、队列与收据全部为临时合成数据。"""

from pathlib import Path
from threading import Event

import pytest
from PIL import Image

from app.core.models import AssetType, ValidationStatus
from app.desktop.asset_import import import_one


@pytest.fixture
def samples(runtime, tmp_path):
    assert runtime.config.db_path.resolve().is_relative_to(tmp_path.resolve())
    assert runtime.config.cas_dir.resolve().is_relative_to(tmp_path.resolve())
    root = tmp_path / "本人选择的素材"
    root.mkdir()
    return root


def imported(rt):
    return rt.db.query_one("SELECT count(*) FROM assets")[0]


def test_read_only_image_import_is_idempotent(runtime, samples):
    source = samples / "封面.png"
    Image.new("RGB", (40, 30), "#195674").save(source)
    before = source.read_bytes()
    stamp = source.stat().st_mtime_ns
    receipt = import_one(runtime, source, lambda: True)
    assert receipt.success and "只读引用" in receipt.message
    assert imported(runtime) == 1
    same = import_one(runtime, source, lambda: True)
    assert same.success and "无需重复" in same.message
    assert imported(runtime) == 1
    item = runtime.assets.list_assets()[0]
    assert item.asset_type == AssetType.IMAGE and item.validation_status == ValidationStatus.UNVERIFIED
    assert item.source_location == str(source) and not item.storage_location
    assert not runtime.cas.exists(item.content_hash)
    assert source.read_bytes() == before and source.stat().st_mtime_ns == stamp
    assert runtime.versions.get_latest_version(item.id).storage_uri == source.as_uri()
    assert runtime.db.query_one("SELECT count(*) FROM jobs")[0] == 0


def test_read_only_retry_uses_only_failed_item(runtime, samples):
    missing = samples / "失而复得.md"
    good = samples / "封面.svg"
    good.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 4 3"/>')
    attempts = [import_one(runtime, path, lambda: True) for path in (good, missing)]
    assert [r.success for r in attempts] == [True, False]
    assert "移动或删除" in attempts[-1].message
    missing.write_text("合成试验记录", encoding="utf-8")
    assert import_one(runtime, missing, lambda: True).success
    assert imported(runtime) == 2
    assert {row.asset_type for row in runtime.assets.list_assets()} == {AssetType.SVG, AssetType.DOCUMENT}


@pytest.mark.parametrize("name,content,reason", [
    ("未知.xyz", b"plain", "格式不支持"),
    ("同名.png", b"plain", "与扩展名不符"),
    ("不能运行.txt", b"MZxxx", "可执行"),
    ("无内容.md", b"", "文件为空"),
    ("编码错误.md", b"\xff\xfe", "文本编码"),
    ("遮罩.txt", b"a" * (512 * 1024 - 4) + b" token=synthetic_value", "访问受限"),
])
def test_import_rejects_unsafe_or_unsupported_data(runtime, samples, name, content, reason):
    source = samples / name
    source.write_bytes(content)
    receipt = import_one(runtime, source, lambda: True)
    assert not receipt.success and reason in receipt.message, receipt.message
    assert str(samples) not in receipt.message and name not in receipt.message and "synthetic" not in receipt.message
    assert imported(runtime) == 0 and source.read_bytes() == content


def test_import_cancel_during_work_and_after_database_record(runtime, samples, monkeypatch):
    source = samples / "取消.md"
    source.write_text("取消后不写入", encoding="utf-8")
    assert not import_one(runtime, source, lambda: False).success
    active = Event()
    active.set()
    persist = runtime.assets._persist_new_asset

    def interrupt(**kwargs):
        result = persist(**kwargs)
        active.clear()
        return result

    monkeypatch.setattr(runtime.assets, "_persist_new_asset", interrupt)
    result = import_one(runtime, source, active.is_set)
    assert not result.success and result.message == "已取消"
    assert imported(runtime) == 0
    assert runtime.db.query_one("SELECT count(*) FROM asset_versions")[0] == 0
    assert source.read_text(encoding="utf-8") == "取消后不写入"


def test_internal_path_network_and_relative_path_rejected(runtime, samples):
    internal = runtime.config.logs_dir / "试验.md"
    internal.write_bytes(b"plain")
    for path in (internal, Path("relative.md"), Path(r"\\server\share\file.md")):
        receipt = import_one(runtime, path, lambda: True)
        assert not receipt.success and str(path) not in receipt.message
    assert imported(runtime) == 0
