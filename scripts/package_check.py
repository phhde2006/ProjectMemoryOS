"""检查发行目录边界与默认模板，生成全新便携 ZIP 并逐文件核验。"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROGRAMS = {"ProjectMemoryOS.exe", "ProjectMemoryOS.Desktop.exe", "pmos.exe"}
TOP = PROGRAMS | {"LICENSE", "THIRD_PARTY_NOTICES.txt", "_internal"}
TEMPLATES = {
    "settings.yaml", "sources.yaml", "ai_routing.yaml", "policies.yaml", "exclusions.yaml",
    "mcp_examples/antigravity_mcp.json", "mcp_examples/codex_mcp.toml",
    "mcp_examples/gemini_mcp.json", "mcp_examples/opencode_mcp.json",
}
BLOCKED = re.compile(
    r"(^|/)(data|backups?|logs|vault|\.git|\.venv|\.env[^/]*|desktop_[^/]*\.json|"
    r"local_override\.yaml|direct_url\.json|rclone\.conf|credentials?\.json)(/|$)"
    r"|\.(db(-shm|-wal|-journal)?|sqlite[^/]*|jsonl|log|env|enc|key|priv|p12|pfx|pem|dpapi\.json)$", re.I,
)
SENSITIVE = re.compile(
    rb"(?i)(?:[a-z]:[\\/]+users[\\/]+[^\\/\s]+[\\/]|/home/[^/\s]+/|"
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{24,}|"
    rb"github_pat_\w{30,}|sk-(?:proj-|ant-)?[\w-]{24,}|AIza[\w-]{35})"
)


def check_bundle(bundle: Path, root: Path = ROOT) -> list[Path]:
    if {p.name for p in bundle.iterdir()} != TOP:
        raise ValueError("程序目录不完整或包含额外文件，请从干净的构建目录重新打包")
    items = []
    for p in sorted(bundle.rglob("*")):
        rel = p.relative_to(bundle).as_posix()
        if p.is_symlink() or not p.resolve().is_relative_to(bundle.resolve()):
            raise ValueError(f"包内不允许链接或越界路径 {rel}")
        if rel == "_internal/certifi/cacert.pem":
            if b"PRIVATE KEY" in p.read_bytes():
                raise ValueError("证书文件包含私钥")
        elif BLOCKED.search(rel):
            raise ValueError(f"禁止发布运行数据或本机配置 {rel}")
        if not p.is_file():
            continue
        if rel.startswith(("_internal/config/", "_internal/app/", "_internal/migrations/")):
            original = root / rel.removeprefix("_internal/")
            if not original.is_file() or not original.resolve().is_relative_to(root.resolve()):
                raise ValueError(f"额外资源或模板 {rel}")
            raw = p.read_bytes()
            if raw != original.read_bytes() or SENSITIVE.search(raw):
                raise ValueError(f"资源不一致或存在敏感内容 {rel}")
        items.append(p)
    internal = bundle / "_internal"
    paths = {p.relative_to(internal / "config").as_posix() for p in (internal / "config").rglob("*") if p.is_file()}
    if paths != TEMPLATES:
        raise ValueError("内置配置必须与允许发布的默认模板清单一致")
    for name in ("app/desktop/resources/workbench.rcc", "PySide6/QtWebEngineProcess.exe", "PySide6/Qt6WebEngineCore.dll"):
        if not (internal / name).is_file():
            raise ValueError(f"缺少工作台资源 {name}")
    if not any((internal / "migrations").glob("*.sql")):
        raise ValueError("缺少数据库迁移")
    return items


def make_portable(bundle: Path, output: Path) -> None:
    files = check_bundle(bundle)
    prefix = output.stem + "/"
    guide = (
        "请先完整解压到有写入权限的独立目录，再双击 ProjectMemoryOS.exe。\n"
        "请保留 PORTABLE_MODE、桌面宿主、pmos.exe 和 _internal 目录。\n"
        "默认配置、资料与日志保存在此目录，备份位置请在应用中核对。\n"
        "本机凭据和加密密钥受 Windows 用户身份保护。更换设备前请按恢复指南单独保存恢复密钥。\n"
        "升级时先备份，再解压到新目录。请勿将已运行过的整个目录分享给他人。\n"
        "https://github.com/phhde2006/ProjectMemoryOS/blob/main/docs/RECOVERY_GUIDE.md\n"
    )
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in files:
            z.write(p, prefix + p.relative_to(bundle).as_posix())
        z.writestr(prefix + "PORTABLE_MODE", b"portable\n")
        z.writestr(prefix + "便携版使用说明.txt", guide.encode("utf-8-sig"))
    with zipfile.ZipFile(output) as z:
        if len(z.infolist()) != len(files) + 2 or z.read(prefix + "PORTABLE_MODE") != b"portable\n":
            raise ValueError("便携包目录校验失败")
        for p in files:
            with z.open(prefix + p.relative_to(bundle).as_posix()) as packed, p.open("rb") as original:
                if hashlib.file_digest(packed, "sha256").digest() != hashlib.file_digest(original, "sha256").digest():
                    raise ValueError(f"便携包文件校验失败 {p.name}")
    print(f"便携包已核对 {len(files)} 个文件和独立的便携标记。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("bundle", type=Path)
    parser.add_argument("output", type=Path)
    options = parser.parse_args()
    make_portable(options.bundle, options.output)
