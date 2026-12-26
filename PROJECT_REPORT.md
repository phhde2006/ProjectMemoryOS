# Project Memory OS 项目汇报文档（PROJECT_REPORT.md）

> **旧版阶段报告**　本文记录 2.1.0 之后的开发与验收情况。3.0.0 的使用方法和当前发布范围见[首页](README.md)与[更新说明](docs/releases/v3.0.0.md)。

> 当时版本　**v2.1.0 + Unreleased 主分支安全与架构加固（Project Memory OS 2.1 —— Personal Memory & Cognitive OS，含白昼瓷釉星仪工坊、经典 B1 暖灰纸感工作站、资产 9 分类/评分/多维标签、统一出站与防自证护栏、MCP 极简三档位与 Windows 独立安装包分发体系）**
> 交付状态划分：**本地六层核心底座、无损迁移 `001`–`017`、多源摄取、Obsidian 9 目录 Vault 双向同步与分歧裁决（含 Galaxy View 3D 星团与 `04-People/` 单向导出）、9 步 LLM Wiki 引擎、Personal Knowledge Model（5 子模块 + A/B/C/D 精确来源与修订可解析校验 + 全入口过期过滤 + 高敏审批）、人际关系表（Personal CRM + 互动时间线）、知识图谱与冲突检测、三端低风险自动守护、FastMCP 2.0（`readonly`/`core`/`full` 三档 + 权限交集过滤 + 提交后镜像跨进程幂等提议 + 服务端 Skill Hub + 全字段递归出站终检与路径脱敏 + 原子元数据和删标事务）、FastAPI `/api/v1` 回环接口（与 MCP 统一验证与独立验证者校验）、Notion 受控云端镜像（旧库空基线只读比对防护、三方字段投影基线、同戳过期裁决作废、超长正文防截断合并、分页拉取与全字段路径脱敏）、白昼星仪工坊与 PySide6 经典 15 视图（双端同源 9 分类与按 ID 精确删标）、以及 AES-256-GCM 加密备份与脱盘恢复覆盖审计（CAS 逐字节哈希校验、损坏高星入待办、副本逐份哈希与大小强核验）均通过隔离自动化验证（151/151 pytest + `workbench/smoke.py` PASS + 独立复验包 36/36 原验收与 28/28 已运行新边界/对照全过）；OpenAI/Gemini 线上实连、真实云端 Notion 同步、真机 GPU 帧率、本机 `.venv` 分词器实装与本机客户端切换 `core` 实测仍为 `Not yet verified`（预算字节上界与 Mock/隔离测试均已通过）。**  
> 生产库零丢失实测状态：正式库已无损应用迁移 `001`–`016`（迁移 `017` 已在隔离正式库只读副本上无损验证，尚未写入生产库）、`PRAGMA integrity_check = ok`、精选库 4★+ 高星纯引用已全部安全托管进 CAS（`high_rated_unprotected_ids = []`）、最新 D 盘加密归档已通过独立空目录逐字节恢复演练、全量 151 项隔离测试与星仪离屏冒烟测试 100% 通过。  
> 最后更新：2026-12-25

---

## 1. 项目架构图

```mermaid
flowchart TB
    subgraph L6["L6 交互展示层（PySide6 桌面端 15 视图 & 外部客户端）"]
        GUI["PySide6 原生中文桌面端 (app/desktop: 15 视图 · B1 暖灰纸感 · 三端自动同步组件)"]
        OBS["Obsidian 客户端 (直接打开 data/vault 9 目录仓库 & Galaxy View)"]
        AI_CLIENTS["跨 AI 客户端 (ChatGPT / Gemini / Codex / OpenCode / Antigravity)"]
        OPS["Windows 运维脚本 (install.ps1 / start.ps1 / launch_desktop.vbs) & CLI (pmos-*)"]
    end

    subgraph L5["L5 跨 AI 交互与云端同步层"]
        BR["工作台 QWebChannel/ASGI & 经典 DesktopServiceBridge (零直连 SQL 边界)"]
        MCP["FastMCP Server 2.0 (app/mcp: readonly/core/full + 权限交集过滤 + 内置 Skill Hub)"]
        API["FastAPI 统一记忆 REST API (app/api: 127.0.0.1 /api/v1 + DPAPI 鉴权)"]
        NOTION["NotionSyncEngine 2.0 (app/notion: 受控云端镜像 + 超长正文防截断合并 + 冲突拦截)"]
    end

    subgraph Runtime["运行时装配与后台任务层"]
        RT["MemoryOSRuntime (app/core/container.py)"]
        JOBS["BackgroundJobManager (15 类持久化任务 + 幂等 + AI 并发=1 + 重启恢复)"]
        DIAG["DiagnosticService (健康自检 + 12 步就绪清单 + 二次脱敏诊断包)"]
    end

    subgraph L4["L4 知识、个人记忆与认知进化层"]
        WIKI["LLMWikiEngine (app/wiki: 9 步提炼流水线 + Inbox 自动处理)"]
        MEM["PersonalMemoryManager (app/memory: 5 子模块 + A/B/C/D 红线 + 审批/回滚/溯源)"]
        REV["PeriodicReviewService (app/memory/reviews.py: 日报 / 周报复盘)"]
        KNW["KnowledgeManager 2.0 (app/classification: 修订回滚 + 7 类证据关系 + 冲突台)"]
        GRAPH["KnowledgeGraphService (app/graph: 邻域查询 / 路径 / Mermaid 图谱)"]
        AUTO["AutomationScheduler (app/automation: 5 项低风险规则 + 高风险拦截)"]
        PIPE["AssetAdmissionPipeline & ValidationManager (7 阶段准入 + 版本隔离验证)"]
    end

    subgraph L3["L3 外部官方 AI 网关与安全层（无本地大模型）"]
        CRED["CredentialManager (Windows DPAPI 加密隔离库)"]
        SCR["SensitiveContentScreener & EgressGuard (双层敏感筛查 + 统一出站守卫)"]
        GW["AIGateway 2.0 (运行时切模型 + 1.0/2.0 对齐 Schema + 显式输出上限 + 有界重试)"]
        COST["TokenTracker & CostController (日/月硬预算发前保守拦截)"]
        OAI["OpenAIProvider (GPT 官方 REST / 兼容扩展)"]
        GEM["GeminiProvider (Google Gemini 官方 REST)"]
    end

    subgraph L1["L1 多源数据摄取与发现层"]
        ING["Multi-Format Ingestion (app/ingestion: PDF/DOCX/PPTX/XLSX/WebClipper/Chat/历史项目)"]
        DISC["Discovery & Monitor (app/discovery: 排除引擎 / 只读扫描 / Watchdog / 视觉策展)"]
        GH["GitHubDiscoveryService (app/github: Level 1-3 公开/私有只读分析)"]
    end

    subgraph L2["L2 权威混合存储与 3-2-1 加密灾备层"]
        DB["DatabaseManager (SQLite WAL + 串行写队列 + 热备)"]
        MIG["MigrationRunner (001-017 非破坏性迁移 + SHA-256 防篡改)"]
        CAS["ContentAddressedStorage (SHA-256 不可变原始证据库)"]
        VAULT["VaultManager (app/vault: Obsidian 9 目录双向同步 + 冲突检测)"]
        BAK["BackupManager (app/backup: AES-256-GCM 密钥分离 + D 盘默认/自定义路径 + 隔离恢复)"]
    end

    GUI --> BR
    BR --> RT
    OBS <--> VAULT
    AI_CLIENTS --> MCP
    AI_CLIENTS --> API
    OPS --> RT
    MCP --> RT
    API --> RT
    NOTION --> RT

    RT --> JOBS
    RT --> DIAG
    RT --> L4
    RT --> L3
    RT --> L1
    RT --> L2

    WIKI --> GW
    WIKI --> ING
    WIKI --> KNW
    WIKI --> MEM
    WIKI --> VAULT
    REV --> MEM
    REV --> KNW
    REV --> VAULT
    AUTO --> WIKI
    AUTO --> VAULT
    AUTO --> REV
    GRAPH --> KNW
    GRAPH --> MEM

    GW --> OAI
    GW --> GEM
    GW --> CRED
    GW --> COST
    GW --> SCR
    NOTION --> CRED
    NOTION --> SCR
    BAK --> CRED

    L1 --> DB
    L1 --> CAS
    L4 --> DB
    VAULT --> DB
    BAK --> DB
    BAK --> CAS
```

---

## 2. 文件职责说明

| 模块 / 文件 | 核心职责 |
| --- | --- |
| `pyproject.toml`, `app/__init__.py`, `app/cli.py` | `v2.1.0` 项目元数据、统一多命令分发入口 `pmos`（供冻结二进制 `pmos.exe` 使用）与 7 个专项 CLI 入口（`pmos-init` / `pmos-doctor` / `pmos-api` / `pmos-mcp` / `pmos-desktop` / `pmos-search` / `pmos-backup`）。 |
| `migrations/001`–`016_*.sql` | 非破坏性版本化 SQLite 迁移（历史迁移 SHA-256 校验和严禁篡改）：`001`–`005` 资产与备份基础、`006` PKM 2.0 核心 10 表、`007` 人际关系表、`008`–`014` 白昼星仪工坊事件/审批/Wiki/活动/Vault 基线/AI 逐次计费/Inbox 备份范围、`015` 资产 1~5 星主观评分与态度评语、`016` Notion 同步投影基线、验证记录独立核验标志与 MCP 跨进程幂等提议表。 |
| `app/core/config.py`, `models.py`, `facets.py`, `project_manager.py`, `job_manager.py`, `container.py`, `diagnostics.py`, `logging_config.py` | 强类型配置加载（新增 `ObsidianConfig`、`MemoryConfig`、`AutomationConfig` 与 `PMOS_VAULT_DIR`）、统一 9 大中文业务分类与作用域分舱及 AI 精简投影底座（`facets.py`）、项目 2.0 结构化字段、15 类持久化后台任务调度、运行时服务容器、健康自检与脱敏诊断包导出、全链路 JSONL 日志自动脱敏。 |
| `app/storage/*` & `app/retrieval/*` | SQLite WAL + 串行写队列 + 在线热备、SHA-256 防篡改迁移器、CAS 不可变原始文件库、FTS5 + 中文双字词元联合检索。 |
| `app/ingestion/*` | **2.0 L1 多源摄取层**：`document_parser.py`（OOXML 原生解析 DOCX/PPTX/XLSX、PDF `pypdf`/纯 Python 回退、HTML/Markdown/纯文本）、`web_clipper.py`（超时/重试网页正文抽取）、`chat_importer.py`（ChatGPT `conversations.json` / 通用 JSON / Markdown 对话导入）、`project_importer.py`（复用排除规则的历史项目只读归档）。 |
| `app/discovery/*` & `app/github/client.py` | 本地受信任目录注册、敏感/噪声排除引擎、只读初始/增量扫描、Watchdog 实时监控、候选队列、个人视觉资产中文策展器、GitHub Level 1–3 公开/私有仓库只读选择性分析。 |
| `app/security/*` & `app/ai_gateway/*` | Windows DPAPI 凭据隔离、双层敏感内容筛查与 **统一出站守卫（`egress.py`）**；**2.0 L3 外部官方 AI 网关**（仅支持 OpenAI GPT / Google Gemini 及 OpenAI 兼容外部 REST，绝无本地模型）：按任务动态对齐 `1.0`/`2.0` Schema、显式输出 Token 上限（`max_tokens`/`maxOutputTokens`）、完整 Prompt 预算发前保守拦截、运行时模型切换（`switch_provider_model`）与有界重试。 |
| `app/classification/*` & `app/graph/*` | 6 维价值评估、9 类版本级验证隔离、7 阶段准入流水线；**2.0 知识库升级**：修订版本历史与回滚、严格 7 类带强制 `evidence` 关系（`RELATED_TO` / `DEPENDS_ON` / `PART_OF` / `CONTRADICTS` / `SUPPORTS` / `DERIVED_FROM` / `APPLIED_IN`）、冲突台管理；`app/graph/knowledge_graph.py` 提供全局/邻域图谱投影、关系路径与 Mermaid 导出。 |
| `app/memory/*` | **2.0 L4 个人知识模型**：`models.py`、`memory_manager.py`（5 子模块 `Identity`/`Goals`/`Preferences`/`Experiences`/`Decisions`、10 必填字段、A/B/C/D 确信分级、**严禁 AI 推断自动升级 `user_stated`**、高敏修改入 `pending_approvals` 审批队列、合并/过期/撤销/回滚、来源追踪与纠错联动）、`reviews.py`（日报/周报复盘生成与 Vault 导出）。 |
| `app/vault/*` | **2.0 L2 Obsidian Vault 引擎**：`markdown_io.py`（YAML Frontmatter 与 Markdown 安全读写）与 `vault_manager.py`（9 目录与模板/`Homepage.md`/`Knowledge-Map.md` 初始化、SQLite→Vault 导出、`sync_from_vault` 受控反向同步与三方哈希冲突检测）。 |
| `app/wiki/*` & `app/automation/*` | **2.0 L4 认知与自动化层**：`app/wiki/engine.py` 实现 9 步 LLM Wiki 流水线（支持外部官方 API 与透明可观测的离线确定性回退）与 `process_inbox()` 收件箱自动处理；`app/automation/scheduler.py` 提供 5 项默认开启的低风险规则与高风险操作硬阻断。 |
| `app/mcp/*` & `app/api/*` | **2.0 L5 跨 AI 共享接口层**：FastMCP 支持 `readonly`（3 只读核心工具）/ `core`（3 读 + 1 幂等提议）/ `full`（39 个规范工具）三档 profile 并按 `permission_level` 真实过滤暴露面（`read` 仅见 20 只读工具，零破坏性删除工具）；内置 4 套服务端 Skill Hub（`pmos://skills/*`）、5 类只读 Resources 与 3 个 Prompts；统一经 `app/security/egress.py` 出站守卫；FastAPI `/api/v1` 回环 REST 接口完整覆盖全部 2.0 能力。 |
| `app/notion/*` & `app/backup/*` | **2.0 Notion 受控云端镜像**：支持分页全量查询（`next_cursor`）、三方字段级防截断合并（超 1,900 字正文不覆写、清空语义明确、同时间戳正文分歧拦截、知识实质改写重置 `verified`）、本机路径云端脱敏与缺 Token 保护；**加密灾备与覆盖审计**：AES-256-GCM 密钥分离加密、默认 `D:\ProjectMemoryOSBackups`、`audit_recovery_coverage()` 脱盘恢复覆盖率体检、`protect_reference_assets_to_cas()` 选择性托管与防路径穿越隔离恢复。 |
| `app/desktop/*` & `app/workbench/*` & `workbench/*` | **双前端工作台**：默认入口为 **白昼瓷釉星仪工坊**（PySide6 WebEngine + QWebChannel 进程内 ASGI + React/TS 离线资源 `workbench.rcc`，复用 `facets.py` 9 大业务分类与 `curated` 作用域、支持星级评分与按 `tag_id` 精确删标）；`--classic` 保留 **暖灰纸感经典工作站（15 视图）** 用于凭据配置、恢复与低频运维（`DesktopServiceBridge` 零直连 SQL 边界）。 |
| `packaging/*`, `scripts/*`, `config/*` | Windows 独立打包配置（`packaging/entry_desktop.py`、`entry_cli.py`、`pmos.spec`、`pmos_installer.iss`）、一键发版脚本（`scripts/build_release.ps1`，含纯净度安全门禁与 SHA-256 生成）、PowerShell 5.1 兼容一键安装与多模式启动脚本（`install.ps1` / `start.ps1`）、无黑框桌面启动脚本（`launch_desktop.vbs` / `create_desktop_shortcut.ps1`）、运维工具（`doctor.py`、`backup_tool.py` 等）、5 份强类型 YAML 配置与 4 份 MCP 客户端模板。 |
| `PROJECT_REPORT.md`, `README.md`, `CHANGELOG.md`, `docs/*.md` | 项目中文总汇报、全新重写 `README.md`、根目录与 `docs/` 同步 `CHANGELOG.md`、第一性原则与演进计划（`FIRST_PRINCIPLES_AND_PLAN.md`）、给 AI 看的操作说明（`AI_AGENT_PLAYBOOK.md`）、2.0 全套架构/迁移/API/MCP/Schema/测试/部署/使用/灾备文档及全部外部接入与排障指南。 |
| `tests/*.py` | 32 个全隔离自动化测试模块，共 **145 项测试用例**（全部在隔离临时目录运行，零污染生产库）。 |

---

## 3. 核心功能调用链

### 3.1 9 步 LLM Wiki 提炼与 Obsidian 9 目录双向同步链

```text
多源输入 (PDF/DOCX/PPTX/XLSX / 网页剪藏 / ChatGPT 聊天 / 00-Inbox Markdown / 历史项目)
  -> app/ingestion/* (只读解析文本 + 元数据 + 原始文件 SHA-256 CAS 落盘 + source_materials 登记)
  -> LLMWikiEngine.ingest_source() [9 步流水线]
       1. 原文采集与敏感筛查 (SensitiveContentScreener)
       2. 文本切块与来源定位 (source_id + 原文摘录)
       3. AIGateway 2.0 (WIKI_EXTRACT / 离线确定性回退) -> 提炼结构化知识草稿（严禁伪装原文）
       4. 个人记忆候选抽取 (MEMORY_EXTRACT -> C/D 级待确认，绝不自动升级 user_stated)
       5. 7 类带证据关系识别 (RELATION_IDENTIFY -> 强制携带 evidence 字段)
       6. 冲突检测 (CONFLICT_DETECT -> knowledge_conflicts 待裁决台)
       7. SQLite 权威落库 (KnowledgeManager / PersonalMemoryManager / 修订记录 + FTS5)
       8. Obsidian Vault 渲染 (VaultManager -> 01~07 对应目录 + Frontmatter + Homepage.md + Knowledge-Map.md)
       9. 审计落盘 (audit_logs)
  <- VaultManager.sync_from_vault() (检测用户手工编辑 Frontmatter/正文 -> 三方哈希比对 -> 无冲突写回 SQLite / 有冲突记录 conflict 留待人工裁决)
```

### 3.2 个人知识模型（PKM）防误升级与跨 AI MCP 共享链

```text
跨 AI 客户端 (ChatGPT / Gemini / Codex / OpenCode / Antigravity)
  -> FastMCP Server 2.0 (readonly 3 工具 / core 4 工具 / full 39 工具，按 profile 与 4 级权限真实交集过滤) 或 FastAPI /api/v1 (127.0.0.1 + DPAPI 鉴权)
  -> PersonalMemoryManager
       |-- memory_search / memory_read -> 跨 AI 共享同一份权威个人记忆（带 A/B/C/D 确信等级与来源）
       |-- memory_create / memory_update:
       |     |-- 校验 5 子模块与 10 必填字段
       |     |-- 强制红线：source_type=ai_inferred 严禁自动升级为 A 级 (user_stated)
       |     |-- 高敏分类/删除/覆写 -> 拦截转入 pending_approvals 审批队列（待用户在桌面端/API 显式批准）
       |     |-- 正常变更 -> 写入 memory_revisions 不可变版本快照 + 触发纠错影响检查 (impact_check)
       |-- memory_rollback -> 凭修订版本号一键无损回滚并记录审计
       |-- daily_summary / weekly_review -> 聚合当日/本周项目进展、记忆更新、冲突与待办 -> 写入 review_reports & 06-Reviews/
```

### 3.3 Notion 受控双向同步与 3-2-1 加密灾备恢复链

```text
NotionSyncEngine 2.0
  -> 推送 sync_all(): DPAPI 校验 notion Token -> 6 库幂等建库 -> SensitiveContentScreener 敏感拦截
       -> 指纹增量跳过 -> 远端编辑时间冲突保护 -> 5xx 入 pending_retry 重试恢复
  -> 拉取 pull_remote_changes(): query_database() -> 本地/远端双哈希比对
       -> 仅远端修改则安全回写本地（含审计） / 双方同时修改则标记 conflict 并调用 resolve_conflict(local_wins|remote_wins)

BackupManager 2.0
  -> create_backup(target_dir=默认 D:\ProjectMemoryOSBackups 或自定义路径)
       -> SQLite 在线热备 + PRAGMA integrity_check -> 打包 DB + CAS + YAML + SHA-256 manifest
       -> AES-256-GCM 认证加密（密钥仅存 Windows DPAPI 或独立离线介质） -> 深度解密核验
  -> restore_backup(): 校验防路径穿越 + 解密认证标签 + 全量还原并逐文件 SHA-256 / SQLite 完整性校验
```

### 3.4 双入口桌面端（星仪工坊 & 经典 15 视图）与运维诊断链

```text
scripts/run_desktop.py / pmos desktop / launch_desktop.vbs
  |-- 默认入口: WorkbenchWindow (qrc:///workbench/index.html -> QWebChannel -> 进程内私有 ASGI -> app/workbench/*)
  |-- 经典回退 (--classic): PySide6 MainWindow (15 导航视图 -> DesktopServiceBridge 严格零直连 SQL 边界)
  -> MemoryOSRuntime -> 各核心服务 & BackgroundJobManager & DiagnosticService
```

---

## 4. 测试用例

### 4.1 自动化测试覆盖总表（33 个测试模块、151 项用例，含 `0d1f611` 复审专项）

| 测试文件 | 覆盖类别与关键验证点 | 用例数 | 状态 |
| --- | --- | ---: | :---: |
| `tests/test_config_and_logging.py` | 单元：5 份 YAML 配置、环境变量覆盖、全链路脱敏 JSONL 日志 | 6 | PASS |
| `tests/test_database_and_migrations.py` | 数据库：WAL/外键、`001`–`006` 幂等迁移、增量 `007` 与 SHA-256 防篡改、12 线程并发写队列、Online Backup | 5 | PASS |
| `tests/test_cas_and_deduplication.py` | 去重与存储：SHA-256、CAS 去重/只读/恢复/防损坏、跨项目去重 | 4 | PASS |
| `tests/test_projects_assets_versions.py` | 版本管理：项目 CRUD、引用模式零复制与断链检测、不可变版本与 V2 验证重置 | 4 | PASS |
| `tests/test_search_and_persistence.py` | 检索与持久化：FTS5 全维度检索、无空格中文组合词检索、重启零数据丢失 | 3 | PASS |
| `tests/test_discovery_and_monitor.py` | 文件监控：敏感/噪声排除、禁全盘扫描、只读初始/增量扫描、Watchdog 实时监控 | 4 | PASS |
| `tests/test_github_and_curator.py` | GitHub 与策展：Mock 选择性分析（绝不自动标 verified）、视觉资产中文策展与去重 | 2 | PASS |
| `tests/test_ai_gateway_m3.py` | AI 网关 M3：Windows DPAPI、缺凭据不崩溃、OpenAI/Gemini Mock、预算硬限、重试、非法 JSON 入队、敏感拦截 | 6 | PASS |
| `tests/test_archiving_and_validation_m4.py` | 自动归档 M4：7 阶段准入、V1 验证绝不污染 V2、AI 知识防伪验证 | 3 | PASS |
| `tests/test_jobs.py` | 后台任务：持久化、幂等、进度、有界重试、AI 并发=1、协作取消、重启恢复 | 6 | PASS |
| `tests/test_api.py` | REST API v1：回环守卫拒绝 `0.0.0.0`、401 鉴权、Bearer & X-API-Key、密钥零泄露 | 4 | PASS |
| `tests/test_mcp.py` | MCP Server：full 39 工具与按权限真实过滤断言、4 级权限矩阵、双客户端防自证独立复验、真实 `stdio` 子进程 E2E | 5 | PASS |
| `tests/test_desktop.py` | 桌面冒烟：14 视图 UI 零直连 SQLite 静态扫描、离屏渲染、预览/校验、零明文密钥、可见错误横幅 | 3 | PASS |
| `tests/test_notion_sync.py` | Notion M7：缺 Token 保护、6 库建表与幂等增量、敏感拦截、冲突保护、503 重试恢复、UTC 整分钟截断时间基准防误判回归 | 4 | PASS |
| `tests/test_backup_and_recovery.py` | 3-2-1 备份：AES-256-GCM 密钥分离、禁明文异地、1 字节防篡改、隔离恢复、D 盘默认与自定义路径 | 2 | PASS |
| `tests/test_integration_security_perf_m8.py` | M8 加固：10 阶段端到端集成、全介质密钥零泄露与 TAR 路径穿越攻防、500 资产检索基准、新环境 `pmos-init`/`doctor` | 4 | PASS |
| `tests/test_v2_core_vault_wiki_memory.py` | **2.0 核心层**：多格式文档/网页/聊天/历史项目解析；Obsidian 9 目录双向同步与冲突；9 步 LLM Wiki（Mock GPT/Gemini + 离线模式 + 7 类关系 + 冲突 + Inbox）；PKM（5 子模块 + A/B/C/D 防自动升级红线 + 审批/合并/回滚/溯源/复盘/自动化） | 4 | PASS |
| `tests/test_v2_mcp_and_memory_api.py` | **2.0 跨 AI 与 API**：GPT + Gemini 双独立 MCP 客户端共享同一套个人记忆/知识/项目/复盘/回滚与高敏拦截；REST `/api/v1` 全量 2.0 端点与鉴权 | 2 | PASS |
| `tests/test_v2_notion_and_desktop.py` | **2.0 双向同步与桌面端**：Notion 受控双向拉取 + 冲突裁决；PySide6 个人记忆中心 / 交互式矢量图谱画布 / Agent·MCP·Vault·复盘·自动化面板离屏实测 | 2 | PASS |
| `tests/test_people_crm.py` | **人际关系表（Personal CRM）**：CRUD、中文圈子解析、组合检索、互动时间线、Vault `04-People/` 导出与星团、MCP 5 工具权限与离屏桌面端实测 | 3 | PASS |
| `tests/test_auto_sync_suite.py` | **三端自动同步与灾备组件**：Obsidian/Notion/D 盘备份规则周期持久化、非法间隔拦截、后台排队防重入、任务完成回调回写及 `AutoSyncBackupWidget` 离屏交互 | 2 | PASS |
| `tests/test_packaging_runtime.py` | **Windows 冻结分发运行时**：`PORTABLE_MODE` 便携目录解析、标准安装版 `%LOCALAPPDATA%` 隔离、默认配置初始化、只读内置 `migrations/` 回退及 `pmos` 统一 CLI 分发 | 3 | PASS |
| `tests/test_facets_and_ai_calling.py` | **统一业务分类与 AI 精简调用层**：9 大分类与 `.svg` 错标纠偏、`curated`/`ppt_library` 分舱、MCP `counts`/`index`/`full` 精简投影、智能 `hint`、4 个 `pmos://*` 只读资源及桌面端分级分类真分页实测 | 3 | PASS |
| `tests/test_asset_user_rating.py` | **资产权重评分与态度评语全链路**：`015` 迁移、1~5 星 CRUD/清空/非法拦截/审计、权重提权与 1★ 避雷降权提示、中文评语检索、MCP/REST API 透出与敏感拦截及 PySide6 桌面端内联打分筛选实测 | 4 | PASS |
| `tests/test_asset_tagging_and_builtin_skills.py` | **资产多维标签分类与服务端内置 Skill Hub**：6 大分类前缀解析、增删改与目录统计、分类/纯标签检索、MCP `pmos://skills` + 4 内置技能 + 3 Prompts、防覆盖增量增删与敏感拦截、REST API 标签端点及 PySide6 桌面端手动/快捷贴删标签实测 | 3 | PASS |
| `tests/test_architecture_audit_hardening.py` | **深度架构与安全审查 P0/P1 核心加固验收**：覆盖 P0-01 ~ P0-04 与 P1-05 ~ P1-07 隔离边界 | 5 | PASS |
| `tests/test_regression_0ce30fe_audit.py` | **0ce30fe 回归复测 7 大组合边界专项验收**：Notion 同时间戳双端改写（含 pull 与直推）、修订号 `rev/1`/`rev/999` 精确隔离、资产版本状态与人工精选分离、自评持久化防借力升格、REST 与 MCP 统一验证入口、无据假来源 B 级拦截、项目/历史修订/引文全字段出站终检、`file:///` 与 `EvidenceURI` 路径脱敏、18000 字中文预算硬顶、同盘/离线 3-2-1 校验与 CAS 同长度损坏检测、`scripts/run_mcp.py` 真实 stdio 握手、精简搜索标题摘要、简报知识配额与活动入账、非资产三类真分页、跨进程 `pmos_propose` 幂等去重、新中文问法与 MCP 裸词防跨维误删及评语保护 | 5 | PASS |
| `tests/test_regression_0d1f611_review.py` | **0d1f611 更新复审 22 条定向边界专项验收（迁移 `017`）**：旧库升级空基线直推与中断任务恢复双改防覆盖、同戳再改后 `keep_local`/`accept_remote` 两种裁决均作废、015 自评升级不自动背书且追加 `partial` 不升格、同版先 `passed` 后 `failed` 三端统一不宣称 `verified`、REST 默认 `api_client` 禁升级 Agent 提交物、`find_reusable_components(verified_only=True)` 排除 `curated_untested`、不存在知识修订禁成 B 级、过期记忆关键词检索与简报排除、51 版直读 `rev/1`、`list_recent_assets`/受限版本说明/关联记忆出站拦截与全路径/快照/Notion `Details` 脱敏、中文表格与数字矩阵无分词器字节级 BPE 预算硬拦截、损坏/1 字节备份副本不达标 3-2-1 及受损高星 CAS 同步入待办、精简 `hint` 无隐藏工具、2 KiB 简报裁剪保知识、501 条稳态真分页、`pmos_propose` 提交后镜像零孤儿、原子元数据和删标回滚及 `remove_tag_ids`、检索硬编号与自然改写排序 | 6 | PASS |
| **合计** | **33 个测试模块（含既有 `test_ai_attempts.py` / `test_inbox_backup.py` / `test_workbench*.py` 共 44 项全过）** | **151** | **100% PASS** |

### 4.2 最终验收命令与真实演练结果（2026-12-16）

```powershell
Set-Location "C:\path\to\ProjectMemoryOS"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\doctor.py
```

实测验收记录（详见 `docs/TEST_REPORT.md`）：
- **全量自动化测试**：**72 passed, 0 failed**。
- **生产库无损升级实测**：升级前已创建经校验加密备份 `backups/pmos_backup_<pre-upgrade>.pmosbak.enc`；随后生产库无损升级至迁移 `001`–`006`，`PRAGMA integrity_check = ok`，39 项目 / 368 资产 / 368 版本 / 1 知识 / 86 Notion 映射零丢失。
- **Obsidian Vault 真实落地**：`data/vault/` 完成 9 目录初始化与全量导出，落盘 45 篇 Markdown 笔记（含 `Homepage.md` 与 `07-Relations/Knowledge-Map.md`），冲突数为 0。
- **升级后加密备份与隔离灾难恢复演练**：生成并深度核验 `backups/pmos_backup_<post-upgrade>.pmosbak.enc`，并在独立临时目录完成全量恢复演练（恢复 39 项目、368 资产、迁移 `001`–`006`、10 CAS 文件、5 配置文件，`db_integrity = ok`）。

---

## 5. 运行日志说明

- **存放位置**：
  - 主结构化日志：`logs/project_memory_os.jsonl`（JSON Lines 格式，10 MB 轮转 × 5 份，支持 `PMOS_LOGS_DIR` 覆盖）。
  - 随启 REST API 进程日志（`-Mode all`）：`logs/api_service_stdout.log`、`logs/api_service_stderr.log`。
  - 桌面端快捷方式异常兜底日志：`logs/desktop_launch_error.log`（仅启动异常时生成并弹出原生错误提示）。
  - 脱敏诊断快照归档：`logs/diagnostics/pmos_diagnostics_*.json`。
- **桌面端实时查阅（v2.0 新增）**：在桌面客户端 **「系统设置与日志」→「运行日志」** 标签页中可直接按级别筛选、刷新与查看最新脱敏 JSONL 运行日志。
- **日志级别**：`DEBUG` / `INFO` / `WARNING` / `ERROR` / `CRITICAL`（默认 `INFO`，可通过 `PMOS_LOG_LEVEL` 覆盖）。
- **关键事件覆盖**：数据库迁移、多源摄取与 Watchdog 监控、LLM Wiki 9 步流水线、个人记忆审批/回滚、Obsidian Vault 双向同步与冲突、AI 网关路由/模型切换与预算锁、后台任务流转、MCP 权限与 profile 越权拦截、Notion 推拉冲突与重试、3-2-1 加密备份与灾难恢复、诊断导出审计。
- **零密钥泄露保障**：`app/core/logging_config.py` 对 `sk-*`、`AIza*`、`gh[pousr]_*`、`github_pat_*`、`ntn_*`、`secret_*`、`pmos_*`、`Bearer *`、PEM 私钥头及凭据敏感键名实施强制脱敏，并通过自动化全介质零泄露扫描测试。
- **排障方式**：执行 `.\.venv\Scripts\python.exe scripts\doctor.py` 或 `.\scripts\start.ps1 -Mode doctor -ExportDiagnostics`，详阅 `docs/TROUBLESHOOTING.md` 与 `docs/RECOVERY_GUIDE.md`。

---

## 6. 修改记录

| 日期 | 变更摘要 | 涉及主要文件 | 变更原因 |
| --- | --- | --- | --- |
| 2026-12-25 | 完成 **`0d1f611`（016 更新复审）全部 7 大类 22 条定向边界修复与迁移 `017` 落地**：① **P0-01 旧库空基线与过期裁决防护**：新增非破坏性迁移 `migrations/017_post_016_integrity_hardening.sql`（`notion_comparisons.remote_projection_json`、`asset_versions.created_by` 及历史未升格自评 `promotion_eligible=0` 精确修正）；`NotionSyncEngine._sync_single_entity` 统一覆盖直推/定时/中断恢复三条路径，旧映射缺基线时仅双方完全相等才只读建立基线，任何差异一律进 `conflict` 保留远端；`resolve_conflict` 校对完整远端字段投影，裁决前同时间戳再改写使 `keep_local`/`accept_remote` 两种裁决全部作废；② **P0-02 验证真相与记忆/修订边界**：`ValidationManager` 与 `PMOSMCPTools._asset_version_trust_fields` 统一以最终结论为 `verified` 且独立合格才标 `version_verified=True`（同版先 `passed` 后 `failed` 三端均标 `partially_verified`）；`submit_client_validation` 绑定 `created_by` 并禁止 REST 默认/匿名占位身份直接升级 Agent 提交物；`SearchQuery.require_version_verified` 让 `find_reusable_components(verified_only=True)` 在 SQL 层剔除 `curated_untested`；`MemoryManager.is_source_resolvable` 按 `pmos:` 实体与修订号精确查库并统一在 `search_memories` 过滤过期记忆；`KnowledgeManager`/`PersonalMemoryManager` 新增 `get_revision(id, rev)` 直查突破 50 条窗口（第 51 版可精确读回 `rev/1`）；③ **P0-03 全链路出站与字节级预算硬上界**：`list_recent_assets`/`get_related_assets` 接入资产出站过滤，`get_asset`/`get_asset_usage_guide`/`pmos_read` 阻止受限版本说明回流，`memory_read` 过滤受限 `related_memories`；`egress.py` 新增 `redact_embedded_local_paths` 与 `sanitize_egress_value` 彻底脱敏独立路径、行内引文、修订快照与 Notion `Details` 等自由文本；`cost_control.py` 无 `tiktoken` 回退改为字节级 BPE 数学上界 `len(text.encode('utf-8')) + 128` 并优先校验日/月消费硬上限，中文金额表格与纯 ASCII 数字矩阵三组样本发前 100% 拦停不越 `$2.00`；④ **P0-04 副本强核验与受损高星待办**：`BackupManager.audit_recovery_coverage` 对每份本地副本实算文件大小与 SHA-256（损坏或 1 字节副本一律判 3-2-1 不达标），高星 CAS 受损同步进入 `cas_corrupted_asset_ids` 与 `high_rated_unprotected_ids`；⑤ **P1-05/06/07 提示裁剪、简报保知识、稳态分页、提交后镜像与原子删标**：`readonly`/`core` 档 `hint` 只推荐 `pmos_read`；`pmos_brief` 在 2 KiB 裁剪时优先缩标题/删多余普通资产始终保全精确命中知识；`pmos_search` 非资产三类取消 500 截断实现 501 条任意页恒定总数真分页；`pmos_propose` 改为事务提交后按同一实体 ID 幂等同步 Vault 镜像（主页失败重试仅留 1 实体/1 回执/1 文件）；`AssetManager.update_metadata_and_tags` 单一事务原子执行元数据与标签校验（歧义删标报错连带摘要一起回滚）并为 MCP 新增 `remove_tag_ids` 入参；`SearchEngine` 新增硬编号约束与文本证据簇封顶，封存原 24 题 `top1=24/24`、改写 24 题 `top1=23/24, top3=24/24, zeros=0`、硬编号反例 `0`；⑥ 新增 `tests/test_regression_0d1f611_review.py`，全量 **151/151 pytest PASS** + **`workbench/smoke.py` PASS** + 独立复验包 **36/36 原验收 & 28/28 已运行新边界/对照全过** | `migrations/017_post_016_integrity_hardening.sql`, `app/notion/sync_engine.py`, `app/notion/schemas.py`, `app/classification/validation_manager.py`, `app/classification/knowledge_manager.py`, `app/memory/memory_manager.py`, `app/security/egress.py`, `app/ai_gateway/cost_control.py`, `app/backup/manager.py`, `app/core/models.py`, `app/core/asset_manager.py`, `app/retrieval/search_engine.py`, `app/mcp/tools.py`, `app/mcp/server.py`, `tests/test_regression_0d1f611_review.py`, `tests/test_database_and_migrations.py`, `tests/test_integration_security_perf_m8.py`, `README.md`, `CHANGELOG.md`, `docs/CHANGELOG.md`, `PROJECT_REPORT.md` | 响应 `PMOS-016-更新复审-0d1f611.md` 全部 7 大类根因问题与 22 条定向边界，彻底解决旧库升级空基线覆盖、同戳过期裁决、反证/精选口径冲突、出站漏字段、数字矩阵预算穿透、伪 3-2-1、简报丢知识、翻页截断、孤儿镜像与半写入问题 |
| 2026-12-25 | 完成 **`0ce30fe` 回归复测报告全部 7 大组合边界缺陷修复与迁移 `016` 落地**：① **P0-01 同时间戳双改防护**：新增非破坏性迁移 `migrations/016_audit_hardening_persistence.sql` 为 `notion_sync_mappings` 持久化 `synced_projection_json` 同步基线，`app/notion/sync_engine.py` 在 pull 与跳过 pull 直接 push 前均比对双方可编辑字段投影，同时间戳双端并发改写一律进 `conflict` 拒绝覆盖；② **P0-02 修订隔离、防借力升格与入口统一**：`validation_records` 持久化 `actor` 与 `promotion_eligible`，聚合计算仅采信独立合格 `passed`，彻底阻断提交者自评后借后续 `partial` 升格 `verified`；`ValidationManager.submit_client_validation` 统一 MCP 与 REST `/api/v1/assets/{id}/validate` 校验规则；`pmos_read` 按 `revision_number` 精确读取记忆/知识历史修订（缺失返回 `revision_unavailable` 绝不串版）；资产读取/简报严格拆分 `version_validation_status`/`version_verified` 与 `curation_status`（`curated_untested` 不再误报 `trust=verified`）；`MemoryManager.is_source_resolvable` 校验 B 级来源可解析性，假来源自动退回 C/D 级且不入底色；③ **P0-03 全字段出站与中文预算硬顶**：升级 `app/security/egress.py` 增加 `redact_local_path`（覆盖 `file:///`、盘符、UNC、上级目录）、`payload_passes_egress` 递归终检、`filter_egress_revisions` 与 `filter_egress_citations`，补齐项目资源/列表/详情、历史修订、引文与 Notion `StorageURI`/`EvidenceURI` 脱敏；`cost_control.py` 优先用 `tiktoken` 或 CJK 1.5x 保守上界估算 Token，18,000 字中文压力样本在余额 `$1.9925` 下发前拦截不穿透 `$2.00`；④ **P0-04 备份真实核验**：`BackupManager.audit_recovery_coverage` 与 `pmos_read` 均复算 CAS 对象 SHA-256（同长度篡改报 `corrupted`），真实检查本地副本存在性与跨介质盘符（同盘三目录或副本离线均不达标 3-2-1）；⑤ **P1-05/06/07 入口、投影、分页、跨进程去重与删标评语保护**：`scripts/run_mcp.py` 委托 `app.cli.mcp_main` 全面支持 `--profile`；修复 `pmos_search(kind="asset")` 标题/摘要字段映射（实库副本 545/545 保留率 100%）；`pmos_brief` 为高相关知识预留席位且 4 核心工具纳入 `agent_activity`；`pmos://guide` 按档位裁剪；`pmos_search` 非资产三类全部真分页并给真实 `matched_total`；`pmos_propose` 持久化至 `mcp_proposal_receipts(client_name, request_id)` 实现跨进程幂等去重；`SearchEngine` 改为通用中文词根分类意图归一（原文优先、空/缺目标类再扩展、分类对齐优先于通用加分，实库副本旧 24 题 24/24、新 24 题 22/24、0 零命中）；外部 MCP 禁止写/改 `user_attitude_note` 且裸词跨维删标直接报错拒绝；⑥ 新增 `tests/test_regression_0ce30fe_audit.py`，全量 **145/145 pytest 通过** + **`workbench/smoke.py` PASS** | `migrations/016_audit_hardening_persistence.sql`, `app/notion/sync_engine.py`, `app/notion/schemas.py`, `app/classification/validation_manager.py`, `app/api/schemas.py`, `app/api/server.py`, `app/memory/memory_manager.py`, `app/security/egress.py`, `app/ai_gateway/cost_control.py`, `app/ai_gateway/gateway.py`, `app/backup/manager.py`, `app/core/models.py`, `app/core/facets.py`, `app/core/asset_manager.py`, `app/retrieval/search_engine.py`, `app/mcp/tools.py`, `app/mcp/server.py`, `app/workbench/activity.py`, `app/workbench/models.py`, `scripts/run_mcp.py`, `tests/test_regression_0ce30fe_audit.py`, `tests/test_asset_user_rating.py`, `tests/test_database_and_migrations.py`, `tests/test_integration_security_perf_m8.py`, `tests/test_v2_mcp_and_memory_api.py`, `README.md`, `docs/FIRST_PRINCIPLES_AND_PLAN.md`, `CHANGELOG.md`, `docs/CHANGELOG.md`, `PROJECT_REPORT.md` | 响应独立回归复测报告（`fa67794 → 0ce30fe`），逐项修复 7 大项全部 20 条组合边界与回归缺口，补齐端到端自动化防退化护栏 |
| 2026-12-25 | 完成 **深度架构与安全审查（P0-01 ~ P0-04 & P1-05 ~ P1-07）全项止血加固与星仪包重建**：① **P0-01 镜像防毁与背书隔离**：`app/notion/sync_engine.py` 实现三方字段级安全合并（超 1900 字正文未改动时逐字节保留、远端修改截断预览直接转冲突拒绝覆写、区分未传与清空 `""`、同时间戳正文变更进分歧队列、循环 `next_cursor` 全量分页、知识正文变更自动重置 `verified` 为 `unverified`），`app/vault/versions.py` 对 Obsidian 改写 B 级记忆与 `verified` 知识阻断自动继承旧出处/背书，`project_update` 回执如实报告 `vault_sync_status`；② **P0-02 防越权自证与可信度闭环**：`MemoryManager` 对空来源 `source_backed` 自动退回 `ai_inferred` 并过滤 `expires_at` 已过期目标，`PMOSMCPTools` 禁止外部直接写/清 `user_rating` 星级、强制 `record_validation` 显式传 `asset_version_id` 与有效证据并支持 `expected_content_hash` 强校验、禁止同一提交者自证直接升格 `verified`、`knowledge_create` 不再把提交者伪造为事实出处；③ **P0-03 统一出站守卫与预算硬上限**：新增 `app/security/egress.py` 统一拦截受限分级与受限词（覆盖 Notion、Brief、MCP 搜索与详情），`app/notion/schemas.py` 脱敏本机绝对路径，未验证知识回传标注 `trust=external`/`use=evidence_only`，`OpenAIProvider`/`GeminiProvider` 显式设 `max_tokens`/`maxOutputTokens`、`gateway.py` 按完整组装 Prompt 预留保守预算并在余额不足前拦断、`PromptManager` 修复 `1.0`/`2.0` schema_version 冲突；④ **P0-04 备份覆盖审计与托管保护**：`BackupManager` 新增 `audit_recovery_coverage()` 与 `protect_reference_assets_to_cas()`，并在 `RestoreReport` 中拆分 `offline_recoverable_versions` 与 `external_only_versions`；⑤ **P1-05/06/07 检索统一、双端同源与极简 MCP 档位**：`facets.py` 补全 6 大分类展示名双向往返与 `expand_tag_category_aliases`，修复旧分类查回 0 命中与知识项目过滤截断假空，`get_project_context` 返回真实 SQL 总数、`knowledge_search`/`memory_search` 默认紧凑摘要、`find_reusable_components` 默认 `curated` 且屏蔽 1★ 避雷；`create_mcp_server` 与 `app/cli.py` 新增 `--profile readonly|core|full`（含 `pmos_brief`/`pmos_search`/`pmos_read`/`pmos_propose` 极简 4 工具）且按 `(profile, permission_level)` 真实过滤暴露面，示例配置降权为最小权限；星仪工作台 `app/workbench/*` 与 `workbench/src/*` 统一复用 `facets.py` 9 大分类与 `curated` 作用域、支持 `remove_tag_ids` 按主键精确删标并校验变动行数（0 行报 409 防假成功）、修复 `.key.small` 宽度裁切并重编 `app/desktop/resources/workbench.rcc`（489 KB）；⑥ 新增 `tests/test_architecture_audit_hardening.py` 并同步测试契约，全量 `pytest` **140/140 通过** + `workbench/smoke.py` **PASS** | `app/security/egress.py`, `app/notion/schemas.py`, `app/notion/sync_engine.py`, `app/vault/versions.py`, `app/memory/memory_manager.py`, `app/classification/validation_manager.py`, `app/classification/knowledge_manager.py`, `app/ai_gateway/prompts.py`, `app/ai_gateway/cost_control.py`, `app/ai_gateway/gateway.py`, `app/ai_gateway/openai_provider.py`, `app/ai_gateway/gemini_provider.py`, `app/backup/manager.py`, `app/core/facets.py`, `app/core/models.py`, `app/core/asset_manager.py`, `app/retrieval/search_engine.py`, `app/mcp/permissions.py`, `app/mcp/tools.py`, `app/mcp/server.py`, `app/cli.py`, `config/mcp_examples/*`, `app/workbench/*`, `workbench/src/*`, `app/desktop/resources/workbench.rcc`, `tests/test_architecture_audit_hardening.py`, `tests/test_mcp.py`, `tests/test_asset_user_rating.py`, `tests/test_facets_and_ai_calling.py`, `CHANGELOG.md`, `docs/CHANGELOG.md`, `PROJECT_REPORT.md` | 响应外部深度代码架构与安全审查报告，彻底修复 P0 级正文截断、可信度自证、受限出站与脱盘恢复盲区，以及 P1 级检索漏报、星仪双端割裂与 MCP 暴露面过大问题 |
| 2026-12-24 | 新增 **资产多维分类标签体系（手工+AI 协同）与 PMOS 服务端内置 Skill Hub**：① 在 `app/core/facets.py` 定义 6 大标准标签分类（`project` 项目 / `type` 类型 / `issue` 问题与Bug / `solution` 解决方法 / `topic` 主题技术 / `general` 通用），支持中英文前缀（如 `项目:xxx`、`类型:bug`、`问题:xxx`、`解法:xxx`）解析、格式化、空标签提示 `build_tagging_hint` 及 `pmos://taxonomy` 全库 `tag_catalog` 词典输出；② 新增 `app/mcp/builtin_skills.py` 将 4 套 PMOS 专属操作技能（`tagging-and-writing`、`asset-retrieval`、`inbox-curator`、`memory-steward`）原生托管于 PMOS MCP 服务端，并通过 `FastMCP(instructions=...)`、只读资源 `pmos://skills` & `pmos://skills/{skill_name}` 与 3 个 MCP Prompts（`pmos_log_bug_fix`、`pmos_curate_inbox`、`pmos_memory_review`）下发——任意 Agent 接入 PMOS 即可直接调用，无需在各客户端重复安装 PMOS Skill；③ 升级 `app/core/asset_manager.py`（`remove_tags`/`set_tags`/`list_tag_catalog` + FTS5 同步与审计）、`app/retrieval/search_engine.py`（兼容 `分类:标签` 与纯标签筛选）、`app/mcp/tools.py` & `app/mcp/server.py`（保持 39 工具不变，新增 `remove_tags`/`replace_tags`、`knowledge_create(tags=...)`、敏感标签拦截与空标签 `tagging_hint`）及 `app/api/*`（新增 `POST /api/v1/assets/{id}/tags` 与 `GET /api/v1/tags/catalog`）；④ 升级 PySide6 桌面端 `app/desktop/views/assets.py`（新增内联「标签分类」彩色流式芯片编辑卡、分类下拉+已有标签联想、逗号多贴、快捷一键贴标、点击筛选与点 × 删除，并修复第 0 行原地刷新重载问题）与 Web 工作台 `app/workbench/*` / `workbench/src/lightbox.tsx`；⑤ 更新 `docs/AI_AGENT_PLAYBOOK.md`、`CHANGELOG.md` 并新增 `tests/test_asset_tagging_and_builtin_skills.py`，全量 `pytest` **135/135 通过** | `app/core/facets.py`, `app/mcp/builtin_skills.py`, `app/core/asset_manager.py`, `app/retrieval/search_engine.py`, `app/mcp/tools.py`, `app/mcp/server.py`, `app/api/schemas.py`, `app/api/server.py`, `app/desktop/service_bridge.py`, `app/desktop/views/assets.py`, `app/workbench/models.py`, `app/workbench/assets.py`, `workbench/src/lightbox.tsx`, `docs/AI_AGENT_PLAYBOOK.md`, `CHANGELOG.md`, `docs/CHANGELOG.md`, `tests/test_asset_tagging_and_builtin_skills.py`, `tests/test_facets_and_ai_calling.py`, `PROJECT_REPORT.md` | 响应用户需求：实现资产多维贴标分类（支持项目/bug/问题/解法等手动与 AI 协同打标），并将 PMOS 专属 Skill 收拢至服务端原生下发，消除多 Agent 重复内置 Skill 成本 |
| 2026-12-23 | 新增 **资产 1~5 星主观权重评分与态度评语全链路**：① 新增非破坏性迁移 `migrations/015_asset_user_rating.sql` 为 `assets` 表增加 `user_rating`（1~5 星 / NULL 未评）、`user_attitude_note`（态度评语）与 `rated_at` 索引；② 在 `app/core/facets.py`、`app/core/models.py`、`app/core/fts_sync.py`、`app/core/asset_manager.py` 实现 5 档权重语义（1★避雷弃用~5★主力首选）、`rate_asset` 专职方法与 `asset.rate` 审计及态度评语同步入 FTS5；③ 升级 `app/retrieval/search_engine.py` 实现高分显著提权（5★ `+24` / 4★ `+12`）、低分降权（2★ `-12` / 1★ `-45` 但不隐藏并打 `user_caution_avoid` 标记）、`min_user_rating`/`only_rated`/`sort_by="rating"` 及中文态度评语检索；④ 升级 `app/mcp/tools.py`、`app/mcp/server.py`（保持 39 工具零增删，`search_assets`/`get_asset`/`get_asset_usage_guide`/`find_reusable_components` 透出评分/评语/避雷警示，`register_asset`/`update_asset_metadata` 支持按用户口头表态代记并拦截敏感词）及 `app/api/*`（新增 `POST /api/v1/assets/{asset_id}/rating`）；⑤ 升级 PySide6 桌面端 `app/desktop/views/assets.py`（新增权重评分列、「4★+ 优选」「已评分」快捷集合、「我的评分优先」排序、右侧「概览与说明」顶部内联 6 档星级+评语编辑卡及 AI 引用串评分标记）与 Web 工作台 `app/workbench/*` / `workbench/src/lightbox.tsx`；⑥ 同步更新 `docs/AI_AGENT_PLAYBOOK.md`、`docs/MCP_DESIGN.md`、`CHANGELOG.md` 并新增 `tests/test_asset_user_rating.py`，全量 `pytest` **132/132 通过** | `migrations/015_asset_user_rating.sql`, `app/core/models.py`, `app/core/facets.py`, `app/core/fts_sync.py`, `app/core/asset_manager.py`, `app/retrieval/search_engine.py`, `app/mcp/tools.py`, `app/mcp/server.py`, `app/api/schemas.py`, `app/api/server.py`, `app/desktop/service_bridge.py`, `app/desktop/views/assets.py`, `app/desktop/theme.py`, `app/workbench/models.py`, `app/workbench/assets.py`, `workbench/src/lightbox.tsx`, `docs/AI_AGENT_PLAYBOOK.md`, `docs/MCP_DESIGN.md`, `CHANGELOG.md`, `docs/CHANGELOG.md`, `tests/test_asset_user_rating.py`, `PROJECT_REPORT.md` | 按用户需求新增资产权重评分与态度评语，让本人对每个文件的偏好与避雷态度直达前端与 AI 检索排序 |
| 2026-12-23 | 落地 **「先 AI，再我」资产分级分类体系与 AI 友好调用层（Phase 1 + Phase 2）**：① 新增 `app/core/facets.py` 统一定义 3 大作用域（`curated` 核心精选 / `ppt_library` PPT 模板索引库 / `all`）与 9 大互斥中文业务分类（独立拆分 `paper_chart` 科研论文图例，自动纠偏历史错标为 `image` 的 `.svg`）及 AI 精简投影 `compact_search_item`；② 扩展 `SearchQuery`/`SearchResponse` 与 `app/retrieval/search_engine.py` 支持 `scope`/`facet`/`any_tags`/`exclude_tags`/`sort_by`、轻量分页仅水合当前页及全量分面统计；③ 升级 `app/mcp/tools.py` 与 `app/mcp/server.py`（保持 39 工具向后兼容，新增 `search_assets` 三级投影 `view='counts'\|'index'\|'full'`、智能 `hint` 与 4 个只读 MCP Resources：`pmos://guide` / `pmos://taxonomy` / `pmos://profile/brief` / `pmos://projects/active`，实库 `counts` 节省 98.2%、`index` 节省 65.5% 字符）；④ 升级 `DesktopServiceBridge.browse_assets` 与 `app/desktop/views/assets.py`（默认聚焦 `curated` 534 条、隔离 2,872 条大宗模板、左侧 9 大分类树、动态二级标签条、智能集合、每页 60 条真分页与「复制给 AI」引用按钮）；⑤ 新增 `docs/FIRST_PRINCIPLES_AND_PLAN.md`、`docs/AI_AGENT_PLAYBOOK.md` 并同步更新 `docs/MCP_DESIGN.md`；⑥ 新增 `tests/test_facets_and_ai_calling.py`，全量 `pytest` **128/128 通过** | `app/core/facets.py`, `app/core/models.py`, `app/retrieval/search_engine.py`, `app/mcp/tools.py`, `app/mcp/server.py`, `app/desktop/service_bridge.py`, `app/desktop/views/assets.py`, `docs/FIRST_PRINCIPLES_AND_PLAN.md`, `docs/AI_AGENT_PLAYBOOK.md`, `docs/MCP_DESIGN.md`, `tests/test_facets_and_ai_calling.py`, `PROJECT_REPORT.md` | 落实用户「先 AI 再我」第一要义，解决 3,406 条资产下大宗模板淹没核心资产、前端 400 条截断及 AI 检索返回体过大痛点 |
| 2026-12-20 | 发布 **Project Memory OS `v2.1.0`**（重写 GitHub 门面文档与更新日志 + Windows 独立安装包与便携版分发体系）：① 统一升级版本号至 `2.1.0`（`pyproject.toml`、`app/__init__.py`、`app/core/config.py`、`config/settings.yaml`）；② 在 `app/core/config.py`、`app/desktop/icons.py`、`app/cli.py` 适配冻结打包运行路径（安装版隔离至 `%LOCALAPPDATA%\ProjectMemoryOS` 且卸载保留数据，便携版通过 `PORTABLE_MODE` 随目录运行，自动回退只读内置 `migrations/` 并补齐 `pmos` 统一多命令入口）；③ 新增 `packaging/`（`entry_desktop.py`、`entry_cli.py`、`pmos.spec`、`pmos_installer.iss`）与 `scripts/build_release.ps1`（含零数据库/零密钥纯净度门禁与 SHA-256 生成），产出 `ProjectMemoryOS-v2.1.0-win64-setup.exe`（39.37 MB）与 `ProjectMemoryOS-v2.1.0-win64-portable.zip`（63.56 MB），并在独立沙盒中完成便携解压、静默安装、隔离建库、离屏 GUI 启动与静默卸载留数全链路实测；④ 全面重写根目录 `README.md` 与 `CHANGELOG.md`（同步 `docs/CHANGELOG.md`），新增 `tests/test_packaging_runtime.py`，全量 `pytest` **81/81 通过**并发布 GitHub Release `v2.1.0` | `pyproject.toml`, `app/__init__.py`, `app/core/config.py`, `app/desktop/icons.py`, `app/cli.py`, `config/settings.yaml`, `.gitignore`, `packaging/*`, `scripts/build_release.ps1`, `tests/test_packaging_runtime.py`, `tests/test_integration_security_perf_m8.py`, `README.md`, `CHANGELOG.md`, `docs/CHANGELOG.md`, `PROJECT_REPORT.md` | 按用户要求重写 GitHub README 与更新日志，并正式发行 Windows 图形化安装向导与绿色便携版安装包 |
| 2026-12-18 | 完成 **PySide6 桌面端 Phase B1「温润笔记感」精修、三端自动同步与灾备组件开发，以及全项运维修复**：① 修复 `app/notion/sync_engine.py` 假性冲突 Bug（新增 `_parse_iso_utc` / `_is_remote_edited_after_baseline`，解决 Notion 整分钟截断时间与本地微秒同步基准字符串比较误报冲突的问题）并补充回归单测；② 通过 PEP 562 延迟导入重构 `app/core/__init__.py` 与 `app/storage/cas.py` 消除独立导入循环依赖；③ 升级 `app/automation/scheduler.py`、`app/core/container.py` 与 `app/desktop/service_bridge.py`，支持 Obsidian Vault 双向同步、Notion 云端镜像、D 盘加密备份三端独立开关、周期持久化、并发防重入队列、60 秒低频自动巡检及任务结果自动回写；④ 新增 `app/desktop/widgets_autosync.py`（`AutoSyncBackupWidget`）嵌入仪表盘右侧，支持三端状态点监控、开关/周期实时调整、单项立即触发与一键全同步；⑤ 落地 B1 视觉精修：新增 17 枚线性 SVG 图标、`app/desktop/nav_delegate.py`（5 组分组导航 + 智能检索第 2 位 + 运维折叠 + 计数徽章）、`app/desktop/rich_text.py`（Qt `QTextBrowser` 兼容 4px 语义色边卡片与时间线）、`widgets.py`（`Avatar` / `ClosenessDots` / `SegmentedControl` / `DistributionBar` / `Toast` + `notify()` / 16:10 高 DPI 预览），重构 `main_window.py`、`dashboard.py`、`people.py`（拆分 `people_dialogs.py`）、`memories.py`、`assets.py`；⑥ 同步 Obsidian Vault 与生成最新 D 盘加密备份（`db=ok`），新增 `tests/test_auto_sync_suite.py`，全量 `pytest` **78/78 通过**并完成 4 大核心页离屏实景截图验收 | `app/notion/sync_engine.py`, `app/core/__init__.py`, `app/storage/cas.py`, `app/automation/scheduler.py`, `app/core/container.py`, `app/desktop/service_bridge.py`, `app/desktop/nav_delegate.py`, `app/desktop/rich_text.py`, `app/desktop/widgets.py`, `app/desktop/widgets_autosync.py`, `app/desktop/theme.py`, `app/desktop/main_window.py`, `app/desktop/views/dashboard.py`, `app/desktop/views/people.py`, `app/desktop/views/people_dialogs.py`, `app/desktop/views/memories.py`, `app/desktop/views/assets.py`, `app/desktop/resources/icons/*.svg`, `tests/test_notion_sync.py`, `tests/test_auto_sync_suite.py`, `PROJECT_REPORT.md` | 按用户选定的 B1「温润笔记感」方案完成桌面端 Phase B 精修，补齐三端自动同步与备份组件，并根治运维排查发现的 Notion 假性冲突与备份滞后问题 |
| 2026-12-18 | 完成 **Git 首次归档前全量脱敏与仓库通用化**：① 强化 `.gitignore` 规则（新增 `*.db` / `*.db-wal` / `*.db-shm` / `*.sqlite*` / `*.pmosbak.enc` / `*.manifest.json`，并将本机个人导入脚本与本地交接/审计草稿留在本地不入库）；② 全面脱敏配置示例、说明文档与汇报记录中的本机绝对路径、用户名、外部工作空间名称与真实备份文件名；③ 通用化 UI 占位提示、Vault 主题星团关键词、视觉策展说明与测试用例中的个人示例词，并将 12 个测试文件中的模拟密钥字面量改为等效字符串拼接以避免静态扫描误报；④ 全量零泄露复核（0 真实密钥/邮箱/手机号/禁止路径命中）与全量 `pytest` 回归通过后推送至 GitHub 私人仓库 | `.gitignore`, `app/desktop/views/assets.py`, `app/desktop/views/search.py`, `app/desktop/views/people.py`, `app/discovery/visual_curator.py`, `app/retrieval/search_engine.py`, `app/vault/vault_manager.py`, `config/mcp_examples/*`, `docs/*.md`, `scripts/search_assets.py`, `tests/*.py`, `README.md`, `PROJECT_REPORT.md` | 按用户要求在上传至 GitHub 私人仓库前完成全仓库彻底脱敏与防泄露保护 |
| 2026-12-18 | 完成 **PySide6 桌面端视觉改版 Phase A（方案 B「暖灰纸感工作站」）**：① 新增 `app/desktop/tokens.py`（`Palette` 冻结 dataclass，默认启用 `PALETTE_WARM_PAPER`：暖底 `#F5F3EF`、实色暖灰侧栏 `#EDEAE4`、纸白卡 `#FFFDF9`、墨蓝主色 `#2F4A8A` 及低饱和语义色，保留 `PALETTE_PORCELAIN` 备用）与 `app/desktop/icons.py`（高 DPI SVG 渲染与缓存）及 4 个线性 SVG 图标（`check_white` / `chevron_down` / `refresh` / `search`）；② 重写 `app/desktop/theme.py`（`build_stylesheet()` 工厂函数并保留 `APP_STYLESHEET` 兼容），补齐滚动条、`:disabled`、分割条、复选框、下拉箭头、下划线 Tab、徽章、进度条、菜单与纸面层级样式，修复卡片内 `QTabBar` / `QTabWidget` 透明底继承与表格角落白块；③ 升级 `app/desktop/widgets.py`：新增 `StatusDot`、`Badge`，改造 `MetricCard` 去除彩虹数字改为 8px 语义色点（保持原构造签名兼容），表头默认左对齐且隐藏竖线，SVG 预览按 `devicePixelRatioF()` 渲染；④ 升级 `app/desktop/main_window.py`：暖灰 232px 侧栏（展示 28px D1 星盘图标与「记忆星盘」标题 + 底部状态点）、纸白浮起选中卡、56px 顶栏（新增搜索触发按钮与图标刷新按钮）、`Ctrl+K` / `Ctrl+R` 全局快捷键，保留 15 项 `NAV_ITEMS` 原顺序与全部测试依赖属性；⑤ 统一全部 15 个视图外边距为 `(24, 20, 24, 20)`，将散落的 21 处内联 `setStyleSheet` 与旧 `MetricCard` 硬编码 Hex 替换为语义 `objectName`/名称（`setStyleSheet` 从 22 降至 1，`#161E2E` 零残留）；⑥ 全量 `pytest` **75/75 通过**，完成离屏截图视觉复验 | `app/desktop/tokens.py`, `app/desktop/icons.py`, `app/desktop/resources/icons/*.svg`, `app/desktop/theme.py`, `app/desktop/widgets.py`, `app/desktop/main_window.py`, `app/desktop/views/*.py`, `PROJECT_REPORT.md` | 按用户选定的方案 B「暖灰纸感工作站」落地 `FRONTEND_HANDOFF.md` / 前端评审报告 Phase A，消除品牌割裂与彩虹 KPI 视觉噪音 |
| 2026-12-18 | 新增 **人际关系表（Personal CRM）与互动时间线**：① 新增非破坏性迁移 `migrations/007_people_crm_and_interactions.sql` 扩展既有 `people_entities` 预留表（新增昵称、关系圈子、亲密度 1–5、软归档状态、初识场景/日期、最近联系、生日、联系备注、喜欢什么、雷区/忌讳、性格特点、工作协作偏好、沟通风格、标签、关联记忆与 Vault 校验和），并新增 `people_fts` 中文全文索引与 `person_interactions` 互动记录表；② 新增 `app/memory/people_manager.py`（`PeopleManager`：CRUD、中英文圈子解析、FTS5 + 中文无空格子串组合检索、互动记录自动刷新最近联系日期、明文密钥拦截与软归档）并接入 `MemoryOSRuntime`；③ 升级 `app/vault/vault_manager.py` 支持导出至 Obsidian `04-People/`（含 `aliases` 防幽灵节点、项目/记忆双链与互动时间线）、首页摘要及 `07-Relations/星团-人际关系网.md`；④ 新增 5 个跨 AI MCP 工具（`people_search` / `people_read` / `people_create` / `people_update` / `people_add_interaction`，工具总数 `34 → 39`）；⑤ 新增 PySide6 桌面端第 15 个导航视图 `app/desktop/views/people.py`（KPI 指标卡、多维筛选总表、人物画像卡片、互动时间线与 3-Tab 编辑弹窗，严格经 `DesktopServiceBridge` 零直连 SQL）；⑥ 新增 `tests/test_people_crm.py` 并更新相关测试断言，7 套关联测试 **26/26 通过** | `migrations/007_people_crm_and_interactions.sql`, `app/memory/people_manager.py`, `app/core/container.py`, `app/vault/vault_manager.py`, `app/mcp/permissions.py`, `app/mcp/tools.py`, `app/mcp/server.py`, `app/desktop/service_bridge.py`, `app/desktop/views/people.py`, `app/desktop/main_window.py`, `app/desktop/views/agent_mcp.py`, `tests/test_people_crm.py`, `tests/test_*.py`, `PROJECT_REPORT.md` | 按用户要求在系统中新增人际关系表，用于记录遇见的人及其喜好、特点与工作偏好 |
| 2026-12-17 | 安装启用 Obsidian 3D 星空图谱插件 **Galaxy View (`v0.7.0`)** 并完成知识/记忆/项目跨实体语义串联与 Vault 双链升级：经 PMOS 写入 5 条有据知识关系（孤立知识节点 `3 → 0`，权威图谱边 `9 → 17`）与 6 组核心记忆关联；升级 `app/vault/vault_manager.py` 为全部知识/记忆/项目笔记自动生成 `aliases` 消除 Obsidian 幽灵节点、将 `source_project` 与 `related_memory_ids` 渲染为真实 `[[双向链接]]` 并自动维护 3 个主题星团索引页（`07-Relations/星团-*.md`）；全量同步后 Vault 达 75 篇笔记、212 条双链（原 69 条）、0 冲突，`tests/test_v2_core_vault_wiki_memory.py` 4/4 通过 | `app/vault/vault_manager.py`, `data/vault/.obsidian/plugins/galaxy-view/*`, `data/vault/.obsidian/community-plugins.json`, `data/vault/07-Relations/星团-*.md`, `PROJECT_REPORT.md` | 按用户要求在 Obsidian 中启用 3D Galaxy View 并将项目、知识与个人长期记忆串联成多星团结构 |
| 2026-12-16 | 升级桌面快捷方式与客户端专属图标为 **D1「瓷白四色流光星盘」**（借鉴 Google/Gemini 四色光谱与极简星盘几何）：新增 `scripts/generate_desktop_icon.py` 输出永久矢量母版 `pmos.svg`、256px 预览 `pmos_256.png` 与 7 档光学调优 `pmos.ico`；增强 `scripts/create_desktop_shortcut.ps1` 自动调用 Win32 `SHChangeNotify` 刷新图标缓存；同步将 Project Memory OS 本体项目、3 项高复用资产与架构实践知识写入 PMOS | `scripts/generate_desktop_icon.py`, `app/desktop/resources/pmos.*`, `scripts/create_desktop_shortcut.ps1`, `PROJECT_REPORT.md` | 按用户选定的 D1 视觉方案打造主题一致的多分辨率桌面快捷方式图标并将本项目沉淀进 PMOS |
| 2026-12-16 | 完成 **跨 AI 记忆协作闭环落地（Codex MCP + 双端全局记忆规则 + 2 套 PMOS 2.0 专属 Skill 入库 + ChatGPT 提示词指南）**：① 备份并更新 `~\.codex\config.toml` 正式接入 `[mcp_servers.project-memory-os]`（TOML 校验通过），同步更新 `config/mcp_examples/codex_mcp.toml`；② 备份并在 Antigravity 全局规则 `~\.gemini\config\GEMINI.md` 与 Codex 全局指令 `~\.codex\AGENTS.md` 追加「跨对话按需主动查/受控写与防幻觉溯源红线」约定；③ 编写并双端部署（Antigravity + Codex）两套 PMOS 2.0 专属技能：`pmos-inbox-curator`（`00-Inbox/` 剪藏四象限筛选、去重、MCP 落库与 Frontmatter 防重回写）与 `pmos-memory-steward`（3 分钟底色建档、高信噪比记忆治理、日报/周报复盘与备份/断链/插件巡检），并通过 `scripts/import_custom_skills.py` 正式登记入 PMOS 资产库（总计 370 条 `verified` 资产 + 更新技能速查总表与 Obsidian Vault）；④ 交付 `docs/CHATGPT_PROMPT_AND_SETUP.md`（零配置便携协议版、进阶直连版与冷启动 5 问破冰词） | `scripts/import_custom_skills.py`, `config/mcp_examples/codex_mcp.toml`, `docs/CHATGPT_PROMPT_AND_SETUP.md`, `README.md`, `PROJECT_REPORT.md`（及本机 `~/.codex/config.toml`, `~/.codex/AGENTS.md`, `~/.gemini/config/GEMINI.md`, 双端 `skills/pmos-inbox-curator` & `skills/pmos-memory-steward`） | 落实用户关于 `00-Inbox/` 提炼 Skill、长期记忆治理 Skill、ChatGPT 提示词、Codex MCP 接入与双端自动检索全局规则的全部落地要求 |
| 2026-12-16 | 完成 **Project Memory OS 2.0（`v2.0.0`，Phase 0–Phase 5 全阶段升级）**：Phase 0 产出 `PROJECT_AUDIT.md` 并完成升级前加密备份；Phase 1 产出 5 份 2.0 架构/迁移/API/MCP/Schema 设计文档；Phase 2 落地非破坏性迁移 `006`、多源摄取层 `app/ingestion/*`（PDF/DOCX/PPTX/XLSX/网页/聊天/历史项目）、外部官方 AI 网关 2.0（5 类认知任务 + 运行时切模型，无本地大模型）、知识库 2.0（修订回滚/7 类证据关系/冲突台）与 `app/graph/*`、个人知识模型 `app/memory/*`（5 子模块/A-D 分级与防自动升级红线/高敏审批/回滚/日报周报）、Obsidian 9 目录双向同步 `app/vault/*`、9 步 LLM Wiki `app/wiki/*` 与低风险自动化 `app/automation/*`；Phase 3 升级 FastMCP 至 34 工具与 FastAPI `/api/v1` 全量 2.0 统一记忆接口；Phase 4 升级 Notion 受控双向推拉与冲突裁决、PySide6 桌面端扩展至 14 视图（新增个人记忆中心、交互式矢量图谱画布、Agent/MCP/Vault/复盘/自动化面板与脱敏日志查看器）；Phase 5 完成 72/72 自动化测试、生产库 `001`–`006` 无损迁移、45 篇 Vault 笔记落盘、升级后加密备份与隔离灾难恢复演练，并补齐全套交付文档 | `migrations/006_personal_memory_os_v2.sql`, `app/ingestion/*`, `app/memory/*`, `app/vault/*`, `app/wiki/*`, `app/graph/*`, `app/automation/*`, `app/ai_gateway/*`, `app/classification/knowledge_manager.py`, `app/core/*`, `app/mcp/*`, `app/api/*`, `app/notion/*`, `app/desktop/*`, `config/*`, `pyproject.toml`, `app/__init__.py`, `tests/test_v2_*.py`, `PROJECT_AUDIT.md`, `docs/*`, `README.md`, `PROJECT_REPORT.md` | 按用户 16 页《Project Memory OS 2.0》总体规划书，将系统从跨项目资产管理工具非破坏性升级为跨 AI 共享的个人记忆与认知操作系统 |
| 2026-12-16 | 升级 **备份位置默认 D 盘且支持自定义选择**：`config/settings.yaml` 默认 `backups_dir` 设为 `D:\ProjectMemoryOSBackups`（`app/core/config.py` 新增 `suggest_default_backups_dir` 与无 D 盘优雅回退）；`BackupManager` 新增 `target_dir` 单次定向备份、`set_default_backup_dir` 持久化切换默认位置（保留注释并拦截系统核心目录）；桌面端「备份中心」新增「更改默认位置...」「备份到指定位置...」原生文件夹选择按钮及按选中行直达文件所在目录；`pmos-backup create` 与 `scripts/backup_tool.py` 新增 `-o/--output-dir` 参数；通过 11 项配置/备份/桌面专项测试并在 `D:\ProjectMemoryOSBackups` 实测生成经核验加密归档（`db=ok, files=16`） | `config/settings.yaml`, `app/core/config.py`, `app/backup/manager.py`, `app/core/container.py`, `app/desktop/service_bridge.py`, `app/desktop/views/backups.py`, `app/cli.py`, `scripts/backup_tool.py`, `tests/test_backup_and_recovery.py`, `tests/test_desktop.py`, `PROJECT_REPORT.md` | 按用户要求将默认备份迁移至 D 盘，并支持图形化/命令行自由选择备份保存位置 |
| 2026-12-16 | 按“解决什么问题”完成 **8 个自建 AI 技能与 2 个核心配套脚本** 幂等导入及 Notion 同步：新增 `scripts/import_custom_skills.py`，严格只读保护原 Skill 文件并留存 CAS 防丢快照，全部 10 项资产完成真实 YAML/附属文件/`py_compile` 核验并标记 `verified`，建立 `PART_OF` 关联与知识库《按问题速查：我自建的8个AI技能各自解决什么痛点》，同步写入 Notion 对应四库（累计 86 页映射）；总库更新至 39 项目 / 368 资产 / 1 知识 / 16 数据源 | `scripts/import_custom_skills.py`, `PROJECT_REPORT.md` | 按用户要求将定制编写的 Skills 导入资产库，并以“它解决什么问题”直觉中文命名 |
| 2026-12-16 | 新增 **Windows 桌面一键快捷方式与专属应用图标**：生成多分辨率图标 `app/desktop/resources/pmos.ico`（16–256 px）；新增 `scripts/launch_desktop.vbs`（动态解析 `.venv\pyvenv.cfg` 中原生 GUI `pythonw.exe`，彻底解决 `uv` 跳板拉起 `conhost.exe` 弹黑框的问题）与 `scripts/create_desktop_shortcut.ps1`；增强 `scripts/run_desktop.py` 与 `app/cli.py`（自动挂载 `.venv`、统一窗口/任务栏 `AppUserModelID` 与图标、启动异常写入日志并弹窗提示）；已在桌面生成 `%USERPROFILE%\Desktop\Project Memory OS.lnk` 并模拟双击实测通过（窗口可见、0 个 `conhost.exe`、优雅退出无残余进程） | `app/desktop/resources/pmos.ico`, `scripts/launch_desktop.vbs`, `scripts/create_desktop_shortcut.ps1`, `scripts/run_desktop.py`, `app/cli.py`, `PROJECT_REPORT.md` | 满足用户“在桌面生成便捷打开快捷方式”需求，并提供无黑框、专属图标与异常可视化体验 |
| 2026-12-16 | 完成 **Antigravity / GitHub / Notion 三端实连打通**：Antigravity MCP（`~/.gemini/config/mcp_config.json`）实景握手并可同时检索 358 视觉资产与刚同步的 GitHub 私有项目；经用户授权通过 Windows DPAPI 导入 `gh` 凭据并成功只读同步 `<your-github-username>` 全部 12 个 GitHub 仓库（8 公开 + 4 私有，0 失败）自动关联建档为 38 个项目与 13 个注册源；在 Notion `<your-notion-workspace>` 创建根页面及 6 个带彩色选项的标准镜像数据库，完成 71 条真实页面写入（38 项目 + 13 数据源 + 20 精选核心资产）并落库本地 `notion_sync_mappings` 防重映射 | `app/github/client.py`, `app/core/container.py`, `config/mcp_examples/antigravity_mcp.json`, `scripts/connect_integrations.py`, `PROJECT_REPORT.md` | 按用户要求完成 Antigravity、Notion 与 GitHub 三方实连与首批真实数据镜像同步 |
| 2026-12-16 | 完成 **M8（Hardening & Release，v1.0.0 正式收官）**：新增 `DiagnosticService`（健康诊断、12 步首次运行就绪清单、二次脱敏诊断包导出）并接入 REST API 与桌面端；加固日志脱敏规则（覆盖 `pmos_*` / `Bearer` / `authorization` / PEM 并消除元数据键误伤）；升级版本至 `1.0.0` 并新增 `app/cli.py`（7 个 `pmos-*` CLI）、`scripts/install.ps1`、`scripts/start.ps1`、`scripts/doctor.py`；新增 M8 端到端集成/安全零泄露/500 资产性能/新装测试套件（全量 63/63 通过）；补齐 `SECURITY.md`、`GITHUB_SETUP.md`、`OPENAI_SETUP.md`、`GEMINI_SETUP.md`、`TROUBLESHOOTING.md` 并全面同步全部 14 份文档 | `app/core/diagnostics.py`, `app/core/logging_config.py`, `app/core/container.py`, `app/api/server.py`, `app/desktop/service_bridge.py`, `app/desktop/views/settings.py`, `app/cli.py`, `pyproject.toml`, `config/settings.yaml`, `scripts/install.ps1`, `scripts/start.ps1`, `scripts/doctor.py`, `tests/test_integration_security_perf_m8.py`, `docs/*.md`, `README.md`, `PROJECT_REPORT.md` | 按主规范完成 M8 系统加固、打包安装启动与最终发布验收 |
| 2026-12-16 | 完成 M7（Notion 六库云端镜像同步 & 3-2-1 加密备份恢复）：新增迁移 005、`app/notion/*`、`app/backup/*`、`scripts/backup_tool.py`、`docs/NOTION_SETUP.md`、`docs/BACKUP_AND_RECOVERY.md`，通过 59/59 全量测试及生产库首份加密校验备份 | `migrations/005_notion_and_backup.sql`, `app/notion/*`, `app/backup/*`, `scripts/backup_tool.py`, `tests/test_notion_sync.py`, `tests/test_backup_and_recovery.py` | 按主规范交付 M7 云端镜像同步与 3-2-1 加密灾备闭环 |
| 2026-12-16 | 完成 M6（Windows 桌面端客户端，PySide6-Essentials）：实现 `DesktopServiceBridge`、11 大中文导航视图、位图/GIF/SVG/安全文本预览与可见错误横幅，通过 55/55 测试与实景渲染验收 | `app/desktop/*`, `scripts/run_desktop.py`, `tests/test_desktop.py` | 按主规范交付 M6 原生 Windows 桌面管理客户端 |
| 2026-12-16 | 完成 M5（MCP Server、本地 REST API 与持久化后台任务系统）：迁移 004、`BackgroundJobManager`、FastAPI `/api/v1`、FastMCP 19 工具与 4 级权限、`docs/MCP_SETUP.md`；52/52 测试全过 | `migrations/004_background_jobs_and_mcp.sql`, `app/core/job_manager.py`, `app/api/*`, `app/mcp/*`, `docs/MCP_SETUP.md`, `tests/test_jobs.py`, `tests/test_api.py`, `tests/test_mcp.py` | 交付 M5 多客户端共享底座与后台任务调度系统 |
| 2026-12-16 | 完成 M3（统一 AI 网关、DPAPI 凭据、预算与重试）与 M4（敏感筛查、6 维评估、版本级验证、知识库与 7 阶段自动归档）；36/36 测试全过 | `migrations/003_ai_gateway_and_archiving.sql`, `app/security/*`, `app/ai_gateway/*`, `app/classification/*` | 完成 M3 与 M4 核心能力闭环 |
| 2026-12-16 | 增强中文无空格组合词检索，完成 `D:\VisualAssetLibrary`（358 资产 + 7 份说明文档）归档入库与 M2 发现模块交付 | `app/retrieval/search_engine.py`, `app/discovery/*`, `app/github/*`, `scripts/curate_personal_visual_assets.py`, `scripts/search_assets.py` | 完成用户个人历史视觉资产中文归档与 M2 发现引擎 |
| 2026-12-16 | 完成 M1（Core Foundation）数据库、迁移、CAS、不可变版本、Phase 1 检索及 21 项单元测试 | `app/core/*`, `app/storage/*`, `migrations/001_initial_schema.sql`, `config/*.yaml` | 交付 M1 核心权威记录底座 |
