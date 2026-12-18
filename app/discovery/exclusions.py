"""安全与噪声排除规则引擎（Exclusion Engine）。

在读取任何文件内容之前强制评估目录名、文件名通配模式与路径片段，
确保系统目录、依赖缓存、浏览器配置、密钥与个人敏感文件永不被读取或上传。
"""

from __future__ import annotations

import fnmatch
import os
from dataclasses import dataclass
from pathlib import Path

from app.core.config import ExclusionsConfig


@dataclass(frozen=True)
class ExclusionDecision:
    excluded: bool
    reason: str = ""


class ExclusionEngine:
    """基于 config/exclusions.yaml 的可配置安全过滤引擎。"""

    def __init__(self, config: ExclusionsConfig) -> None:
        self._dir_names: set[str] = {d.strip().lower() for d in config.excluded_directory_names if d.strip()}
        self._file_patterns: list[str] = [p.strip().lower() for p in config.excluded_file_patterns if p.strip()]
        self._path_fragments: list[str] = [
            f.strip().lower().replace("/", "\\") for f in config.excluded_path_fragments if f.strip()
        ]

    def add_directory_exclusion(self, dir_name: str) -> None:
        cleaned = dir_name.strip().lower()
        if cleaned:
            self._dir_names.add(cleaned)

    def add_file_pattern(self, pattern: str) -> None:
        cleaned = pattern.strip().lower()
        if cleaned and cleaned not in self._file_patterns:
            self._file_patterns.append(cleaned)

    def add_path_fragment(self, fragment: str) -> None:
        cleaned = fragment.strip().lower().replace("/", "\\")
        if cleaned and cleaned not in self._path_fragments:
            self._path_fragments.append(cleaned)

    @property
    def excluded_directory_names(self) -> frozenset[str]:
        return frozenset(self._dir_names)

    @property
    def excluded_file_patterns(self) -> tuple[str, ...]:
        return tuple(self._file_patterns)

    @property
    def excluded_path_fragments(self) -> tuple[str, ...]:
        return tuple(self._path_fragments)

    def check_directory(self, path: Path | str) -> ExclusionDecision:
        p = Path(path)
        name_low = p.name.lower()
        if name_low in self._dir_names:
            return ExclusionDecision(True, f"excluded_dir_name:{p.name}")

        norm = str(p).lower().replace("/", "\\")
        norm_with_sep = norm if norm.endswith("\\") else norm + "\\"
        for frag in self._path_fragments:
            if frag in norm_with_sep:
                return ExclusionDecision(True, f"excluded_path_fragment:{frag}")

        # 防止软链接/目录联接逃逸至未授权路径
        try:
            if p.is_symlink() or (os.name == "nt" and p.exists() and bool(os.lstat(p).st_file_attributes & 0x400)):
                return ExclusionDecision(True, "excluded_symlink_or_junction")
        except OSError:
            pass

        return ExclusionDecision(False)

    def check_file(self, path: Path | str) -> ExclusionDecision:
        p = Path(path)
        norm = str(p).lower().replace("/", "\\")

        # 检查任一祖先目录名是否命中排除列表
        for part in p.parent.parts:
            if part.lower() in self._dir_names:
                return ExclusionDecision(True, f"excluded_ancestor_dir:{part}")

        for frag in self._path_fragments:
            if frag in norm:
                return ExclusionDecision(True, f"excluded_path_fragment:{frag}")

        name_low = p.name.lower()
        for pattern in self._file_patterns:
            if fnmatch.fnmatch(name_low, pattern):
                return ExclusionDecision(True, f"excluded_file_pattern:{pattern}")

        return ExclusionDecision(False)

    def check_path(self, path: Path | str, *, is_dir: bool | None = None) -> ExclusionDecision:
        p = Path(path)
        treat_as_dir = p.is_dir() if is_dir is None else is_dir
        if treat_as_dir:
            return self.check_directory(p)
        return self.check_file(p)
