"""灯箱技能来源。只把选中的普通文件复制到私有预览目录，不运行技能或安装依赖。"""

from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import time
import unicodedata
from dataclasses import dataclass
from urllib.parse import quote, unquote, urlsplit
import zipfile

import httpx
import yaml

from app.security.screening import _CONTENT_SECRET_RULES


class SkillSourceError(ValueError):
    """可直接展示给用户的简短错误。"""


@dataclass(frozen=True)
class SkillCandidate:
    directory: Path
    name: str
    description: str
    digest: str
    file_count: int
    size: int


@dataclass(frozen=True)
class _Remote:
    repo: str
    ref: str = "HEAD"
    folder: tuple[str, ...] = ()
    skill: str = ""
    blob: bool = False


_MIB = 1024 * 1024
_DOWNLOAD = 32 * _MIB
_EXPANDED = 192 * _MIB
_BATCH = 64 * _MIB
_FILE = 16 * _MIB
_ENTRIES = 20_000
_FILES = 2_000
_SKILLS = 100
_TIMEOUT = 45
_BAD_URL = "请使用 GitHub 仓库、技能目录、SKILL.md 或 skills.sh 的 HTTPS 链接。"
_BAD_PATH = "目录中存在不安全的路径、链接或重名文件，请检查后重试。"
_LIMIT = "来源文件过多或过大，请改用单个技能文件夹。"
_INVALID = "请检查 SKILL.md 开头的 YAML 名称与说明。"
_NOT_FOUND = "没有找到匹配的技能，请检查目录、链接及 SKILL.md。"
_DEVICE = re.compile(r"(?i)(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9¹²³])")
_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_EXCLUDE = {
    "__pycache__", "node_modules", "venv", "thumbs.db", "desktop.ini",
    "id_rsa", "id_dsa", "id_ed25519", "id_ecdsa", "netrc", "kubeconfig",
}
_PRIVATE = re.compile(
    r"(?i)(?:^|[-_.])(?:credentials?|secrets?|passwords?|tokens?|auth|private[-_]?key|"
    r"api[-_]?keys?|service[-_]?account|cookies?)(?:$|[-_.])"
)
_SECRET_VALUE = re.compile(
    r"""(?i)["']?(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password)["']?"""
    r"""[ \t]*[:=][ \t]*["']?[a-z0-9+/_.=-]{12,}"""
)


def _check(condition, reason=_BAD_PATH):
    if not condition:
        raise SkillSourceError(reason)


def _part(value: str):
    _check(value and len(value) <= 200 and value[-1] not in " ."
           and not any(c in '<>:"/\\|?*' or unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in value)
           and not _DEVICE.fullmatch(value.split(".", 1)[0].rstrip()))


def _excluded(value: str) -> bool:
    v = value.casefold()
    return bool(v.startswith(".") or v in _EXCLUDE or _PRIVATE.search(v)
                or v.endswith((".pem", ".pfx", ".p12", ".key", ".jks", ".kdbx", ".pyc", ".lnk", ".url")))


def _remote(source: str) -> _Remote:
    _check(isinstance(source, str) and 0 < len(source) <= 2048
           and not re.search(r"[\x00-\x20\x7f\\]", source), _BAD_URL)
    try:
        url = urlsplit(source)
        parts = [unquote(s, errors="strict") for s in url.path.removesuffix("/").split("/")[1:]]
    except ValueError:
        raise SkillSourceError(_BAD_URL) from None
    host = url.netloc.lower()
    _check(url.scheme == "https" and host in {"github.com", "skills.sh", "skill.sh"}
           and 2 <= len(parts) <= 32, _BAD_URL)
    owner, repo, *rest = parts
    repo = repo.removesuffix(".git")
    _check(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", owner)
           and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", repo) and repo.strip("."), _BAD_URL)
    key = owner + "/" + repo
    if host != "github.com":
        _check(len(rest) == 1 and len(rest[0]) <= 64 and _NAME.fullmatch(rest[0].lower()), _BAD_URL)
        return _Remote(key, skill=rest[0].lower())
    if not rest:
        return _Remote(key)
    _check(len(rest) >= 2 and rest[0] in ("tree", "blob"), _BAD_URL)
    kind, ref, *folder = rest
    _check(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", ref) and ".." not in ref, _BAD_URL)
    for i, item in enumerate(folder):
        _part(item)
        # 部分公开仓库把技能放在工具专用的隐藏目录中，只接受明确指向 skills 的链接。
        shared = item in (".agents", ".claude", ".codex") and folder[i+1:i+2] == ["skills"]
        _check((shared or not _excluded(item)) and "%" not in item, _BAD_URL)
    if kind == "blob":
        _check(folder and folder.pop() == "SKILL.md", _BAD_URL)
    return _Remote(key, ref, tuple(folder), blob=kind == "blob")


def _ordinary(info, directory):
    _check(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    _check(stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)


def _local(path: Path, *, create=False) -> Path:
    _check(isinstance(path, Path) and not str(path).startswith(("\\\\", "//"))
           and ".." not in path.parts, "请选择本机的普通文件夹。")
    path = path.absolute()
    for parent in (*reversed(path.parents), path):
        if parent != Path(path.anchor):
            _part(parent.name)
        if create and not parent.exists():
            parent.mkdir()
        _ordinary(parent.lstat(), True)
    return path


def source_label(source: str | Path) -> str:
    """展示来源时只保留短名称，查询参数和本机父目录不进入界面。"""
    try:
        if isinstance(source, Path):
            root = _local(source)
            _check(root.name and not _excluded(root.name), "请选择本机的普通技能文件夹。")
            return "本地文件夹 · " + root.name[:80]
        remote = _remote(source)
        return ("skills.sh · " + remote.repo + "/" + remote.skill if remote.skill
                else "GitHub · " + remote.repo)[:128]
    except SkillSourceError:
        raise
    except (OSError, ValueError):
        raise SkillSourceError("无法读取本机文件夹，请检查位置和访问权限。") from None


def _download(remote: _Remote) -> bytes:
    # 始终构造固定主机请求。不会转发输入链接的参数、认证或系统代理凭据。
    endpoint = f"https://codeload.github.com/{remote.repo}/zip/{quote(remote.ref, safe='')}"
    deadline = time.monotonic() + _TIMEOUT
    body = bytearray()
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=12) as client:
        with client.stream("GET", endpoint, headers={"Accept-Encoding": "identity"}) as response:
            _check(response.status_code == 200, "无法下载公开仓库，请检查仓库地址与分支。")
            length = response.headers.get("content-length", "0")
            _check(length.isdecimal() and len(length) <= 12 and int(length) <= _DOWNLOAD, _LIMIT)
            _check(response.headers.get("content-encoding", "identity").lower() == "identity",
                   "仓库返回了不支持的压缩格式。")
            # 不等待固定长度缓冲区填满，慢速小块响应也要逐次检查总时限。
            for chunk in response.iter_bytes():
                _check(time.monotonic() <= deadline, "下载超时，请稍后重试。")
                _check(len(body) + len(chunk) <= _DOWNLOAD, _LIMIT)
                body.extend(chunk)
    _check(body.count(b"PK\x01\x02") <= _ENTRIES, _LIMIT)
    return bytes(body)


def _validate_paths(entries):
    # 逐层登记拼写，连同 ZIP 内隐式创建的父目录一并检查。
    known = {}
    seen = set()
    for path, is_dir in entries:
        _check(path and len(path) <= 32 and sum(map(len, path)) <= 700)
        for component in path:
            _part(component)
        key = tuple(unicodedata.normalize("NFC", s).casefold() for s in path)
        _check(key not in seen)
        seen.add(key)
        for i in range(1, len(path) + 1):
            expected = (path[:i], i != len(path) or is_dir)
            _check(known.setdefault(key[:i], expected) == expected)
            _check(len(known) <= _ENTRIES * 2, _LIMIT)


def _archive(z: zipfile.ZipFile, remote: _Remote):
    entries, files, roots = [], {}, set()
    total = 0
    _check(len(z.filelist) <= _ENTRIES, _LIMIT)
    for item in z.infolist():
        _check(item.orig_filename == item.filename and "\\" not in item.filename and not item.flag_bits & 1)
        path = tuple(item.filename.removesuffix("/").split("/"))
        mode = stat.S_IFMT(item.external_attr >> 16)
        _check(mode in (0, stat.S_IFDIR if item.is_dir() else stat.S_IFREG)
               and not item.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        _check(item.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED), "不支持此仓库压缩格式。")
        total += item.file_size
        _check(total <= _EXPANDED, _LIMIT)
        entries.append((path, item.is_dir()))
        roots.add(path[0])
        if item.is_dir():
            continue
        _check(len(path) >= 2)
        rel = path[1:]
        tail = rel[len(remote.folder):]
        if rel[:len(remote.folder)] == remote.folder and tail and not any(map(_excluded, tail)):
            files[tail] = item
    _validate_paths(entries)
    _check(len(roots) == 1, "无法识别仓库压缩包的根目录。")
    return files


def _disk(root: Path, *, strict=False):
    entries, files = [], {}

    def visit(folder, prefix):
        with os.scandir(folder) as children:
            for child in children:
                path = prefix + (child.name,)
                _part(child.name)
                _check(len(entries) < _ENTRIES and len(path) <= 32, _LIMIT)
                # Windows 的 DirEntry 缓存不含真实链接数和文件标识。
                info = os.lstat(child.path)
                is_dir = stat.S_ISDIR(info.st_mode)
                _ordinary(info, is_dir)
                entries.append((path, is_dir))
                if _excluded(child.name):
                    _check(not strict)
                    continue
                if is_dir:
                    visit(child.path, path)
                else:
                    files[path] = (Path(child.path), info)

    visit(root, ())
    _validate_paths(entries)
    return files


def _read(item, archive=None, *, limit=None):
    limit = _FILE if limit is None else min(_FILE, limit)
    if archive is not None:
        _check(item.file_size <= limit, _LIMIT)
        with archive.open(item) as stream:
            data = stream.read(limit + 1)
        _check(len(data) == item.file_size, "仓库文件不完整。")
    else:
        path, original = item
        _check(original.st_size <= limit, _LIMIT)
        _ordinary(path.lstat(), False)
        with path.open("rb") as stream:
            info = os.fstat(stream.fileno())
            _ordinary(info, False)
            _check(os.path.samestat(original, info), "来源文件有变，请重新选择。")
            data = stream.read(limit + 1)
    _check(len(data) <= limit, _LIMIT)
    return data


def read_skill_document(directory: Path) -> bytes:
    """预览、校验与登记共用普通文件检查及 1 MiB 限制。"""
    doc = _local(directory) / "SKILL.md"
    return _read((doc, doc.lstat()), limit=_MIB)


def _frontmatter(raw):
    _check(len(raw) <= _MIB, _LIMIT)
    try:
        text = raw.decode("utf-8-sig").replace("\r\n", "\n")
        header = re.match(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", text, re.S)
        _check(header and len(header[1]) <= 32_768, _INVALID)
        for t in yaml.scan(header[1]):
            _check(not isinstance(t, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken, yaml.tokens.TagToken)), _INVALID)
        node = yaml.compose(header[1], Loader=yaml.BaseLoader)
        _check(isinstance(node, yaml.MappingNode), _INVALID)
        fields = {}
        for k, v in node.value:
            _check(isinstance(k, yaml.ScalarNode) and k.value not in fields, _INVALID)
            fields[k.value] = v
        return fields, text[header.end():]
    except (UnicodeError, yaml.YAMLError, RecursionError):
        raise SkillSourceError(_INVALID) from None


def _metadata(raw):
    nodes, _ = _frontmatter(raw)
    fields = {k: v.value for k, v in nodes.items() if isinstance(v, yaml.ScalarNode)}
    name = fields.get("name", "").strip().lower()
    description = " ".join(fields.get("description", "").split())
    _check(_NAME.fullmatch(name) and len(name) <= 64 and not _DEVICE.fullmatch(name), _INVALID)
    _check(0 < len(description) <= 2048 and not any(unicodedata.category(ch) in ("Cc", "Cf", "Cs")
                                                    for ch in description), _INVALID)
    return name, description


def _update(digest, path, data):
    encoded = "/".join(path).encode("utf-8")
    digest.update(len(encoded).to_bytes(4, "big") + encoded)
    digest.update(len(data).to_bytes(8, "big"))
    digest.update(data)


def _screen(data: bytes):
    # 压缩连续空行以限制跨行空白匹配的开销，原始文件字节保持不变。
    text = data.decode("utf-8", errors="ignore")
    text = re.sub(r"\n[\r\n \t]+", "\n", text)
    _check(not _SECRET_VALUE.search(text)
           and not any(pattern.search(text) for _, pattern in _CONTENT_SECRET_RULES),
           "技能包含疑似密钥，请移除后重试。")


def tree_digest(directory: Path) -> str:
    """按相对路径和原始内容复核整个快照，不依赖系统时间戳。"""
    try:
        files = _disk(_local(directory), strict=True)
        _check(("SKILL.md",) in files, _NOT_FOUND)
        _check(len(files) <= _FILES, _LIMIT)
        digest = hashlib.sha256()
        total = 0
        for path, item in sorted(files.items()):
            data = _read(item)
            total += len(data)
            _check(total <= _BATCH, _LIMIT)
            _update(digest, path, data)
        return digest.hexdigest()
    except SkillSourceError:
        raise
    except (OSError, ValueError):
        raise SkillSourceError("无法复核技能文件，请重新选择来源。") from None


def _copy(files, destination, *, archive=None, remote=None):
    roots = {path[:-1] for path in files if path and path[-1] == "SKILL.md"}
    if remote and remote.blob:
        _check(() in roots, _NOT_FOUND)
    # 只取最外层技能，避免把其自带的示例误列为独立安装项。
    selected = sorted(r for r in roots if not any(r[:i] in roots for i in range(len(r))))
    single = bool(remote and remote.skill)
    _check(len(selected) <= (500 if single else _SKILLS), _LIMIT)
    groups = {root: [] for root in selected}
    for path, item in sorted(files.items()):
        for i in range(len(path) - 1, -1, -1):
            if path[:i] in roots:
                if path[:i] in groups:
                    groups[path[:i]].append((path[i:], item))
                break
    candidates, names = [], set()
    total = count = metadata_size = 0
    for root, entries in groups.items():
        meta = files[root + ("SKILL.md",)]
        length = meta.file_size if archive else meta[1].st_size
        metadata_size += length
        _check(metadata_size <= _BATCH and length <= _MIB, _LIMIT)
        raw = _read(meta, archive)
        try:
            name, description = _metadata(raw)
        except SkillSourceError:
            # 目录站链接只需要一个具名技能，其他草稿的元数据不参与安装。
            if single:
                continue
            raise
        if single and remote.skill != name:
            continue
        _check(name not in names, "来源中有同名技能，请改用具体的技能目录链接。")
        names.add(name)
        directory = destination / name
        directory.mkdir()
        digest = hashlib.sha256()
        size = 0
        for path, item in entries:
            data = raw if path == ("SKILL.md",) else _read(item, archive)
            size += len(data)
            total += len(data)
            count += 1
            _check(total <= _BATCH and count <= _FILES, _LIMIT)
            _screen(data)
            target = directory.joinpath(*path)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as out:
                out.write(data)
            _update(digest, path, data)
        candidates.append(SkillCandidate(directory, name, description, digest.hexdigest(), len(entries), size))
    _check(candidates, _NOT_FOUND)
    return candidates


def prepare_skills(source: str | Path, workspace: Path) -> list[SkillCandidate]:
    """每次预览只创建一批独立快照，失败时仅清理本次新建的临时目录。"""
    destination = None
    try:
        source_label(source)
        if isinstance(source, Path):
            source = _local(source)
            _check(not workspace.absolute().is_relative_to(source), "预览目录不能位于技能来源内。")
        root = _local(workspace, create=True)
        destination = Path(tempfile.mkdtemp(prefix="preview-", dir=root))
        if isinstance(source, Path):
            result = _copy(_disk(source), destination)
        else:
            remote = _remote(source)
            with zipfile.ZipFile(io.BytesIO(_download(remote))) as archive:
                result = _copy(_archive(archive, remote), destination, archive=archive, remote=remote)
        destination = None
        return result
    except SkillSourceError:
        raise
    except httpx.HTTPError:
        raise SkillSourceError("无法连接公开仓库，请检查网络后重试。") from None
    except Exception:
        raise SkillSourceError("无法读取技能来源，请检查文件、压缩包或访问权限。") from None
    finally:
        if destination is not None:
            shutil.rmtree(destination, ignore_errors=True)
