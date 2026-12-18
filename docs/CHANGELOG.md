# 变更日志（CHANGELOG.md）

## [2.0.0] - 2026-12-16

### 重大升级：从数字资产管理系统升级为个人记忆与认知操作系统（Personal Memory OS 2.0）
- **六层架构演进与无损迁移（`migrations/006_personal_memory_os_v2.sql`）**：
  - 完全保留 `001`–`005` 历史结构与全部生产数据（39 项目、368 资产、86 Notion 映射零丢失），增量新增 `source_materials`、`personal_memories`、`personal_memories_fts`、`memory_revisions`、`knowledge_revisions`、`knowledge_conflicts`、`people_entities`、`review_reports`、`vault_sync_state`、`pending_approvals`、`automation_rules`，并兼容扩展 `projects`、`knowledge`、`knowledge_relations`。
- **L1 多源数据采集解析层（`app/ingestion/`）**：
  - 新增 `DocumentParser`（严格只读解析 `.docx` / `.pptx` / `.xlsx` / `.pdf` / `.html` / `.md` / `.txt` / `.json` 等格式）、`WebClipper`（带超时重试的 URL 抓取与 HTML 正文提取）、`ChatImporter`（支持 ChatGPT `conversations.json`、通用 JSON 与 Markdown 聊天记录导入）、`HistoricalProjectImporter`（历史项目只读技术栈分析与建档）。
- **L3 AI 理解层 2.0 升级（`app/ai_gateway/`）**：
  - 新增 `WIKI_EXTRACT`、`RELATION_IDENTIFY`、`CONFLICT_DETECT`、`MEMORY_EXTRACT`、`PERIODIC_REVIEW` 五类版本化 `v2.0` Schema 与防注入 Prompt。
  - 支持运行期动态模型切换（`switch_provider_model`）与可扩展 OpenAI-compatible 接入点；未配置外部 API Key 时支持透明的确定性结构离线提取并如实标注。
- **L4 Obsidian Vault、LLM Wiki、知识图谱与 Personal Knowledge Model（`app/vault/`、`app/wiki/`、`app/graph/`、`app/memory/`）**：
  - 实现 Obsidian 标准 9 目录 Vault（`00-Inbox/` ~ `99-System/`）、`Homepage.md`、`07-Relations/Knowledge-Map.md` 及 Markdown YAML Frontmatter 受控双向同步与冲突保护。
  - 实现完整 9 步 `LLMWikiEngine` 自动知识整理流水线（保留来源引用、区分源事实与 AI 推断、7 类有依据关系识别、矛盾检测与 `00-Inbox/` 批处理）。
  - 实现 `KnowledgeGraphEngine` 多实体关系图谱（最短路径、健康诊断、Mermaid 导出）。
  - 实现 `MemoryManager`（5 大认知子模块、A/B/C/D 四级可信度硬保护——严禁 AI 自动升格为 `user_stated`、修改/合并/过期/撤销/修订版本回滚/来源追溯/纠错影响联动检查，以及高风险 `pending_approvals` 审批队列）与 `ReviewService`（每日总结与每周复盘）。
- **L5 跨 AI 记忆共享（`app/mcp/`、`app/api/`）**：
  - MCP Server 2.0 在 100% 兼容原有 19 工具的基础上新增 15 个个人记忆、知识图谱、项目更新、复盘与回滚工具（合计 **34 工具**，零破坏性删除工具）。
  - REST API `/api/v1` 新增 25+ 统一 Memory / Knowledge / Graph / Conflicts / Wiki / Vault / Reviews / Approvals / Automation / AI 模型切换端点。
- **L6 桌面端、Notion 双向同步与自动化（`app/desktop/`、`app/notion/`、`app/automation/`）**：
  - PySide6 桌面端由 11 视图升级为 **14 视图**，新增「个人记忆中心」「交互式知识图谱（原生 `QGraphicsView` 矢量画布）」「Agent · MCP · Vault · 复盘 · 自动化中心」，并增强「总览仪表盘」「Notion 双向拉取」与「脱敏运行日志面板」，全部视图严格遵守零直连 SQL 边界。
  - Notion 同步引擎升级支持受控双向拉取（`pull_remote_changes`）、敏感拦截与人工冲突裁决（`resolve_conflict`）。
  - 新增 `AutomationManager` 低风险周期性自动化策略与异常追踪。
- **全量验证与文档交付**：
  - 新增 3 套 2.0 自动化测试套件，累计 **72 / 72 用例全部通过**；完成生产库无损升级、Obsidian Vault 初始化与隔离灾难恢复演练；交付 `PROJECT_AUDIT.md`、`ARCHITECTURE_V2.md`、`DATABASE_MIGRATION.md`、`API_DESIGN.md`、`MCP_DESIGN.md`、`KNOWLEDGE_SCHEMA.md`、`TEST_REPORT.md`、`DEPLOYMENT_GUIDE.md`、`USER_GUIDE.md`、`RECOVERY_GUIDE.md` 并更新 `README.md` 与 `PROJECT_REPORT.md`。

## [1.0.0] - 2026-12-16

### 新增与加固（Milestone 8: Hardening & Release）
- **可观测性与首次运行体验（规范第 20 & 23 节）**：
  - 新增 `app/core/diagnostics.py`（`DiagnosticService`），提供系统综合健康检查（SQLite `PRAGMA integrity_check`、迁移版本、实体规模、脱敏凭据状态、预算/Notion/备份态势）、12 步非阻塞首次运行就绪清单，以及二次脱敏 JSON 诊断包导出。
  - 在本地 REST API 新增 `GET /api/v1/system/diagnostics` 与 `POST /api/v1/system/diagnostics/export`（均受鉴权保护），并在 PySide6 桌面端「系统设置」视图增加「查看首次运行就绪清单 (12 步)」与「导出脱敏诊断包」按钮。
- **日志脱敏安全加固**：
  - 增强 `app/core/logging_config.py`，新增本地 API Token（`pmos_*`）、HTTP `Bearer` 凭据、PEM 私钥头与 `authorization` 键名脱敏；同时精细区分非敏感状态/计数元数据后缀（如 `_status`、`_tokens`），消除过度脱敏误伤。
- **打包分发与 Windows 运维脚本**：
  - 升级项目版本至 `1.0.0`（`pyproject.toml`、`app/__init__.py`、`app/core/config.py`、`config/settings.yaml`），新增统一命令行入口模块 `app/cli.py`（注册 `pmos-init` / `pmos-doctor` / `pmos-api` / `pmos-mcp` / `pmos-desktop` / `pmos-search` / `pmos-backup` 7 个标准命令）及 `scripts/doctor.py`。
  - 新增 Windows PowerShell 5.1 完全兼容（UTF-8 BOM）的幂等安装脚本 `scripts/install.ps1` 与多模式一键启动脚本 `scripts/start.ps1`（支持 `desktop` / `api` / `mcp` / `all` / `doctor`，强制本机回环校验与 `-Mode all` 随启 API 优雅回收）。
- **加固测试套件**：
  - 新增 `tests/test_integration_security_perf_m8.py`，覆盖 10 阶段端到端全链路集成、全介质明文凭据零泄露扫描与路径穿越攻防、500 条中英混合资产批量建库与高频检索性能基准、全新空环境初始化与迁移幂等测试。
- **完整文档交付（规范第 21 节全套 13 份）**：
  - 新增 `docs/SECURITY.md`、`docs/GITHUB_SETUP.md`、`docs/OPENAI_SETUP.md`、`docs/GEMINI_SETUP.md`、`docs/TROUBLESHOOTING.md`，并同步更新 `README.md`、`docs/ARCHITECTURE.md`、`docs/DATABASE_AND_API.md`、`docs/IMPLEMENTATION_PLAN.md` 与 `PROJECT_REPORT.md`。

## [0.7.0-m7] - 2026-12-16

### 新增
- 完成 **Milestone 7（Notion 云端镜像同步 & 3-2-1 加密备份恢复）**：
  - 新增无损迁移 `migrations/005_notion_and_backup.sql`（`notion_databases`、`notion_sync_mappings`、`backup_records`）并扩展 `settings.yaml` 的 `notion` 与 `backup` 配置段。
  - 实现 `app/notion/`（`schemas.py`、`client.py`、`sync_engine.py`）：覆盖全部 6 大 Notion 数据库、幂等 Upsert 与指纹增量跳过、敏感内容强拦截、大二进制元数据+备份引用策略、远端独立编辑冲突检测（保护本地 SQLite 权威）、断网重试队列恢复。
  - 实现 `app/backup/`（`crypto.py`、`manager.py`）：基于 SQLite 在线一致热备 + 全量 CAS/YAML 配置打包 + AES-256-GCM 认证加密（密钥严格分离保存于 Windows DPAPI 或独立离线密钥文件）+ 3-2-1 副本（异地强制加密）+ 防篡改深度校验与隔离灾难恢复。
  - 升级后台任务处理器、REST `/api/v1/sync/status` 及 PySide6 桌面端「Notion 同步」与「备份中心」视图，新增命令行工具 `scripts/backup_tool.py` 与文档 `docs/NOTION_SETUP.md`、`docs/BACKUP_AND_RECOVERY.md`。
  - 新增 `tests/test_notion_sync.py` 与 `tests/test_backup_and_recovery.py`（累计 59/59 全部通过），并在本地生产库生成并核验了首份 AES-256-GCM 加密备份归档。

## [0.6.0-m6] - 2026-12-16

### 新增
- 完成 **Milestone 6（Windows Desktop Application，PySide6 桌面端客户端）**：
  - 安装轻量精简依赖 `PySide6-Essentials`（避免 125MB 冗余 WebEngine），更新 `pyproject.toml`。
  - 实现 `DesktopServiceBridge`（`app/desktop/service_bridge.py`），严格隔离界面层与 SQLite 数据层，统一脱敏暴露凭据状态。
  - 实现现代浅色工作站 QSS 主题（`app/desktop/theme.py`）、通用 KPI 指标卡与资产预览器 `AssetPreviewWidget`（支持 PNG/JPG/WEBP 缩略预览、SVG 矢量渲染、GIF 动图 `QMovie` 播放、经敏感筛查的安全文本预览，以及一键定位文件目录与默认程序打开）。
  - 实现规范第 14 节全部 11 大中文导航视图（`app/desktop/views/*.py`）与主窗口 `ProjectMemoryMainWindow`（含顶部可见错误横幅与状态栏）。
  - 新增桌面端启动脚本 `scripts/run_desktop.py` 与自动化测试套件 `tests/test_desktop.py`（累计 55/55 全部通过），并完成加载本地 358 条真实视觉资产库的离屏截屏视觉验收。

## [0.5.0-m5] - 2026-12-16

### 新增
- 完成 **Milestone 5（MCP Server、本地 REST API 与持久化后台任务系统）**：
  - 新增非破坏性迁移 `migrations/004_background_jobs_and_mcp.sql` 与 `BackgroundJobManager`（`app/core/job_manager.py`），支持 10 类规范后台任务、6 种状态、幂等键防重、有界指数退避重试、昂贵 AI 任务并发上限=1、安全协作取消与进程重启自动恢复。
  - 实现 `app/api/`（FastAPI `/api/v1` 17+ 路由、Pydantic v2 请求响应强校验、回环绑定守卫与 Windows DPAPI Bearer/X-API-Key 鉴权）及启动脚本 `scripts/run_api.py`。
  - 实现 `app/mcp/`（基于官方 MCP Python SDK `FastMCP` 暴露全部 19 个规范工具、显式 4 级权限 `read` / `candidate_submission` / `metadata_update` / `admin`、严格屏蔽破坏性删除操作）及启动脚本 `scripts/run_mcp.py`。
  - 新增 `docs/MCP_SETUP.md` 及 `config/mcp_examples/` 四份客户端配置模板（Codex / OpenCode / Gemini / Antigravity）。
  - 在 `DatabaseManager` 增加跨进程 `BEGIN IMMEDIATE` 瞬时锁竞争有界重试保护，提升多客户端并行访问稳健性。
  - 新增 `tests/test_jobs.py`、`tests/test_api.py`、`tests/test_mcp.py`（含双独立客户端并发读写压测与真实 `stdio` 子进程 JSON-RPC 握手实测），并补全中文无空格组合词单元测试（累计 52/52 全部通过）。

## [0.4.0-m3-m4] - 2026-12-16

### 新增
- 完成 **Milestone 3（AI Gateway 统一 AI 网关）**：
  - 新增迁移 `migrations/003_ai_gateway_and_archiving.sql`（`ai_usage_records`、`failed_ai_analyses`、`knowledge_assets`、`knowledge_relations`、`knowledge_fts`）。
  - 实现 `CredentialManager`（Windows DPAPI 加密存储与脱敏预览）、`OpenAIProvider`、`GeminiProvider`、`ProviderRegistry`、`ModelRouter`、`PromptManager`（防 Prompt 注入隔离标签）、`ResultValidator`（版本化 JSON Schema）、`TokenTracker`、`CostController`（日/月预算上限、单任务 Token 上限、禁止自动调高预算）、`RetryManager` 与 `AIGateway`。
- 完成 **Milestone 4（Automatic Archiving 自动归档与版本验证）**：
  - 实现 `SensitiveContentScreener`（路径+内容双层密钥/私钥/证件拦截）、`AssetValueEvaluator`（6 维价值评分，独立于验证状态）、`ValidationManager`（9 类证据、严格绑定 `asset_version_id`）、`KnowledgeManager`（FTS5 检索、AI 知识强制防伪验证）与 7 阶段 `AssetAdmissionPipeline`。
- 新增 `tests/test_ai_gateway_m3.py` 与 `tests/test_archiving_and_validation_m4.py`（累计 36/36 全部通过）。

## [0.2.0-m2] - 2026-12-16

### 新增
- 完成 **Milestone 2（Discovery 资产发现）** 核心基础设施：
  - 新增非破坏性迁移 `migrations/002_discovery_and_candidates.sql`（`scan_runs`、`source_file_state`、`discovery_candidates`、`github_repositories`）。
  - 实现 `ExclusionEngine`（系统/缓存/敏感文件拦截）、`SourceRegistryManager`（仅允许显式注册目录，禁止全盘扫描）、`CandidateQueue`（持久化候选队列与重复抑制）、`LocalDirectoryScanner`（只读初始与增量扫描）、`FileMonitorService`（Watchdog 去抖、稳定文件检测、哈希比对、被锁文件退避重试）。
  - 实现 `GitHubDiscoveryService`（REST API Level 1/2/3 选择性分析、按 Repository ID 识别、外部参考与本地验证状态隔离，禁止自动执行外部代码）。
  - 实现 `VisualAssetCurator` 个人视觉资产中文策展引擎、`scripts/curate_personal_visual_assets.py` 与命令行中文检索工具 `scripts/search_assets.py`。
- 完成用户历史视觉资产盘点与只读归档：向 `D:\VisualAssetLibrary\` 归档 358 个精选 PPT / 3D / SVG / PNG / HTML / 视觉短片，生成 1 份总览与 6 份分目录说明文档，并同步写入 Project Memory OS 本地数据库。

## [0.1.0-m1] - 2026-12-16

### 新增
- 初始化 `ProjectMemoryOS` 独立 Git 仓库与 Python 3.12 隔离虚拟环境。
- 建立规范文档体系：`README.md`、`docs/ARCHITECTURE.md`、`docs/DATABASE_AND_API.md`、`docs/IMPLEMENTATION_PLAN.md`、`PROJECT_REPORT.md`。
- 完成 Milestone 1（Core Foundation）核心底座实现与自动化验收测试。
