"""用合成发行目录检查包边界。测试不会搜索或复制本机资料库。"""
from pathlib import Path
import zipfile

import pytest

from scripts.package_check import PROGRAMS, TEMPLATES, check_bundle, make_portable


@pytest.fixture
def bundle(tmp_path: Path) -> Path:
    output = tmp_path / "dist" / "ProjectMemoryOS"
    output.mkdir(parents=True)
    for name in PROGRAMS | {"LICENSE", "THIRD_PARTY_NOTICES.txt"}:
        (output / name).write_text("fixture", "utf-8")
    root = Path(__file__).resolve().parents[1]
    for rel in [*(f"config/{item}" for item in TEMPLATES), "app/desktop/resources/workbench.rcc",
                "migrations/" + next((root / "migrations").glob("*.sql")).name]:
        path = output / "_internal" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((root / rel).read_bytes())
    qt = output / "_internal/PySide6"
    qt.mkdir()
    for name in ("QtWebEngineProcess.exe", "Qt6WebEngineCore.dll"):
        (qt / name).write_bytes(b"qt")
    return output


@pytest.mark.parametrize("relative", [
    "data/database/app.db", "_internal/example.sqlite-wal", "_internal/config/local_override.yaml",
    "_internal/config/extra.yaml", "_internal/db/identity.dpapi.json", "_internal/.env.local",
    "_internal/old/session.jsonl", "_internal/unused/backup.pmosbak.enc",
    "_internal/certifi/cacert.pem", "_internal/custom/private.pem", "PORTABLE_MODE",
])
def test_personal_material_never_enters_bundle(bundle, relative):
    path = bundle / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"-----BEGIN PRIVATE KEY-----")
    with pytest.raises(ValueError):
        check_bundle(bundle)


def test_changed_template_is_rejected(bundle):
    (bundle / "_internal/config/settings.yaml").write_bytes(b"version: dev")
    with pytest.raises(ValueError, match="资源不一致"):
        check_bundle(bundle)


def test_portable_marker_does_not_leak_into_installer(bundle, tmp_path):
    cert = bundle / "_internal/certifi/cacert.pem"
    cert.parent.mkdir()
    cert.write_bytes(b"-----BEGIN CERTIFICATE-----")
    destination = tmp_path / "portable.zip"
    make_portable(bundle, destination)
    with zipfile.ZipFile(destination) as z:
        assert z.read("portable/PORTABLE_MODE") == b"portable\n"
        assert z.read("portable/_internal/certifi/cacert.pem") == cert.read_bytes()
        assert z.testzip() is None
    assert not (bundle / "PORTABLE_MODE").exists()
    with pytest.raises(FileExistsError):
        make_portable(bundle, destination)
