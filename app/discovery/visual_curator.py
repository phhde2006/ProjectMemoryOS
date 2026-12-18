"""个人视觉资产中文策展与归档引擎（Visual Asset Curator）。

核心能力：
- 严格只读地将分散在多个工作目录中的 PPT / 3D / SVG / PNG / HTML / 演示视频
  按符合中国人直觉的中文目录层级与语义化文件名复制到目标归档库（如 D:/VisualAssetLibrary）。
- 基于 SHA-256 自动去重，避免同内容文件在资产库中重复堆积，并记录来源映射。
- 自动为根目录及每个一级中文分类目录生成清晰易读的中文说明文档（Markdown）。
- 可选同步注册为 Project Memory OS 中的项目与资产记录，实现全库中文与英文秒级检索。
"""

from __future__ import annotations

import logging
import os
import shutil
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.asset_manager import AssetManager
from app.core.models import AssetType, ImportMode, ProjectOrigin, SourceType, ValidationStatus
from app.core.project_manager import ProjectManager
from app.storage.hashing import compute_file_sha256


class CuratedAssetSpec(BaseModel):
    """单条待归档视觉资产的中文语义化策展规格。"""

    model_config = ConfigDict(frozen=True)

    source_path: Path
    category_dir: str          # 例如 "01_演示文稿_PPT"
    sub_dir: str               # 例如 "商业与行业汇报"
    chinese_filename: str      # 例如 "TikTokShop_2026上半年增长与经营启示_定稿.pptx"
    project_name: str          # 归属的中文项目名
    asset_type: AssetType
    summary: str               # 一句话中文说明，让人一看就懂
    usage_notes: str = ""      # 打开方式或复用建议
    tags: list[str] = Field(default_factory=list)
    reusability_score: float = 80.0
    validation_status: ValidationStatus = ValidationStatus.VERIFIED
    index_only_reference: bool = False  # 超大文件或工程入口可选择只写清单与入库、不物理复制


@dataclass(frozen=True)
class CuratedRecord:
    spec: CuratedAssetSpec
    target_path: Path | None
    content_hash: str
    file_size: int
    copied: bool
    skipped_duplicate_of: str | None
    asset_id: str | None = None


class CurationReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    target_root: str
    total_specs: int
    copied_count: int
    deduplicated_count: int
    reference_only_count: int
    missing_source_count: int
    total_copied_bytes: int
    category_counts: dict[str, int]
    docs_written: list[str]


def _human_size(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0 or unit == "GB":
            return f"{value:.2f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{num_bytes} B"


def _copy_readonly_atomic(src: Path, dst: Path) -> None:
    """只读复制源文件到目标路径，绝不改动源文件。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and dst.stat().st_size == src.stat().st_size:
        src_hash, _ = compute_file_sha256(src)
        dst_hash, _ = compute_file_sha256(dst)
        if src_hash == dst_hash:
            return
    tmp = dst.parent / f".copy_{uuid.uuid4().hex[:8]}.tmp"
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    except Exception:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise


class VisualAssetCurator:
    """将视觉资产按中文逻辑目录整理、去重、出说明文档并同步接入 Project Memory OS。"""

    def __init__(
        self,
        *,
        projects: ProjectManager | None = None,
        assets: AssetManager | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._projects = projects
        self._assets = assets
        self._logger = logger or logging.getLogger("pmos.curator")

    def curate(
        self,
        target_root: Path | str,
        specs: list[CuratedAssetSpec],
        *,
        category_descriptions: dict[str, str] | None = None,
        extra_notes: list[str] | None = None,
        sync_to_memory_os: bool = True,
        actor: str = "visual_curator",
    ) -> tuple[CurationReport, list[CuratedRecord]]:
        root = Path(target_root).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)

        seen_hashes: dict[str, str] = {}
        records: list[CuratedRecord] = []
        missing_count = 0
        copied_count = 0
        dedup_count = 0
        ref_only_count = 0
        total_copied_bytes = 0
        category_counts: dict[str, int] = defaultdict(int)

        project_id_cache: dict[str, str] = {}
        if sync_to_memory_os and self._projects is not None:
            for existing in self._projects.list_projects(limit=500):
                project_id_cache[existing.name] = existing.id

        for spec in specs:
            src = spec.source_path.expanduser().resolve()
            if not src.exists() or not src.is_file():
                missing_count += 1
                self._logger.warning("策展源文件不存在，已跳过", extra={"source": str(src)})
                continue

            content_hash, file_size = compute_file_sha256(src)
            duplicate_label = seen_hashes.get(content_hash)

            target_path: Path | None = None
            copied = False
            if spec.index_only_reference:
                ref_only_count += 1
            elif duplicate_label is not None:
                dedup_count += 1
            else:
                target_path = root / spec.category_dir / spec.sub_dir / spec.chinese_filename
                _copy_readonly_atomic(src, target_path)
                seen_hashes[content_hash] = str(target_path.relative_to(root))
                copied = True
                copied_count += 1
                total_copied_bytes += file_size
                category_counts[spec.category_dir] += 1

            asset_id: str | None = None
            if sync_to_memory_os and self._projects is not None and self._assets is not None and duplicate_label is None:
                proj_id = project_id_cache.get(spec.project_name)
                if proj_id is None:
                    created_proj = self._projects.create_project(
                        name=spec.project_name,
                        description=f"由个人视觉资产库自动归类整理的专题项目（{spec.category_dir}）",
                        project_type="visual_assets",
                        origin=ProjectOrigin.LOCAL,
                        actor=actor,
                    )
                    proj_id = created_proj.id
                    project_id_cache[spec.project_name] = proj_id

                # 若库中已存在同路径同哈希资产，避免重复入库
                existing_dups = self._assets.find_duplicates_by_hash(content_hash)
                matched_existing = next(
                    (
                        a
                        for a in existing_dups
                        if a.name == spec.chinese_filename and a.project_id == proj_id
                    ),
                    None,
                )
                if matched_existing is not None:
                    asset_id = matched_existing.id
                else:
                    file_to_index = target_path if target_path is not None else src
                    usage_text = spec.usage_notes
                    if target_path is not None:
                        usage_text = (
                            f"{spec.usage_notes} | 归档路径: {target_path} | 原始出处: {src}"
                            if spec.usage_notes
                            else f"归档路径: {target_path} | 原始出处: {src}"
                        )
                    else:
                        usage_text = (
                            f"{spec.usage_notes} | 原始出处: {src}"
                            if spec.usage_notes
                            else f"原始出处: {src}"
                        )
                    imp = self._assets.import_file(
                        file_to_index,
                        name=spec.chinese_filename,
                        project_id=proj_id,
                        asset_type=spec.asset_type,
                        description=spec.summary,
                        source_type=SourceType.LOCAL_DIRECTORY,
                        import_mode=ImportMode.REFERENCE,
                        validation_status=spec.validation_status,
                        reusability_score=spec.reusability_score,
                        usage_instructions=usage_text,
                        tags=[*spec.tags, spec.category_dir, spec.sub_dir],
                        change_description=f"视觉资产库中文规范归档（来源: {src.name}）",
                        actor=actor,
                    )
                    asset_id = imp.asset.id

            records.append(
                CuratedRecord(
                    spec=spec,
                    target_path=target_path,
                    content_hash=content_hash,
                    file_size=file_size,
                    copied=copied,
                    skipped_duplicate_of=duplicate_label,
                    asset_id=asset_id,
                )
            )

        docs_written = self._write_documentation(
            root=root,
            records=records,
            category_descriptions=category_descriptions or {},
            extra_notes=extra_notes or [],
            copied_count=copied_count,
            dedup_count=dedup_count,
            ref_only_count=ref_only_count,
            total_copied_bytes=total_copied_bytes,
        )

        report = CurationReport(
            target_root=str(root),
            total_specs=len(specs),
            copied_count=copied_count,
            deduplicated_count=dedup_count,
            reference_only_count=ref_only_count,
            missing_source_count=missing_count,
            total_copied_bytes=total_copied_bytes,
            category_counts=dict(category_counts),
            docs_written=[str(p) for p in docs_written],
        )
        return report, records

    def _write_documentation(
        self,
        *,
        root: Path,
        records: list[CuratedRecord],
        category_descriptions: dict[str, str],
        extra_notes: list[str],
        copied_count: int,
        dedup_count: int,
        ref_only_count: int,
        total_copied_bytes: int,
    ) -> list[Path]:
        docs: list[Path] = []
        now_str = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
        by_cat: dict[str, list[CuratedRecord]] = defaultdict(list)
        for rec in records:
            by_cat[rec.spec.category_dir].append(rec)

        # 1. 为每个一级中文分类生成专属 说明文档.md
        for cat_dir in sorted(by_cat.keys()):
            cat_path = root / cat_dir
            cat_path.mkdir(parents=True, exist_ok=True)
            cat_records = by_cat[cat_dir]
            kept_records = [r for r in cat_records if r.copied]
            ref_records = [r for r in cat_records if r.spec.index_only_reference]
            dup_records = [r for r in cat_records if r.skipped_duplicate_of is not None]
            cat_bytes = sum(r.file_size for r in kept_records)

            lines: list[str] = [
                f"# {cat_dir} — 分类说明文档",
                "",
                f"> 更新时间：{now_str} | 本类已归档实体文件：**{len(kept_records)} 个**（{_human_size(cat_bytes)}）"
                + (f" | 仅索引超大/工程项：**{len(ref_records)} 个**" if ref_records else "")
                + (f" | 自动去重跳过：**{len(dup_records)} 个**" if dup_records else ""),
                "",
            ]
            if cat_dir in category_descriptions:
                lines.extend([category_descriptions[cat_dir], ""])

            by_sub: dict[str, list[CuratedRecord]] = defaultdict(list)
            for r in cat_records:
                if r.skipped_duplicate_of is None:
                    by_sub[r.spec.sub_dir].append(r)

            for sub_dir in sorted(by_sub.keys()):
                lines.extend(
                    [
                        f"## {sub_dir}",
                        "",
                        "| 中文资产名称（打开即懂） | 简介与用途 | 大小 | SHA-256 前8位 | 原始文件来源 |",
                        "| --- | --- | ---: | :---: | --- |",
                    ]
                )
                for r in sorted(by_sub[sub_dir], key=lambda x: x.spec.chinese_filename):
                    status_prefix = "[仅索引未复制] " if r.spec.index_only_reference else ""
                    desc = r.spec.summary
                    if r.spec.usage_notes:
                        desc += f"（{r.spec.usage_notes}）"
                    lines.append(
                        f"| `{status_prefix}{r.spec.chinese_filename}` | {desc} | "
                        f"{_human_size(r.file_size)} | `{r.content_hash[:8]}` | `{r.spec.source_path}` |"
                    )
                lines.append("")

            if dup_records:
                lines.extend(["## 本类自动去重记录（SHA-256 完全一致，未重复占用空间）", ""])
                for r in dup_records:
                    lines.append(
                        f"- `{r.spec.source_path}` -> 与 `{r.skipped_duplicate_of}` 内容完全一致（`{r.content_hash[:8]}`）"
                    )
                lines.append("")

            doc_file = cat_path / "说明文档.md"
            doc_file.write_text("\n".join(lines), encoding="utf-8")
            docs.append(doc_file)

        # 2. 生成总览说明文档 00_视觉资产总览与使用说明.md
        overview_lines: list[str] = [
            "# 我的个人视觉资产库 — 总览与使用说明",
            "",
            f"> 整理时间：{now_str}  ",
            f"> 资产库根目录：`{root}`  ",
            f"> 整理原则：**原文件零改动（只读复制）· 中文直白命名（看名知意）· SHA-256 自动去重 · 已同步入库 Project Memory OS**",
            "",
            "## 一、核心统计总览",
            "",
            f"- 已归档实体视觉文件：**{copied_count} 个**（合计 **{_human_size(total_copied_bytes)}**）",
            f"- 仅索引登记（大文件/多文件工程原址保留）：**{ref_only_count} 个**",
            f"- SHA-256 自动识别并剔除重复副本：**{dedup_count} 个**",
            "",
            "## 二、目录结构导航（按使用场景与格式分层）",
            "",
            "| 一级目录 | 归档文件数 | 占用空间 | 目录定位与用途 | 详细清单 |",
            "| --- | ---: | ---: | --- | --- |",
        ]

        for cat_dir in sorted(by_cat.keys()):
            kept = [r for r in by_cat[cat_dir] if r.copied]
            cat_bytes = sum(r.file_size for r in kept)
            desc = category_descriptions.get(cat_dir, "专题视觉资产集合")
            overview_lines.append(
                f"| `{cat_dir}/` | {len(kept)} | {_human_size(cat_bytes)} | {desc} | [{cat_dir}/说明文档.md]({cat_dir}/说明文档.md) |"
            )

        overview_lines.extend(
            [
                "",
                "## 三、命名规范（符合中文直觉，看名就知道是啥）",
                "",
                "- **一级目录**：采用 `两位序号_中文用途_格式`（如 `01_演示文稿_PPT`、`02_三维模型与渲染_3D`），在资源管理器中按使用频率自然排序。",
                "- **二级目录**：按**真实作品/项目专题**归组（如 `角色手办_3D模型与渲染`、`传统建筑场景_3D`、`品牌路演海报与视觉物料`），需要找某个作品时一步到位。",
                "- **文件命名**：统一采用 `主题_具体内容_版本或规格.扩展名`（如 `品牌路演_A2主海报_4K无损版.png`、`案例分析_04_演进时间轴.svg`），彻底消除 `ig_041cc1d0...png`、`new-chat-3` 这类看不懂的随机名。",
                "",
                "## 四、专题项目速查表",
                "",
                "| 专题名称 | 涵盖分类 | 资产数量 |",
                "| --- | --- | ---: |",
            ]
        )

        by_project: dict[str, list[CuratedRecord]] = defaultdict(list)
        for r in records:
            if r.skipped_duplicate_of is None:
                by_project[r.spec.project_name].append(r)

        for proj_name, items in sorted(by_project.items(), key=lambda kv: -len(kv[1])):
            cats = "、".join(sorted({i.spec.category_dir for i in items}))
            overview_lines.append(f"| **{proj_name}** | {cats} | {len(items)} |")

        if extra_notes:
            overview_lines.extend(["", "## 五、筛选与排除说明", ""])
            for note in extra_notes:
                overview_lines.append(f"- {note}")

        overview_lines.extend(
            [
                "",
                "## 六、如何配合 Project Memory OS 使用",
                "",
                "- 本资产库中的全部专题与视觉资产已同步登记到 `ProjectMemoryOS` 本地 SQLite + FTS5 索引库中。",
                "- 你可以按**中文关键词**（如 `角色三视图`、`品牌海报`、`矢量模板`、`信息图表`、`算法笔记`）、**标签**或**文件哈希**快速检索任意历史视觉作品并溯源原始工程目录。",
                "- 所有原始项目文件均保持在原位置只读不动，后续若需清理旧工作区空间，可先核对本库与原始路径后再自主决定。",
                "",
            ]
        )

        overview_file = root / "00_视觉资产总览与使用说明.md"
        overview_file.write_text("\n".join(overview_lines), encoding="utf-8")
        docs.insert(0, overview_file)
        return docs
