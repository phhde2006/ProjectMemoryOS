"""资产 6 维价值与可复用性评估器（Asset Value Evaluator）。

遵循规范第 7.1 节：
- 从 6 个独立维度评估资产：可复用性、完整性、技术价值、独立性、文档质量、与其他项目关联度。
- 严格区分“价值评分”与“验证状态（ValidationStatus）”，高价值评估结果绝不代表已验证。
- 无外部 AI 凭据时通过本地静态启发式独立稳定工作；授权时可叠加 AIGateway 评估结果。
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from app.core.models import AssetType

_EXT_ASSET_TYPE: dict[str, AssetType] = {
    ".py": AssetType.SOURCE_CODE,
    ".ts": AssetType.SOURCE_CODE,
    ".tsx": AssetType.REUSABLE_COMPONENT,
    ".js": AssetType.SOURCE_CODE,
    ".jsx": AssetType.REUSABLE_COMPONENT,
    ".ps1": AssetType.SCRIPT,
    ".sh": AssetType.SCRIPT,
    ".bat": AssetType.SCRIPT,
    ".sql": AssetType.SOURCE_CODE,
    ".yaml": AssetType.DEPLOYMENT_CONFIG,
    ".yml": AssetType.DEPLOYMENT_CONFIG,
    ".toml": AssetType.DEPLOYMENT_CONFIG,
    ".json": AssetType.MCP_CONFIG,
    ".md": AssetType.DOCUMENT,
    ".pptx": AssetType.DOCUMENT,
    ".ppt": AssetType.DOCUMENT,
    ".pdf": AssetType.DOCUMENT,
    ".docx": AssetType.DOCUMENT,
    ".svg": AssetType.SVG,
    ".png": AssetType.IMAGE,
    ".jpg": AssetType.IMAGE,
    ".jpeg": AssetType.IMAGE,
    ".webp": AssetType.IMAGE,
    ".gif": AssetType.IMAGE,
    ".mp4": AssetType.VIDEO,
    ".mov": AssetType.VIDEO,
    ".webm": AssetType.VIDEO,
    ".glb": AssetType.MODEL_3D,
    ".gltf": AssetType.MODEL_3D,
    ".blend": AssetType.MODEL_3D,
    ".stl": AssetType.MODEL_3D,
    ".obj": AssetType.MODEL_3D,
    ".fbx": AssetType.MODEL_3D,
    ".html": AssetType.DESIGN_ASSET,
    ".psd": AssetType.DESIGN_ASSET,
    ".fig": AssetType.DESIGN_ASSET,
    ".pt": AssetType.MODEL_WEIGHTS,
    ".safetensors": AssetType.MODEL_WEIGHTS,
    ".onnx": AssetType.MODEL_WEIGHTS,
}

_LOW_VALUE_TEMP_SUFFIXES = frozenset(
    {".tmp", ".temp", ".bak", ".swp", ".swo", ".part", ".crdownload", ".cache", ".log"}
)
_LOW_VALUE_NAME_PREFIXES = ("~$", "tmp_", "temp_", "scratch_", "untitled_tmp")


class AssetValueReport(BaseModel):
    """6 维资产价值评估结果（独立于 ValidationStatus）。"""

    model_config = ConfigDict(frozen=True)

    inferred_asset_type: AssetType
    is_low_value_temporary: bool
    reusability: float = Field(ge=0.0, le=100.0)
    completeness: float = Field(ge=0.0, le=100.0)
    technical_value: float = Field(ge=0.0, le=100.0)
    independence: float = Field(ge=0.0, le=100.0)
    documentation_quality: float = Field(ge=0.0, le=100.0)
    project_relevance: float = Field(ge=0.0, le=100.0)
    overall_score: float = Field(ge=0.0, le=100.0)
    rationale: str = ""
    suggested_tags: list[str] = Field(default_factory=list)


class AssetValueEvaluator:
    """本地确定性 6 维价值评估器（不依赖外部 API 即可独立运行）。"""

    @staticmethod
    def infer_asset_type(file_path: Path) -> AssetType:
        name_low = file_path.name.lower()
        if "prompt" in name_low:
            return AssetType.AI_PROMPT
        if "workflow" in name_low:
            return AssetType.AGENT_WORKFLOW
        if "mcp" in name_low and file_path.suffix.lower() == ".json":
            return AssetType.MCP_CONFIG
        if "dockerfile" in name_low or "docker-compose" in name_low:
            return AssetType.DEPLOYMENT_CONFIG
        return _EXT_ASSET_TYPE.get(file_path.suffix.lower(), AssetType.OTHER)

    @staticmethod
    def is_low_value_temporary(file_path: Path, file_size: int) -> tuple[bool, str]:
        name_low = file_path.name.lower()
        ext_low = file_path.suffix.lower()
        if ext_low in _LOW_VALUE_TEMP_SUFFIXES:
            return True, f"low_value_temp_extension:{ext_low}"
        if any(name_low.startswith(prefix) for prefix in _LOW_VALUE_NAME_PREFIXES):
            return True, f"low_value_temp_prefix:{file_path.name}"
        if file_size == 0:
            return True, "empty_zero_byte_file"
        return False, ""

    def evaluate_file(
        self,
        file_path: Path | str,
        *,
        project_id: str | None = None,
        description: str = "",
        usage_instructions: str = "",
        related_asset_count: int = 0,
    ) -> AssetValueReport:
        p = Path(file_path)
        file_size = p.stat().st_size if p.is_file() else 0
        asset_type = self.infer_asset_type(p)
        is_temp, temp_reason = self.is_low_value_temporary(p, file_size)

        if is_temp:
            return AssetValueReport(
                inferred_asset_type=asset_type,
                is_low_value_temporary=True,
                reusability=5.0,
                completeness=5.0,
                technical_value=5.0,
                independence=5.0,
                documentation_quality=0.0,
                project_relevance=0.0,
                overall_score=4.0,
                rationale=f"判定为低价值临时文件（{temp_reason}），不应进入正式资产库",
                suggested_tags=["temporary"],
            )

        # 读取可读文本头部以评估代码结构、注释和文档质量
        text_sample = ""
        is_binary = False
        if p.is_file() and file_size <= 2 * 1024 * 1024:
            try:
                raw = p.read_bytes()[:65536]
                if b"\x00" in raw[:4096]:
                    is_binary = True
                else:
                    text_sample = raw.decode("utf-8", errors="ignore")
            except OSError:
                pass
        else:
            is_binary = True

        # 1. 可复用性（reusability）
        reusability = 65.0
        if asset_type in (
            AssetType.REUSABLE_COMPONENT,
            AssetType.SVG,
            AssetType.MODEL_3D,
            AssetType.AI_PROMPT,
            AssetType.AGENT_WORKFLOW,
            AssetType.SCRIPT,
        ):
            reusability = 82.0
        elif asset_type in (AssetType.SOURCE_CODE, AssetType.DOCUMENT, AssetType.IMAGE):
            reusability = 72.0

        # 2. 完整性（completeness）
        completeness = 78.0 if file_size >= 256 else 45.0
        if not is_binary and len(text_sample.splitlines()) >= 10:
            completeness = min(92.0, completeness + 10.0)

        # 3. 技术价值（technical_value）
        technical_value = 65.0
        if asset_type in (
            AssetType.SOURCE_CODE,
            AssetType.REUSABLE_COMPONENT,
            AssetType.MODEL_3D,
            AssetType.AGENT_WORKFLOW,
            AssetType.DEPLOYMENT_CONFIG,
            AssetType.ARCHITECTURE,
        ):
            technical_value = 80.0
        if not is_binary and any(tok in text_sample for tok in ("def ", "class ", "export ", "CREATE TABLE", "<svg")):
            technical_value = min(95.0, technical_value + 10.0)

        # 4. 独立性（independence）
        independence = 75.0 if is_binary or asset_type in (AssetType.SVG, AssetType.MODEL_3D, AssetType.SCRIPT) else 68.0

        # 5. 文档质量（documentation_quality）
        doc_quality = 45.0
        if description.strip():
            doc_quality += 20.0
        if usage_instructions.strip():
            doc_quality += 20.0
        if not is_binary and any(mark in text_sample for mark in ('"""', "'''", "# ", "## ", "// ")):
            doc_quality += 15.0
        doc_quality = min(100.0, doc_quality)

        # 6. 项目关联度（project_relevance）
        project_relevance = 50.0
        if project_id:
            project_relevance += 30.0
        if related_asset_count > 0:
            project_relevance = min(100.0, project_relevance + related_asset_count * 10.0)

        overall = round(
            reusability * 0.25
            + completeness * 0.15
            + technical_value * 0.20
            + independence * 0.15
            + doc_quality * 0.15
            + project_relevance * 0.10,
            2,
        )

        tags = [asset_type.value]
        if p.suffix:
            tags.append(p.suffix.lstrip(".").lower())

        return AssetValueReport(
            inferred_asset_type=asset_type,
            is_low_value_temporary=False,
            reusability=round(reusability, 2),
            completeness=round(completeness, 2),
            technical_value=round(technical_value, 2),
            independence=round(independence, 2),
            documentation_quality=round(doc_quality, 2),
            project_relevance=round(project_relevance, 2),
            overall_score=overall,
            rationale="基于 6 维本地静态规则评估（价值评分独立于验证状态）",
            suggested_tags=tags,
        )
