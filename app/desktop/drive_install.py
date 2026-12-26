"""只准备经过双重校验的网盘程序。此模块不读取账户，不启动授权或传输。"""

from __future__ import annotations

import hashlib
import os
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
from zipfile import BadZipFile, ZipFile

import httpx

from app.backup import google_drive
from app.backup.google_drive import DriveError

# 与 scripts/install_google_drive.ps1 使用同一份固定版本、安装包和程序摘要。
_BUNDLE = f"rclone-{google_drive._VERSION}-windows-amd64"
_URL = f"https://downloads.rclone.org/{google_drive._VERSION}/{_BUNDLE}.zip"
_ARCHIVE_SHA256 = "dd427474e0cdb8bf1461c742340c893f153ec7bede92e5c1c80659248ec1dfa8"
_BLOCK = 256 * 1024
_MAX_ZIP = 64 * 1024 * 1024
_MAX_EXE = 160 * 1024 * 1024


def _check(cancel: Event) -> None:
    if cancel.is_set():
        raise DriveError("已取消安装网盘组件")


def _download(cancel: Event):
    # 固定站点、禁止重定向，按网络原始分块读取，便于及时响应锁定和取消。
    _check(cancel)
    deadline = monotonic() + 180
    with httpx.stream("GET", _URL, headers={"Accept-Encoding": "identity"},
                      follow_redirects=False, timeout=8.0) as response:
        response.raise_for_status()
        for block in response.iter_raw():
            _check(cancel)
            if monotonic() > deadline:
                raise DriveError("网盘组件下载超时，请检查网络后重试")
            yield block


def _stage(path: Path, blocks, limit: int, expected: str, cancel: Event) -> None:
    size = 0
    with path.open("xb") as output:
        for block in blocks:
            _check(cancel)
            size += len(block)
            if size > limit:
                raise DriveError("网盘组件大小异常，请稍后重试")
            output.write(block)
    _check(cancel)
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != expected:
            raise DriveError("网盘组件校验失败，请检查网络后重试")


def install_component(cancel: Event, *, archive_path: Path | None = None) -> None:
    """在后台线程中安装或修复组件。离线包只能由本机代码指定，不接收网页路径。"""
    _check(cancel)
    target = google_drive._executable()
    try:
        if target.is_file():
            try:
                google_drive._verified_executable()
                return
            except DriveError:
                pass
        _check(cancel)
        target.parent.mkdir(parents=True, exist_ok=True)
        # 临时文件与最终文件在同一卷。仅在两个摘要均匹配后才一次性替换程序。
        with TemporaryDirectory(prefix=".pmos-install-", dir=target.parent) as temp:
            archive, program = Path(temp) / "package.zip", Path(temp) / "rclone.exe"
            if archive_path is None:
                with closing(_download(cancel)) as blocks:
                    _stage(archive, blocks, _MAX_ZIP, _ARCHIVE_SHA256, cancel)
            else:
                with archive_path.open("rb") as source:
                    _stage(archive, iter(lambda: source.read(_BLOCK), b""), _MAX_ZIP, _ARCHIVE_SHA256, cancel)
            _check(cancel)
            with ZipFile(archive) as package, package.open(f"{_BUNDLE}/rclone.exe") as source:
                _stage(program, iter(lambda: source.read(_BLOCK), b""), _MAX_EXE, google_drive._EXE_SHA256, cancel)
            _check(cancel)
            os.replace(program, target)
        google_drive._verified_executable()
    except httpx.HTTPError:
        raise DriveError("网盘组件下载失败，请检查网络后重试") from None
    except (BadZipFile, KeyError):
        raise DriveError("网盘安装包内容异常，请重新安装") from None
    except OSError:
        raise DriveError("无法写入网盘组件，请检查可用空间和安装目录权限后重试") from None
