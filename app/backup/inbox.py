"""只读采集收件箱，清单中的相对路径只写入加密包。"""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
from pathlib import Path, PureWindowsPath

from app.core.exceptions import IntegrityError, SecurityPolicyError, ValidationError

INBOX_PREFIX = "vault/00-Inbox/"
_PRIVATE = (".pem", ".key", ".pfx", ".p12", ".dpapi", ".dpapi.json", ".tmp", ".part", ".pmosbak.enc")


def check_name(value: str) -> str:
    """Windows 上也必须是唯一可表示的相对路径，禁止设备名、数据流和反斜杠。"""
    if not value or any(ord(c) < 32 or c in '\\:*?"<>|' for c in value):
        raise IntegrityError("归档路径无效")
    if any(
        not p or p in {".", ".."} or p.endswith((" ", ".")) or PureWindowsPath(p).is_reserved()
        for p in value.split("/")
    ):
        raise IntegrityError("归档路径无效或存在路径穿越")
    return value


def _link(st: os.stat_result) -> bool:
    return stat.S_ISLNK(st.st_mode) or bool(
        getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _identity(st: os.stat_result) -> tuple:
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_nlink


def _excluded(name: str) -> bool:
    return name.startswith((".", "~$")) or name.lower().endswith(_PRIVATE)


def collect(root: Path, staging: Path, chunk_size: int) -> tuple[list[dict], int]:
    """只从原稿读取一次。暂存文件使用顺序号，打包与校验针对同一份快照。"""
    entries: list[dict] = []
    skipped = 0

    def visit(directory: Path):
        nonlocal skipped
        for src in sorted(directory.iterdir()):
            before = src.lstat()
            if _excluded(src.name) or _link(before) or not src.resolve().is_relative_to(root):
                skipped += 1
                continue
            if stat.S_ISDIR(before.st_mode):
                visit(src)
                continue
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                skipped += 1
                continue
            name = check_name(INBOX_PREFIX + src.relative_to(root).as_posix())
            dest = staging / f"inbox-{len(entries)}"
            digest = hashlib.sha256()
            with src.open("rb") as original, dest.open("xb") as copy:
                if _identity(os.fstat(original.fileno())) != _identity(before):
                    raise IntegrityError("收件箱在备份时发生变化，请重试")
                while block := original.read(chunk_size):
                    digest.update(block)
                    copy.write(block)
                if copy.tell() != before.st_size or _identity(src.lstat()) != _identity(before):
                    raise IntegrityError("原稿正在编辑，请保存后重试")
            entries.append(
                dict(
                    arcname=name,
                    sha256=digest.hexdigest(),
                    size_bytes=before.st_size,
                    source_path=str(dest),
                )
            )

    try:
        try:
            st = root.lstat()
        except FileNotFoundError:
            return [], 0
        if _link(st) or not stat.S_ISDIR(st.st_mode):
            raise SecurityPolicyError("收件箱必须是本地普通目录")
        visit(root)
    except OSError:
        raise IntegrityError("无法完整读取收件箱，请检查原稿的可用性与访问权限") from None
    return entries, skipped


def restore_inbox(extracted: Path, target: Path, active_vault: Path, count: int) -> int:
    """仅向独立的目标数据目录还原，拒绝合并已有目录，即使已允许覆盖数据库。"""
    if not count:
        return 0
    source = extracted / "vault" / "00-Inbox"
    dest = target / "vault" / "00-Inbox"
    if (
        dest.resolve() != dest
        or dest.resolve().is_relative_to(active_vault.resolve())
        or os.path.lexists(dest)
        or (dest.parent.exists() and _link(dest.parent.lstat()))
    ):
        raise ValidationError("请选独立的恢复目录，不可合并或覆盖正在使用的收件箱")
    files = [p for p in source.rglob("*") if p.is_file()]
    if len(files) != count:
        raise IntegrityError("待恢复的原稿数量与校验结果不符")
    dest.mkdir(parents=True, exist_ok=False)
    try:
        for path in files:
            out = dest / path.relative_to(source)
            out.parent.mkdir(parents=True, exist_ok=True)
            with path.open("rb") as src, out.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    except OSError:
        raise IntegrityError("还原收件箱失败，请检查磁盘并更换空目录后重试") from None
    return count
