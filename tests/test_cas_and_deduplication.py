"""SHA-256 哈希、内容寻址存储（CAS）与跨资产重复检测测试。"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from app.core.container import MemoryOSRuntime
from app.core.exceptions import IntegrityError, StorageError
from app.core.models import AssetType, ImportMode
from app.storage.cas import ContentAddressedStorage
from app.storage.hashing import compute_bytes_sha256, compute_file_sha256


def test_sha256_file_and_bytes_match(sample_workspace: dict[str, Path]) -> None:
    script = sample_workspace["reconstruct_script"]
    file_hash, file_size = compute_file_sha256(script)
    bytes_hash, bytes_size = compute_bytes_sha256(script.read_bytes())

    assert file_hash == bytes_hash
    assert file_size == bytes_size
    assert len(file_hash) == 64


def test_cas_deduplication_readonly_and_restore(
    tmp_path: Path, sample_workspace: dict[str, Path]
) -> None:
    cas = ContentAddressedStorage(tmp_path / "cas_objects")
    src = sample_workspace["reconstruct_script"]
    src_copy = sample_workspace["duplicate_script"]
    original_bytes = src.read_bytes()
    original_mtime = src.stat().st_mtime_ns

    blob1 = cas.store_file(src)
    blob2 = cas.store_file(src_copy)

    assert blob1.deduplicated is False
    assert blob2.deduplicated is True
    assert blob1.content_hash == blob2.content_hash
    assert blob1.blob_path == blob2.blob_path
    assert cas.count_objects() == 1
    assert cas.verify_blob(blob1.content_hash) is True

    # 原始文件必须保持完好无损
    assert src.read_bytes() == original_bytes
    assert src.stat().st_mtime_ns == original_mtime

    # 恢复测试与防误覆盖保护
    restored_path = tmp_path / "restored" / "recovered.py"
    cas.restore_to(blob1.content_hash, restored_path)
    assert restored_path.read_bytes() == original_bytes

    with pytest.raises(StorageError):
        cas.restore_to(blob1.content_hash, restored_path, overwrite=False)


def test_cas_detects_blob_corruption(tmp_path: Path) -> None:
    cas = ContentAddressedStorage(tmp_path / "cas_corrupt")
    blob = cas.store_bytes(b"immutable asset content")
    assert cas.verify_blob(blob.content_hash) is True

    # 模拟磁盘静默比特翻转/篡改
    os.chmod(blob.blob_path, stat.S_IWRITE | stat.S_IREAD)
    blob.blob_path.write_bytes(b"corrupted asset content")

    assert cas.verify_blob(blob.content_hash) is False
    with pytest.raises(IntegrityError):
        cas.read_bytes(blob.content_hash, verify=True)


def test_asset_manager_cross_project_duplicate_detection(
    runtime: MemoryOSRuntime, sample_workspace: dict[str, Path]
) -> None:
    proj_a = runtime.projects.create_project(name="Project-A")
    proj_b = runtime.projects.create_project(name="Project-B")

    first = runtime.assets.import_file(
        sample_workspace["reconstruct_script"],
        project_id=proj_a.id,
        asset_type=AssetType.SCRIPT,
        import_mode=ImportMode.MANAGED_COPY,
    )
    second = runtime.assets.import_file(
        sample_workspace["duplicate_script"],
        project_id=proj_b.id,
        asset_type=AssetType.SCRIPT,
        import_mode=ImportMode.MANAGED_COPY,
    )

    assert first.is_duplicate_content is False
    assert first.cas_deduplicated is False
    assert second.is_duplicate_content is True
    assert first.asset.id in second.duplicate_asset_ids
    assert second.cas_deduplicated is True
    assert runtime.cas.count_objects() == 1

    duplicates = runtime.assets.find_duplicates_by_hash(first.asset.content_hash)
    assert {a.id for a in duplicates} == {first.asset.id, second.asset.id}

    groups = runtime.assets.find_all_duplicate_groups()
    assert first.asset.content_hash in groups
    assert len(groups[first.asset.content_hash]) == 2
