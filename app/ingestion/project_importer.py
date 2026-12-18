"""历史项目一键只读导入与架构摘要分析器（HistoricalProjectImporter，L1 数据采集层）。

严格只读扫描指定历史项目目录：
- 自动遵守 ExclusionEngine 排除噪声目录（node_modules/.venv/.git 等）与敏感文件（.env/私钥）。
- 自动识别技术栈、关键文档（README/ARCHITECTURE/PROJECT_REPORT）、目录结构与规模指标。
- 幂等创建或更新 SQLite 中的 Project 记录，并输出结构化项目汇总文档供 LLM Wiki 与 03-Projects/ 沉淀。
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.exceptions import EntityNotFoundError
from app.core.models import Project, ProjectOrigin
from app.core.project_manager import ProjectManager
from app.discovery.exclusions import ExclusionEngine
from app.ingestion.document_parser import ParsedDocument
from app.security.screening import SensitiveContentScreener

_EXT_TECH_MAP: dict[str, str] = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "React/TypeScript",
    ".js": "JavaScript",
    ".vue": "Vue",
    ".rs": "Rust",
    ".go": "Go",
    ".java": "Java",
    ".cs": "C#",
    ".cpp": "C++",
    ".sql": "SQL",
    ".html": "HTML",
    ".css": "CSS",
    ".ps1": "PowerShell",
}


class HistoricalProjectImportResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    project: Project
    created_new: bool
    files_scanned: int
    detected_tech_stack: list[str] = Field(default_factory=list)
    summary_document: ParsedDocument


class HistoricalProjectImporter:
    """将已有历史工程目录以只读方式分析并导入 Project Memory OS。"""

    def __init__(
        self,
        projects: ProjectManager,
        exclusions: ExclusionEngine,
        screener: SensitiveContentScreener,
    ) -> None:
        self._projects = projects
        self._exclusions = exclusions
        self._screener = screener

    def import_project_directory(
        self,
        directory: Path | str,
        *,
        project_name: str | None = None,
        actor: str = "system",
        max_files: int = 1500,
    ) -> HistoricalProjectImportResult:
        root = Path(directory).expanduser().resolve()
        if not root.is_dir():
            raise EntityNotFoundError(f"历史项目目录不存在: {root}")

        resolved_name = (project_name or root.name).strip()
        ext_counts: Counter[str] = Counter()
        tech_set: set[str] = set()
        key_docs: list[tuple[str, str]] = []
        top_entries: list[str] = []
        scanned = 0

        for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if child.is_dir() and self._exclusions.check_directory(child).excluded:
                continue
            top_entries.append(f"{child.name}/" if child.is_dir() else child.name)

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [
                d
                for d in dirnames
                if not self._exclusions.check_directory(Path(dirpath) / d).excluded
            ]
            for fname in filenames:
                if scanned >= max_files:
                    break
                fpath = Path(dirpath) / fname
                rel = fpath.relative_to(root).as_posix()
                if self._exclusions.check_file(fpath).excluded:
                    continue
                scanned += 1
                ext = fpath.suffix.lower()
                if ext:
                    ext_counts[ext] += 1
                if ext in _EXT_TECH_MAP:
                    tech_set.add(_EXT_TECH_MAP[ext])

                low = fname.lower()
                if low == "pyproject.toml":
                    tech_set.add("Python")
                elif low == "package.json":
                    tech_set.add("Node.js")
                    try:
                        pkg = json.loads(fpath.read_text(encoding="utf-8", errors="ignore"))
                        deps = set((pkg.get("dependencies") or {}).keys()) | set(
                            (pkg.get("devDependencies") or {}).keys()
                        )
                        for marker, label in (
                            ("react", "React"),
                            ("next", "Next.js"),
                            ("vue", "Vue"),
                            ("vite", "Vite"),
                            ("three", "Three.js"),
                            ("tailwindcss", "TailwindCSS"),
                        ):
                            if marker in deps:
                                tech_set.add(label)
                    except Exception:
                        pass
                elif low == "dockerfile":
                    tech_set.add("Docker")

                if low in {"readme.md", "architecture.md", "project_report.md", "design.md"} and len(key_docs) < 4:
                    screen = self._screener.screen_file(fpath)
                    if not screen.is_blocked:
                        excerpt = fpath.read_text(encoding="utf-8", errors="replace")[:4000]
                        key_docs.append((rel, excerpt))

        tech_stack = sorted(tech_set)[:12]
        readme_desc = ""
        if key_docs:
            for line in key_docs[0][1].splitlines():
                s = line.strip().lstrip("#").strip()
                if len(s) >= 8:
                    readme_desc = s[:240]
                    break
        description = readme_desc or f"从历史目录 {root} 导入的工程项目（共扫描 {scanned} 个文件）"

        existing = self._projects.get_project_by_name(resolved_name)
        created_new = existing is None
        if existing is None:
            project = self._projects.create_project(
                name=resolved_name,
                description=description,
                project_type=(tech_stack[0].lower() if tech_stack else "general"),
                tech_stack=tech_stack,
                origin=ProjectOrigin.LOCAL,
                actor=actor,
            )
        else:
            merged_stack = list(dict.fromkeys([*existing.tech_stack, *tech_stack]))
            project = self._projects.update_project(
                existing.id,
                description=existing.description or description,
                tech_stack=merged_stack,
                actor=actor,
            )

        lines = [
            f"# 历史项目导入报告：{project.name}",
            "",
            f"- 原始路径：`{root}`",
            f"- 扫描文件数：{scanned}",
            f"- 识别技术栈：{', '.join(tech_stack) or '未识别'}",
            f"- 顶层结构：{', '.join(top_entries[:25])}",
            f"- 主要文件分布：{', '.join(f'{k}({v})' for k, v in ext_counts.most_common(10))}",
            "",
        ]
        for rel, excerpt in key_docs:
            lines.append(f"## 核心文档摘录：{rel}")
            lines.append(excerpt)
            lines.append("")

        summary_text = "\n".join(lines).strip()
        summary_doc = ParsedDocument(
            title=f"历史项目分析 — {project.name}",
            text=summary_text,
            source_type="project",
            mime_type="text/markdown",
            origin_uri=str(root),
            content_hash=hashlib.sha256(summary_text.encode("utf-8")).hexdigest(),
            metadata={
                "project_id": project.id,
                "files_scanned": scanned,
                "tech_stack": tech_stack,
                "top_entries": top_entries[:25],
            },
        )
        return HistoricalProjectImportResult(
            project=project,
            created_new=created_new,
            files_scanned=scanned,
            detected_tech_stack=tech_stack,
            summary_document=summary_doc,
        )
