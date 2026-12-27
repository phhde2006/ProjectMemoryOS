"""只用合成目录和模拟 HTTP 响应核对技能预览，不访问真实技能或仓库。"""
import io
import os
import stat
from types import SimpleNamespace
import zipfile

import httpx
import pytest

from app.workbench import skill_sources as src
from app.workbench.skill_sources import SkillSourceError, prepare_skills, source_label, tree_digest


def manifest(name="sketch"):
    return f"---\nname: {name}\ndescription: >-\n  简单的\n  绘图工具\n---\n正文\n".encode()


def zipped(entries):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
        for name, value in entries.items():
            z.writestr(name, value)
    return data.getvalue()


@pytest.fixture(autouse=True)
def server(monkeypatch):
    state = SimpleNamespace(
        data=zipped({"demo-main/skills/drawing/SKILL.md": manifest(),
                     "demo-main/skills/drawing/scripts/check.py": b"raise RuntimeError()",
                     "demo-main/skills/drawing/examples/sample/SKILL.md": manifest("nested"),
                     "demo-main/skills/drawing/.env": b"ignore",
                     "demo-main/skills/second/SKILL.md": manifest("second"),
                     "demo-main/other.txt": b"unrelated"}),
        calls=[], status=200, headers={},
    )

    def handler(request):
        state.calls.append(request)
        assert request.method == "GET" and "authorization" not in request.headers
        assert request.headers["accept-encoding"] == "identity"
        if state.status == -1:
            raise httpx.ReadTimeout("private-sentinel")
        return httpx.Response(state.status, content=state.data, headers=state.headers)

    client = httpx.Client

    def fake(**kwargs):
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        assert 0 < kwargs["timeout"] <= 30
        return client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(src.httpx, "Client", fake)
    return state


def local(tmp_path):
    folder = tmp_path / "示例"
    folder.mkdir()
    (folder / "SKILL.md").write_bytes(manifest("Sketch"))
    (folder / "scripts").mkdir()
    (folder / "scripts" / "sample.py").write_bytes(b"raise RuntimeError()")
    return folder


def test_local_snapshot_is_independent_and_secrets_are_excluded(tmp_path, server):
    folder = local(tmp_path)
    for name in [".git/index", ".env", "credentials.json", "id_rsa", "tokens.txt",
                 "node_modules/pkg/index.js", "a/private.key"]:
        f = folder / name
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_text("ignore", encoding="utf8")
    workspace = tmp_path / "work"
    first, = prepare_skills(folder, workspace)
    second, = prepare_skills(folder, workspace)
    assert first.name == "sketch" and first.description == "简单的 绘图工具"
    assert first.directory != second.directory and first.directory.is_relative_to(workspace)
    assert first.digest == second.digest == tree_digest(first.directory)
    assert first.file_count == 2 and first.size == len(manifest("Sketch")) + len(b"raise RuntimeError()")
    assert first.directory.name == "sketch" and len(first.digest) == 64
    assert str(tmp_path) not in source_label(folder)
    (folder / "scripts/sample.py").write_bytes(b"modified")
    assert (first.directory / "scripts/sample.py").read_bytes() == b"raise RuntimeError()"
    (first.directory / "scripts/sample.py").rename(first.directory / "scripts/other.py")
    assert tree_digest(first.directory) != first.digest
    (second.directory / ".env").write_bytes(b"added")
    with pytest.raises(SkillSourceError):
        tree_digest(second.directory)
    assert not server.calls


@pytest.mark.parametrize(("link", "ref", "names"), [
    ("github.com/org/demo.git", "HEAD", ["sketch", "second"]),
    ("github.com/org/demo/tree/main/skills/drawing/", "main", ["sketch"]),
    ("github.com/org/demo/blob/v2/SKILL.md", "v2", []),
    ("github.com/org/demo/blob/v2/skills/drawing/SKILL.md", "v2", ["sketch"]),
    ("github.com/org/demo/tree/main/skills/draw", "main", []),
    ("skills.sh/org/demo/sketch", "HEAD", ["sketch"]),
    ("skill.sh/org/demo/second", "HEAD", ["second"]),
    ("skills.sh/org/demo/not-here", "HEAD", []),
])
def test_public_repo_selection_and_alias(tmp_path, server, link, ref, names):
    url = "https://" + link + "?tracking=private-sentinel#readme"
    assert "private-sentinel" not in source_label(url)
    if names:
        records = prepare_skills(url, tmp_path)
        assert [x.name for x in records] == names
        for c in records:
            assert c.digest == tree_digest(c.directory)
            assert c.file_count == (2 if c.name == "sketch" else 1)
    else:
        with pytest.raises(SkillSourceError):
            prepare_skills(url, tmp_path)
        assert not list(tmp_path.iterdir())
    assert [str(req.url) for req in server.calls] == [f"https://codeload.github.com/org/demo/zip/{ref}"]


@pytest.mark.parametrize("url", [
    "http://github.com/a/b", "https://github.com.example/a/b", "https://github.com:443/a/b",
    "https://private-sentinel@github.com/a/b", "https://github.com/a/b/blob/main/README",
    "https://github.com/a/b/tree/main/%2e%2e", "https://github.com/a/b/tree/main/a%2Fb",
    "https://github.com/a/b/tree/main/.git", "https://github.com/a/%2fprivate-sentinel",
    "https://github.com/a/b/issues/3", "https://skills.sh/a/b", "https://skill.sh/a/b/../x",
    "file:///tmp/repo", "relative-path", "https://[private-sentinel/a/b",
])
def test_reject_untrusted_address_before_io(tmp_path, server, url):
    with pytest.raises(SkillSourceError) as err:
        source_label(url)
    with pytest.raises(SkillSourceError):
        prepare_skills(url, tmp_path)
    assert "private-sentinel" not in str(err.value) and not server.calls
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("status", [302, 403, 404, -1])
def test_redirect_error_and_timeout_are_sanitized(tmp_path, server, status):
    server.status = status
    server.headers = {"location": "https://private-sentinel.example"}
    with pytest.raises(SkillSourceError) as err:
        prepare_skills("https://github.com/a/b", tmp_path)
    assert len(server.calls) == 1 and not list(tmp_path.iterdir())
    assert "private-sentinel" not in str(err.value) and str(tmp_path) not in str(err.value)


@pytest.mark.parametrize("bad", [
    "r/../escape", "r/C:/escape", "r/CON.txt", "r/COM¹.ini", "r/a. ", "r/x:stream", "r/a\\b",
    "r/skill.md", "r/a//b", "r/con .ini", "/escape", "r/Dirs/other.txt", "r/dirs/file.txt/sub",
    "r/link", "r/junction", "r/pipe", "r/\u202espoof.txt", "other/file",
])
def test_reject_unsafe_zip_entries(tmp_path, server, bad):
    item = zipfile.ZipInfo(bad)
    if bad == "r/link":
        item.external_attr = (stat.S_IFLNK | 0o777) << 16
    elif bad == "r/junction":
        item.external_attr = stat.FILE_ATTRIBUTE_REPARSE_POINT
    elif bad == "r/pipe":
        item.external_attr = stat.S_IFIFO << 16
    server.data = zipped({"r/SKILL.md": manifest(), "r/dirs/file.txt": b"test", item: b"bad"})
    if "\\" in bad:
        # Windows 的 zipfile 写入时会规范化分隔符，直接构造非规范的文件头。
        server.data = server.data.replace(b"r/a/b", bad.encode())
    with pytest.raises(SkillSourceError):
        prepare_skills("https://github.com/a/b", tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("bad", [
    b"missing", b"---\nname: bad\n---\n", b"---\nname: a\nname: b\ndescription: d\n---",
    b"---\nname: &x test\ndescription: *x\n---", manifest("../unsafe"), manifest("a--b"),
    manifest("con"), manifest("a" * 65), manifest() + b"\n-----BEGIN PRIVATE KEY-----",
    b"---\nname: ok\ndescription: !!python/object/apply:os.system ['bad']\n---",
])
def test_invalid_skill_rolls_back_batch(tmp_path, bad):
    repo = tmp_path / "repo"
    repo.mkdir()
    for folder, raw in (("a", manifest()), ("b", bad)):
        (repo / folder).mkdir()
        (repo / folder / "SKILL.md").write_bytes(raw)
    workspace = tmp_path / "preview"
    workspace.mkdir()
    (workspace / "keep").touch()
    with pytest.raises(SkillSourceError) as err:
        prepare_skills(repo, workspace)
    assert [p.name for p in workspace.iterdir()] == ["keep"]
    assert str(tmp_path) not in str(err.value)


@pytest.mark.parametrize("limit", ["_DOWNLOAD", "_EXPANDED", "_BATCH", "_FILE", "_FILES", "_ENTRIES", "_SKILLS"])
def test_resource_limits(tmp_path, server, monkeypatch, limit):
    monkeypatch.setattr(src, limit, 1)
    with pytest.raises(SkillSourceError):
        prepare_skills("https://github.com/a/b", tmp_path)
    assert not list(tmp_path.iterdir())


def test_no_hardlinks_or_workspace_overlap(tmp_path):
    folder = local(tmp_path)
    with pytest.raises(SkillSourceError):
        prepare_skills(folder, folder / "nested")
    assert not (folder / "nested").exists()
    os.link(folder / "SKILL.md", tmp_path / "hardlink")
    with pytest.raises(SkillSourceError):
        prepare_skills(folder, tmp_path / "preview")
    with pytest.raises(SkillSourceError):
        source_label(folder / "SKILL.md")


def test_no_duplicate_names_or_corrupt_archive(tmp_path, server):
    for data in (zipped({"a/x/SKILL.md": manifest(), "a/y/SKILL.md": manifest()}), b"broken zip"):
        server.data = data
        with pytest.raises(SkillSourceError):
            prepare_skills("https://github.com/a/b", tmp_path)
        assert not list(tmp_path.iterdir())


def test_windows_reparse_point_check():
    fake = SimpleNamespace(st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT, st_mode=stat.S_IFDIR)
    with pytest.raises(SkillSourceError):
        src._ordinary(fake, True)


def test_specific_skill_does_not_import_another_draft(tmp_path, server, monkeypatch):
    server.data = zipped({"r/a/SKILL.md": b"unfinished", "r/b/SKILL.md": manifest()})
    monkeypatch.setattr(src, "_SKILLS", 1)
    record, = prepare_skills("https://skills.sh/org/repo/sketch", tmp_path)
    assert record.name == "sketch" and record.file_count == 1


def test_explicit_hidden_skills_root_is_not_copied(tmp_path, server):
    server.data = zipped({"r/.agents/skills/demo/SKILL.md": manifest(), "r/.agents/config.json": b"private"})
    record, = prepare_skills("https://github.com/org/r/tree/main/.agents/skills/demo", tmp_path)
    assert record.file_count == 1
    assert [x.name for x in record.directory.iterdir()] == ["SKILL.md"]


def test_slow_download_and_false_length(tmp_path, server, monkeypatch):
    server.headers = {"content-length": "1"}
    with monkeypatch.context() as scoped:
        scoped.setattr(src, "_DOWNLOAD", 2)
        with pytest.raises(SkillSourceError, match="过大"):
            prepare_skills("https://github.com/org/demo", tmp_path)
    monkeypatch.setattr(src, "_TIMEOUT", -1)
    with pytest.raises(SkillSourceError, match="超时"):
        prepare_skills("https://github.com/org/demo", tmp_path)
    assert not list(tmp_path.iterdir())


def test_embedded_credential_not_staged_or_echoed(tmp_path):
    folder = local(tmp_path)
    (folder / "config.json").write_bytes(b'{"access_token":"private-sentinel"}')
    workspace = tmp_path / "preview"
    with pytest.raises(SkillSourceError, match="密钥") as exc:
        prepare_skills(folder, workspace)
    assert "private-sentinel" not in str(exc.value) and not list(workspace.iterdir())
