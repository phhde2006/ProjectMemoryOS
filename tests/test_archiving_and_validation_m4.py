"""Milestone 4 受控自动归档、版本级验证证据隔离、敏感拦截与知识库测试。"""

from __future__ import annotations

from pathlib import Path

from app.classification.pipeline import AdmissionOutcome, ValidationEvidenceInput
from app.classification.validation_manager import ValidationEvidenceType, ValidationOutcome
from app.core.container import MemoryOSRuntime
from app.core.models import SecurityClassification, ValidationStatus
from app.discovery.candidate_queue import CandidateStatus


def test_admission_pipeline_policy_decisions(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    project = runtime.projects.create_project(name="M4PolicyProject")
    ws = tmp_path / "m4_files"
    ws.mkdir()

    # 1. 高价值 + 通过验证证据 -> 自动归档至 CAS 并标为 verified
    good_script = ws / "reusable_pipeline.py"
    good_script.write_text(
        '"""Reusable 3D mesh cleanup pipeline."""\n'
        "def clean_mesh(path: str) -> bool:\n"
        "    # Clean degenerate vertices and recompute normals\n"
        "    lines = [path] * 10\n"
        "    return bool(lines)\n"
        "\n"
        "class MeshCleaner:\n"
        "    def run(self) -> str:\n"
        "        return 'ok'\n",
        encoding="utf-8",
    )
    res_verified = runtime.admission.admit_file(
        good_script,
        project_id=project.id,
        description="Production 3D mesh cleanup script",
        usage_instructions="python reusable_pipeline.py --in mesh.obj",
        validation_evidences=[
            ValidationEvidenceInput(
                validation_type=ValidationEvidenceType.PYTHON_TEST_RESULT,
                result=ValidationOutcome.PASSED,
                environment="Windows 11 / Python 3.12",
                details="pytest 12/12 passed",
            )
        ],
    )
    assert res_verified.outcome == AdmissionOutcome.AUTO_ARCHIVED_VERIFIED
    assert res_verified.asset is not None
    assert res_verified.asset.validation_status == ValidationStatus.VERIFIED
    assert res_verified.asset.storage_location.startswith("cas://sha256/")
    assert len(res_verified.validation_records) == 1
    assert res_verified.validation_records[0].asset_version_id == res_verified.version.id
    assert res_verified.stages_completed == [
        "DISCOVERED",
        "SECURITY_CHECK",
        "DEDUPLICATION",
        "CONTENT_ANALYSIS",
        "VALUE_EVALUATION",
        "ARCHIVE_DECISION",
        "ASSET_RECORD",
    ]

    # 2. 有潜在价值但无验证证据 -> 可归档，但必须明确保持 unverified
    unverified_script = ws / "draft_shader.py"
    unverified_script.write_text(
        '"""Experimental toon shader generator."""\n'
        "def build_shader(intensity: float) -> dict:\n"
        "    return {'intensity': intensity}\n" * 6,
        encoding="utf-8",
    )
    res_unverified = runtime.admission.admit_file(
        unverified_script,
        project_id=project.id,
        description="Draft shader helper",
    )
    assert res_unverified.outcome == AdmissionOutcome.ARCHIVED_UNVERIFIED
    assert res_unverified.asset is not None
    assert res_unverified.asset.validation_status == ValidationStatus.UNVERIFIED

    # 3. 低价值临时文件与空文件 -> 拒绝进入正式资产库
    temp_file = ws / "scratch_notes.tmp"
    temp_file.write_text("temporary scratch buffer", encoding="utf-8")
    empty_file = ws / "empty.py"
    empty_file.write_bytes(b"")

    res_temp = runtime.admission.admit_file(temp_file)
    assert res_temp.outcome == AdmissionOutcome.BLOCKED_SENSITIVE  # .tmp 也在默认排除列表内

    res_empty = runtime.admission.admit_file(empty_file)
    assert res_empty.outcome == AdmissionOutcome.REJECTED_LOW_VALUE
    assert res_empty.asset is None

    low_prefix = ws / "tmp_experiment_throwaway.txt"
    low_prefix.write_text("throwaway scratch", encoding="utf-8")
    res_low_prefix = runtime.admission.admit_file(low_prefix)
    assert res_low_prefix.outcome == AdmissionOutcome.REJECTED_LOW_VALUE
    assert res_low_prefix.asset is None

    # 4. 含私钥/API密钥的敏感源码 -> 强制拦截并记录安全审计
    leaked_py = ws / "leaked_keys.py"
    leaked_py.write_text(
        "-----BEGIN " "RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEA...\n-----END RSA PRIVATE KEY-----\n",
        encoding="utf-8",
    )
    res_secret = runtime.admission.admit_file(leaked_py)
    assert res_secret.outcome == AdmissionOutcome.BLOCKED_SENSITIVE
    assert res_secret.security.classification == SecurityClassification.SENSITIVE_EXCLUDED
    assert res_secret.security.allow_ai_processing is False
    assert res_secret.security.allow_cloud_sync is False
    assert res_secret.asset is None

    # 验证审计日志记录了敏感拦截事件
    sec_logs = runtime.audit.list_logs(action="admission.blocked_sensitive")
    assert len(sec_logs) >= 1


def test_version_specific_validation_never_bleeds_from_v1_to_v2(
    runtime: MemoryOSRuntime,
) -> None:
    imp = runtime.assets.import_bytes(
        b"def calc(x): return x + 1\n",
        name="calc.py",
        description="Calculator component",
    )
    asset_id = imp.asset.id
    v1_id = imp.version.id
    assert runtime.validations.get_version_status(v1_id) == ValidationStatus.UNVERIFIED

    # 为 V1 录入通过证据 -> V1 与资产变为 verified
    rec1, v1_status = runtime.validations.record_validation(
        asset_version_id=v1_id,
        validation_type=ValidationEvidenceType.PYTHON_TEST_RESULT,
        result=ValidationOutcome.PASSED,
        details="All V1 unit tests passed",
    )
    assert rec1.asset_version_id == v1_id
    assert v1_status == ValidationStatus.VERIFIED
    assert runtime.assets.get_asset(asset_id).validation_status == ValidationStatus.VERIFIED

    # 升级到 V2 -> V2 必须重置为 unverified，绝不继承 V1 验证结果
    v2_res = runtime.assets.add_version_from_bytes(
        asset_id,
        b"def calc(x): return x + 2\n",
        change_description="Changed increment to +2",
    )
    v2_id = v2_res.version.id
    assert v2_res.validation_reset is True
    assert runtime.assets.get_asset(asset_id).validation_status == ValidationStatus.UNVERIFIED
    assert runtime.validations.list_for_version(v2_id) == []
    assert runtime.validations.get_version_status(v2_id) == ValidationStatus.UNVERIFIED
    # V1 的历史验证记录依然完整保留
    assert runtime.validations.get_version_status(v1_id) == ValidationStatus.VERIFIED

    # 往旧版本 V1 再补一条验证记录，绝不能把当前已是 V2 的资产标为 verified
    runtime.validations.record_validation(
        asset_version_id=v1_id,
        validation_type=ValidationEvidenceType.BUILD_LOG,
        result=ValidationOutcome.PASSED,
        details="Retroactive V1 build log",
    )
    assert runtime.assets.get_asset(asset_id).validation_status == ValidationStatus.UNVERIFIED


def test_knowledge_manager_and_m2_to_m4_candidate_processing(
    runtime: MemoryOSRuntime, tmp_path: Path
) -> None:
    proj = runtime.projects.create_project(name="BlenderRenderLab")
    ws = tmp_path / "scan_to_archive"
    ws.mkdir()
    render_doc = ws / "cycles_workflow.md"
    render_doc.write_text(
        "# Cycles Anime Render Workflow\n\nUse 128 samples with OpenImageDenoise.\n" * 5,
        encoding="utf-8",
    )

    src = runtime.sources.register_directory(ws)
    runtime.scanner.scan_source(src.id)
    pending = runtime.candidates.list_candidates(source_id=src.id, status=CandidateStatus.PENDING)
    assert len(pending) == 1

    admit_res = runtime.admission.process_candidate(pending[0].id, project_id=proj.id)
    assert admit_res.asset is not None
    assert admit_res.outcome == AdmissionOutcome.ARCHIVED_UNVERIFIED
    processed = runtime.candidates.list_candidates(source_id=src.id, status=CandidateStatus.PROCESSED)
    assert len(processed) == 1

    # AI 生成知识即使尝试传 VERIFIED，也必须被强制降级为 UNVERIFIED（不将推测性结论当作已验证事实）
    ai_k = runtime.knowledge.create_knowledge(
        title="Blender Cycles 去噪经验",
        content="开启 OpenImageDenoise 可在 128 采样下消除手办渲染噪点",
        source_project_id=proj.id,
        source_asset_ids=[admit_res.asset.id],
        confidence=0.82,
        validation_status=ValidationStatus.VERIFIED,
        applicable_conditions="Blender 4.x Cycles GPU",
        limitations="极暗玻璃材质仍需 256+ 采样",
        ai_generated=True,
    )
    assert ai_k.validation_status == ValidationStatus.UNVERIFIED
    assert admit_res.asset.id in ai_k.source_asset_ids

    found = runtime.knowledge.search_knowledge("OpenImageDenoise")
    assert [k.id for k in found] == [ai_k.id]
