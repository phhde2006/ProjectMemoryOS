"""本机只读导入。只允许 Qt 文件选择器提供路径，不注册网页路径接口。"""

from __future__ import annotations

import codecs
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
from typing import Callable

from app.core.models import AssetType, SecurityClassification, SourceType, ValidationStatus
from app.workbench.assets import STATIC_SUFFIXES, _open_local, check_original_path
from app.workbench.common import Fault, safe, screen


@dataclass(frozen=True)
class ImportReceipt:
    success: bool
    message: str


class _Stopped(Exception):
    """本人取消、锁屏或工作台关闭。"""


class _Denied(Exception):
    """仅传递本模块自定义的、不含原文和路径的原因。"""


_TYPES = {
    AssetType.IMAGE: {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff", ".avif"},
    AssetType.SVG: {".svg"},
    AssetType.MODEL_3D: {".stl"},
    AssetType.DESIGN_ASSET: {".psd", ".ai", ".eps", ".fig"},
    AssetType.VIDEO: {".webm", ".mov", ".mp4"},
}
_TEXT = frozenset({".svg", ".md", ".txt", ".csv", ".json"})
_MAGIC = {
    ".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF89a", b"GIF87a"), ".bmp": (b"BM",), ".pdf": (b"%PDF-",),
    ".tif": (b"II*\0", b"MM\0*"), ".tiff": (b"II*\0", b"MM\0*"), ".psd": (b"8BPS",),
    ".pptx": (b"PK\x03\x04",), ".docx": (b"PK\x03\x04",), ".xlsx": (b"PK\x03\x04",),
}


def _ensure(active):
    if not active():
        raise _Stopped()


def _verify_text(rt, text):
    if "\x00" in text or not rt.screener.screen_text(text).allow_cloud_sync:
        raise _Denied("文件含受保护内容")
    screen(rt, text)


def _inspect(rt, path: Path, active: Callable[[], bool]):
    """顺序校验快照，不加载整段视频。每次读取前允许取消，写队列内不做文件工作。"""
    _ensure(active)
    suffix = path.suffix.lower()
    if suffix not in STATIC_SUFFIXES:
        raise _Denied("格式不支持")
    check_original_path(rt, path)
    if any(path.is_relative_to(root.resolve()) for root in (
        rt.config.cas_dir, rt.config.database_dir, rt.config.logs_dir, rt.config.backups_dir
    )):
        raise _Denied("不能登记内部存储、备份或日志")
    if safe(rt, path.name) != path.name:
        raise _Denied("文件名含受保护内容")
    initial = rt.screener.screen_file(path)
    if initial.is_blocked or not initial.allow_cloud_sync:
        raise _Denied("文件含受保护内容")
    digest = hashlib.sha256()
    decoder = codecs.getincrementaldecoder("utf-8-sig")() if suffix in _TEXT else None
    tail = ""
    total = 0
    limit = 256 * 1024**2
    with _open_local(path, limit) as handle:
        start = os.fstat(handle.fileno())
        while True:
            _ensure(active)
            data = handle.read(512 * 1024)
            if not data:
                break
            if total == 0:
                if data.startswith((b"MZ", b"\x7fELF", b"#!")):
                    raise _Denied("不能导入可执行内容")
                if suffix in _MAGIC and not data.startswith(_MAGIC[suffix]):
                    raise _Denied("格式不支持，文件内容与扩展名不符")
                if suffix == ".webp" and (data[:4] != b"RIFF" or data[8:12] != b"WEBP"):
                    raise _Denied("格式不支持，文件内容与扩展名不符")
            if decoder is not None:
                text = tail + decoder.decode(data)
                _verify_text(rt, text)
                tail = text[-256:]
            total += len(data)
            if total > limit:
                raise _Denied("文件超过 256 MB 校验上限")
            digest.update(data)
        if decoder is not None:
            _verify_text(rt, tail + decoder.decode(b"", final=True))
        end = os.fstat(handle.fileno())
    if not total:
        raise _Denied("文件为空")
    check_original_path(rt, path)
    after = path.stat()
    if (start.st_mtime_ns != end.st_mtime_ns or start.st_size != total or total != end.st_size
            or not os.path.samestat(end, after) or after.st_mtime_ns != end.st_mtime_ns or after.st_size != total):
        raise _Denied("校验时文件有变化，请重试")
    return digest.hexdigest(), total, next((kind for kind, kinds in _TYPES.items() if suffix in kinds),
                                            AssetType.DOCUMENT)


def import_one(rt, path: Path, active: Callable[[], bool]) -> ImportReceipt:
    """单项失败不影响其余文件。任何错误只显示明确的本机原因，不回传异常正文。"""
    try:
        digest, size, kind = _inspect(rt, path, active)
        _ensure(active)

        def register(conn):
            _ensure(active)
            # 相同原件重复选择或重试，不产生重复记录；其他位置的同名文件各自保留。
            if conn.execute("SELECT 1 FROM assets WHERE source_location=? AND content_hash=?",
                            (str(path), digest)).fetchone():
                return ImportReceipt(True, "已登记，无需重复导入")
            # 复用核心仓储的建档、版本、搜索索引与审计流程，只写引用和校验值。
            rt.assets._persist_new_asset(
                name=path.name, project_id=None, asset_type=kind, source_id=None,
                description="通过桌面端手动只读导入", source_type=SourceType.MANUAL_IMPORT,
                source_location=str(path), storage_location="", version_storage_uri=path.as_uri(),
                content_hash=digest, file_size=size, validation_status=ValidationStatus.UNVERIFIED,
                reusability_score=0.0, user_rating=None, user_attitude_note="",
                security_classification=SecurityClassification.INTERNAL, usage_instructions="",
                tags=None, change_description="首次导入", stored_in_cas=False, cas_deduplicated=False,
                actor="desktop_ui",
            )
            _ensure(active)
            return ImportReceipt(True, "已导入 · 只读引用")

        return rt.db.atomic(register)
    except _Stopped:
        return ImportReceipt(False, "已取消")
    except _Denied as exc:
        reason = str(exc)
    except Fault as exc:
        reason = {410: "文件已被移动或删除", 403: "访问受限或包含敏感内容",
                  413: "文件超过 256 MB 校验上限"}.get(exc.status, "无法安全读取文件")
    except UnicodeDecodeError:
        reason = "文本编码不支持，请选用 UTF-8 文件"
    except FileNotFoundError:
        reason = "文件已被移动或删除"
    except PermissionError:
        reason = "没有读取权限或文件被占用"
    except OSError:
        reason = "文件暂时不可读"
    except Exception:
        reason = "未能保存，请核对文件后重试"
    return ImportReceipt(False, "失败：" + reason)


def import_assets(channel):
    """工作台原生入口，固定使用当前窗口和当前会话，不接受网页传递附加参数。"""
    from app.desktop.asset_import_dialog import show_import_dialog

    show_import_dialog(channel)
