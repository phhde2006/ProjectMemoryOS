"""Milestone 2 GitHub Mock 选择性分析与个人视觉资产中文策展引擎测试。"""

from __future__ import annotations

import base64
from pathlib import Path

import httpx

from app.core.container import MemoryOSRuntime
from app.core.models import AssetType, SearchQuery
from app.discovery.visual_curator import CuratedAssetSpec
from app.github.client import GitHubDiscoveryService, GitHubVerificationTier


def test_github_selective_analysis_mocked_and_never_auto_verified(
    runtime: MemoryOSRuntime,
) -> None:
    readme_b64 = base64.b64encode(b"# Awesome 3D Tool\nVerified demo readme.").decode("ascii")
    calls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/repos/acme/awesome-3d":
            return httpx.Response(
                200,
                json={
                    "id": 987654321,
                    "full_name": "acme/awesome-3d",
                    "name": "awesome-3d",
                    "owner": {"login": "acme"},
                    "description": "High-star 3D reconstruction repo",
                    "language": "Python",
                    "license": {"spdx_id": "MIT"},
                    "default_branch": "main",
                    "html_url": "https://github.com/acme/awesome-3d",
                    "clone_url": "https://github.com/acme/awesome-3d.git",
                    "private": False,
                    "stargazers_count": 99999,
                    "forks_count": 5000,
                    "topics": ["3d", "blender"],
                    "pushed_at": "2026-12-01T10:00:00Z",
                },
            )
        if request.url.path == "/repos/acme/awesome-3d/readme":
            return httpx.Response(200, json={"content": readme_b64})
        if request.url.path == "/repos/acme/awesome-3d/git/trees/main":
            return httpx.Response(
                200,
                json={
                    "tree": [
                        {"path": "pyproject.toml"},
                        {"path": "Dockerfile"},
                        {"path": "src/main.py"},
                    ]
                },
            )
        if request.url.path == "/repos/acme/awesome-3d/releases/latest":
            return httpx.Response(200, json={"tag_name": "v2.1.0"})
        return httpx.Response(404)

    mock_client = httpx.Client(transport=httpx.MockTransport(_handler))
    try:
        gh = GitHubDiscoveryService(
            runtime.db,
            runtime.sources,
            runtime.audit,
            http_client=mock_client,
        )
        res1 = gh.sync_repository("acme/awesome-3d", analysis_level=2)
        assert res1.skipped_unchanged is False
        assert res1.repo.github_repo_id == 987654321
        # 即使拥有 99999 star，也必须保持 external_reference，绝不自动标为已验证
        assert res1.repo.verification_tier == GitHubVerificationTier.EXTERNAL_REFERENCE
        assert "pyproject.toml" in res1.important_files_detected
        assert "Dockerfile" in res1.important_files_detected
        assert res1.repo.metadata["auto_execution_disabled"] is True

        # 增量同步：pushed_at 与 analysis_level 未变时应直接跳过重复拉取
        calls_before = len(calls)
        res2 = gh.sync_repository("acme/awesome-3d", analysis_level=2)
        assert res2.skipped_unchanged is True
        assert len(calls) == calls_before + 1  # 仅查一次 /repos 校验 pushed_at
    finally:
        mock_client.close()


def test_visual_curator_organizes_deduplicates_writes_docs_and_indexes(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    src_dir = tmp_path / "raw_work"
    src_dir.mkdir()
    ppt = src_dir / "report_v1.pptx"
    ppt.write_bytes(b"PPTX-BINARY-DEMO")
    poster = src_dir / "hero_4k.png"
    poster.write_bytes(b"PNG-HERO-IMAGE")
    poster_dup = src_dir / "ig_random_dup.png"
    poster_dup.write_bytes(b"PNG-HERO-IMAGE")

    target_lib = tmp_path / "visual_asset_library"
    specs = [
        CuratedAssetSpec(
            source_path=ppt,
            category_dir="01_演示文稿_PPT",
            sub_dir="学术汇报",
            chinese_filename="KNN算法组会汇报_定稿.pptx",
            project_name="KNN算法组会汇报",
            asset_type=AssetType.DOCUMENT,
            summary="KNN 算法组会汇报可编辑演示文稿",
            usage_notes="PowerPoint / WPS 直接打开编辑",
            tags=["PPT", "KNN"],
        ),
        CuratedAssetSpec(
            source_path=poster,
            category_dir="04_海报插画与角色立绘_PNG",
            sub_dir="品牌海报",
            chinese_filename="品牌路演_A2主海报_4K无损版.png",
            project_name="品牌视觉专题",
            asset_type=AssetType.IMAGE,
            summary="品牌路演 4K 高清主海报",
            tags=["海报", "路演"],
        ),
        CuratedAssetSpec(
            source_path=poster_dup,
            category_dir="04_海报插画与角色立绘_PNG",
            sub_dir="品牌海报",
            chinese_filename="品牌路演_重复副本.png",
            project_name="品牌视觉专题",
            asset_type=AssetType.IMAGE,
            summary="内容相同的重复文件，应自动去重跳过",
            tags=["海报"],
        ),
    ]

    report, _ = runtime.curator.curate(
        target_lib,
        specs,
        category_descriptions={
            "01_演示文稿_PPT": "全部可编辑演示文稿",
            "04_海报插画与角色立绘_PNG": "海报、插画与高清图片素材",
        },
        sync_to_memory_os=True,
    )

    assert report.copied_count == 2
    assert report.deduplicated_count == 1
    assert (target_lib / "00_视觉资产总览与使用说明.md").is_file()
    assert (target_lib / "01_演示文稿_PPT" / "说明文档.md").is_file()
    assert (target_lib / "04_海报插画与角色立绘_PNG" / "说明文档.md").is_file()
    assert (target_lib / "01_演示文稿_PPT" / "学术汇报" / "KNN算法组会汇报_定稿.pptx").is_file()
    assert not (target_lib / "04_海报插画与角色立绘_PNG" / "品牌海报" / "品牌路演_重复副本.png").exists()

    # 验证已同步接入 Project Memory OS，可用中文关键词直接召回
    res = runtime.search.search(SearchQuery(text="路演"))
    assert res.total_count == 1
    assert res.items[0].asset_name == "品牌路演_A2主海报_4K无损版.png"
    # 原始文件仍保持完好无损
    assert ppt.read_bytes() == b"PPTX-BINARY-DEMO"
