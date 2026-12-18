"""Milestone 5 测试：本地受控 REST API（FastAPI `/api/v1`，规范第 13 节）。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.auth import validate_bind_host
from app.api.server import create_app
from app.core.container import MemoryOSRuntime
from app.core.exceptions import SecurityPolicyError
from app.core.job_manager import JobStatus

TEST_API_TOKEN = "pmos_test_" "local_secret_token_987654321"


def _auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TEST_API_TOKEN}"}


def test_bind_host_security_restriction() -> None:
    """默认仅允许回环地址，严禁无授权绑定 0.0.0.0 或外网地址。"""
    assert validate_bind_host("127.0.0.1") == "127.0.0.1"
    assert validate_bind_host("localhost") == "localhost"
    assert validate_bind_host("::1") == "::1"

    with pytest.raises(SecurityPolicyError):
        validate_bind_host("0.0.0.0")
    with pytest.raises(SecurityPolicyError):
        validate_bind_host("192.168.1.20")


def test_api_authentication_and_health(runtime: MemoryOSRuntime) -> None:
    """验证 /health 最小暴露、未鉴权拒绝 401、Bearer 与 X-API-Key 鉴权通过。"""
    app = create_app(runtime, api_token=TEST_API_TOKEN, require_auth=True)
    client = TestClient(app)

    # /health 放行且不泄露敏感信息
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert "token" not in str(body).lower()

    # 未携带 Token 被拒 401
    assert client.get("/api/v1/projects").status_code == 401
    # 错误 Token 被拒 401
    assert client.get("/api/v1/projects", headers={"Authorization": "Bearer wrong"}).status_code == 401

    # 正确 Bearer Token 通过
    assert client.get("/api/v1/projects", headers=_auth_headers()).status_code == 200
    # 正确 X-API-Key 通过
    assert client.get("/api/v1/projects", headers={"X-API-Key": TEST_API_TOKEN}).status_code == 200


def test_api_projects_assets_validation_search_and_security_block(
    runtime: MemoryOSRuntime, sample_workspace: dict[str, Path]
) -> None:
    """验证项目、资产导入、敏感拦截、元数据更新、版本验证与检索完整 REST 链路。"""
    app = create_app(runtime, api_token=TEST_API_TOKEN, require_auth=True)
    client = TestClient(app)
    headers = _auth_headers()

    # 1. 创建项目
    proj_resp = client.post(
        "/api/v1/projects",
        headers=headers,
        json={
            "name": "API视觉与工具项目",
            "description": "通过 REST API 管理的测试项目",
            "project_type": "pipeline",
            "tech_stack": ["Python", "FastAPI"],
        },
    )
    assert proj_resp.status_code == 201
    project = proj_resp.json()
    project_id = project["id"]

    assert client.get(f"/api/v1/projects/{project_id}", headers=headers).status_code == 200
    assert client.get("/api/v1/projects", headers=headers).json()["total_count"] == 1

    # 2. 通过文件只读导入资产
    create_file_resp = client.post(
        "/api/v1/assets",
        headers=headers,
        json={
            "project_id": project_id,
            "file_path": str(sample_workspace["reconstruct_script"]),
            "asset_type": "script",
            "description": "3D 角色重建管线脚本",
            "usage_instructions": "python reconstruct_3d_character.py --mesh model.glb",
            "tags": ["3d", "python"],
            "reusability_score": 82.0,
        },
    )
    assert create_file_resp.status_code == 201
    created = create_file_resp.json()
    asset_id = created["asset"]["id"]
    version_id = created["version"]["id"]
    assert created["asset"]["validation_status"] == "unverified"

    # 3. 敏感密钥内容必须被 403 安全策略拦截
    secret_resp = client.post(
        "/api/v1/assets",
        headers=headers,
        json={
            "name": "leaked_env.txt",
            "content": "OPENAI_API_KEY=sk-proj-" "1234567890abcdefghijklmnop",
            "asset_type": "other",
        },
    )
    assert secret_resp.status_code == 403
    assert secret_resp.json()["error"] == "security_policy_blocked"

    # 4. PATCH 元数据与标签
    patch_resp = client.patch(
        f"/api/v1/assets/{asset_id}",
        headers=headers,
        json={
            "description": "已完善的 3D 角色重建核心管线",
            "add_tags": ["verified-candidate"],
        },
    )
    assert patch_resp.status_code == 200
    assert "verified-candidate" in [t["tag"] for t in patch_resp.json()["tags"]]

    # 5. 提交精确版本级验证证据
    val_resp = client.post(
        f"/api/v1/assets/{asset_id}/validate",
        headers=headers,
        json={
            "asset_version_id": version_id,
            "validation_type": "python_test_result",
            "result": "passed",
            "evidence_uri": "file:///logs/pytest_pass.txt",
            "environment": "Windows 11 / Python 3.12",
            "details": "Unit tests passed 10/10",
        },
    )
    assert val_resp.status_code == 201
    assert val_resp.json()["computed_status"] == "verified"

    # 6. 查询资产详情与版本历史
    asset_detail = client.get(f"/api/v1/assets/{asset_id}", headers=headers).json()
    assert asset_detail["validation_status"] == "verified"
    versions = client.get(f"/api/v1/assets/{asset_id}/versions", headers=headers).json()
    assert len(versions["versions"]) == 1

    # 7. POST /api/v1/search 校验返回完整规范字段
    search_resp = client.post(
        "/api/v1/search",
        headers=headers,
        json={"text": "重建核心管线", "validation_status": "verified", "limit": 10},
    )
    assert search_resp.status_code == 200
    sbody = search_resp.json()
    assert sbody["total_count"] == 1
    item = sbody["items"][0]
    assert item["asset_id"] == asset_id
    assert item["validation_status"] == "verified"
    assert item["usage_instructions"].startswith("python reconstruct_3d_character.py")


def test_api_async_scan_jobs_sync_and_system_endpoints(
    runtime: MemoryOSRuntime, sample_workspace: dict[str, Path]
) -> None:
    """验证异步目录扫描返回 202 + job_id、Notion 同步状态与系统状态/费用接口。"""
    src = runtime.sources.register_directory(sample_workspace["root"])
    app = create_app(runtime, api_token=TEST_API_TOKEN, require_auth=True)
    client = TestClient(app)
    headers = _auth_headers()

    # 1. 异步扫描立即返回 202 与 job_id
    scan_resp = client.post(
        "/api/v1/sources/scan",
        headers=headers,
        json={"source_id": src.id, "incremental": False, "idempotency_key": "api-scan-1"},
    )
    assert scan_resp.status_code == 202
    job_id = scan_resp.json()["job_id"]

    # 同步触发执行并经由 /jobs/{id} 查询完成态
    runtime.jobs.run_job_now(job_id)
    job_detail = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
    assert job_detail.status_code == 200
    assert job_detail.json()["status"] == JobStatus.COMPLETED.value
    assert job_detail.json()["result"]["total_candidates"] >= 3

    # 未注册的随机 source_id 必须拒绝 404
    bad_scan = client.post(
        "/api/v1/sources/scan",
        headers=headers,
        json={"source_id": "non-existent-source-id"},
    )
    assert bad_scan.status_code == 404

    # 2. Notion 同步任务与状态接口
    notion_resp = client.post("/api/v1/sync/notion", headers=headers, json={"full_sync": False})
    assert notion_resp.status_code == 202
    sync_status = client.get("/api/v1/sync/status", headers=headers)
    assert sync_status.status_code == 200
    assert sync_status.json()["notion_credential_configured"] is False

    # 3. 系统状态与费用接口绝不泄露完整 API Token
    runtime.credentials.set_credential("openai", "sk-proj-" "supersecret999999999999999")
    sys_status = client.get("/api/v1/system/status", headers=headers)
    assert sys_status.status_code == 200
    status_text = sys_status.text
    assert "sk-proj-" "supersecret999999999999999" not in status_text
    assert TEST_API_TOKEN not in status_text
    assert sys_status.json()["credentials_status"]["openai"]["configured"] is True

    usage = client.get("/api/v1/system/usage", headers=headers)
    assert usage.status_code == 200
    assert usage.json()["monthly_limit_usd"] == 10.0
