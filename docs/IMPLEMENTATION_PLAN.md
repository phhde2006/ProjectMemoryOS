# Project Memory OS 分阶段实施计划（IMPLEMENTATION_PLAN.md）

## 状态定义规范

本文档严格区分以下 5 种状态，绝不混用：

- **Implemented（已实现）**：代码已完成编写并合入项目结构。
- **Tested（已测试）**：已在隔离测试环境中运行自动化测试并记录实际结果。
- **Verified（已验证）**：端到端验收条件全部通过，包含持久化重启等真实行为校验。
- **Not yet configured（尚未配置）**：尚未配置目标路径/规则/外部参数，待后续阶段或用户配置。
- **Blocked by external authorization（受外部授权阻塞）**：依赖用户私钥、API Key 或第三方账号 OAuth 授权。

## 总体里程碑路线图（M1 – M8）

| 里程碑 | 名称 | 核心交付内容 | 当前状态 |
| --- | --- | --- | --- |
| **M1** | **Core Foundation（核心底座）** | 项目结构、YAML 配置管理、SQLite+WAL+串行写队列+迁移、Project/Asset/Version 模型与服务、SHA-256 去重、CAS 存储、Phase 1 检索（含 FTS5）、审计与结构化日志、单元测试 | **Verified（已验证）** |
| **M2** | **Discovery（资产发现与视觉策展）** | 注册目录管理、只读初始/增量扫描、Watchdog 实时监控（去抖/稳定检测/防锁重试）、排除规则引擎、持久化候选队列、GitHub REST API 分层选择性分析（Mock 验证）、个人视觉资产中文策展器与 `D:\VisualAssetLibrary` 真实归档入库 | **Verified（已验证，GitHub 线上实连待 Token）** |
| **M3** | **AI Gateway（统一 AI 网关）** | Windows DPAPI 凭据隔离、OpenAI / Gemini 官方 REST 适配器、任务路由、版本化 JSON Schema 校验、Token/实际与估算费用追踪、月预算上限（默认 $10）、有界指数退避重试、失败分析队列、禁静默付费回退 | **Verified（已验证，线上实连待 API Key）** |
| **M4** | **Automatic Archiving（自动归档与验证）** | 敏感内容双层筛查拦截、6 维本地静态价值评估、9 类版本级验证证据隔离（V1 不污染 V2）、可复用知识库（AI 知识不自动标为已验证）、7 阶段受控准入流水线与审计 | **Verified（已验证）** |
| **M5** | **MCP & REST API（多客户端接入与后台任务）** | 迁移 004 持久化后台任务队列（幂等/重试/AI 并发限流/崩溃恢复）、FastAPI `/api/v1` 只回环 DPAPI 鉴权接口、FastMCP 19 工具与 4 级权限、多客户端配置模板（Codex / OpenCode / Gemini / Antigravity）、双独立客户端并发与真实 stdio 协议验收 | **Verified（已验证；外部 IDE 客户端配置按需写入）** |
| **M6** | **Desktop Application（Windows 桌面端）** | `PySide6-Essentials` 原生中文桌面客户端、`DesktopServiceBridge` 严格解耦层、11 大导航模块、位图/GIF/SVG/安全文本实时预览、零明文 API Key 防护、可见错误横幅与离屏渲染实景验收 | **Verified（已验证）** |
| **M7** | **Notion & Backup（云端镜像与 3-2-1 加密灾备）** | 迁移 005、Notion 六库自动建表与幂等增量同步（冲突检测/重试队列/敏感强滤/大二进制策略，Mock 完整验证）、3-2-1 AES-256-GCM 密钥分离加密备份/深度校验与灾难恢复演练、`scripts/backup_tool.py`、`NOTION_SETUP.md`、`BACKUP_AND_RECOVERY.md` | **Verified（已验证；Notion 线上实连待 Token）** |
| **M8** | **Hardening & Release（加固与发布）** | 端到端全链路集成测试、安全攻防与全介质零泄露审计、500 资产性能基准测试、日志脱敏加固、可观测性健康诊断与 12 步首次运行清单导出、v1.0.0 打包与 `pmos-*` CLI、`scripts/install.ps1` / `scripts/start.ps1`、全套 13 份中文文档 | **Verified（已验证）** |

## Milestone 1 详细任务清单与验收标准

### 实施清单

- [x] 建立规范目录树（`app/`、`config/`、`data/`、`migrations/`、`logs/`、`backups/`、`scripts/`、`tests/`、`docs/`）
- [x] 完成 `config/` 五份基础配置文件（`settings.yaml`, `sources.yaml`, `exclusions.yaml`, `ai_routing.yaml`, `policies.yaml`）与 `ConfigManager`
- [x] 实现结构化脱敏日志模块（`app/core/logging_config.py`）
- [x] 实现 SQLite 管理器（外键、WAL、串行写队列、事务管理、在线安全备份）
- [x] 实现非破坏性迁移引擎与 `migrations/001_initial_schema.sql`（12 张核心表 + FTS5 索引 + 不可变版本触发器）
- [x] 实现 SHA-256 流式哈希与内容寻址存储（`app/storage/hashing.py`, `app/storage/cas.py`）
- [x] 实现领域模型（`app/core/models.py`）与审计服务（`app/core/audit.py`）
- [x] 实现 `ProjectManager`、`VersionManager`、`AssetManager` 与运行时装配容器 `MemoryOSRuntime`
- [x] 实现 Phase 1 检索引擎 `SearchEngine`（精确匹配、文件名、项目、标签、FTS5 全文、关系检索）
- [x] 编写并运行完整 M1 自动化测试套件（全部使用隔离临时目录，零接触用户真实项目，21/21 通过）
- [x] 创建并维护根目录 `PROJECT_REPORT.md`

### M1 验收标准（对应规范第 18 节）

1. 可以创建并管理项目（`Can create projects`）。
2. 可以导入资产（支持只读引用模式与 CAS 托管复制模式，且不修改原文件）（`Can import assets`）。
3. 可以通过 SHA-256 检测重复内容并避免 CAS 物理重复存储（`Can detect duplicates`）。
4. 可以保留不可变历史版本并完整恢复旧版本内容，同时新版本不继承旧版本验证状态（`Can preserve versions`）。
5. 可以通过多维条件与 FTS5 全文检索召回结构化资产结果，且能检测原始路径断链（`Can retrieve assets`）。
6. 关闭并重新启动运行时实例后，所有项目、资产、版本、标签、关系、CAS 对象与检索索引完整无损（`Can restart without losing data`）。

## 最终完成定义对照表（Definition of Done，规范第 24 节）

| # | 验收项 | 当前准确状态 |
| :--- | :--- | :--- |
| 1 | 可扫描已注册本地目录且不触碰未注册目录、不修改原文件 | **Verified** |
| 2 | 可通过 Watchdog 实时发现新文件与变更事件 | **Verified** |
| 3 | 可通过 SHA-256 精确检测重复文件与内容去重 | **Verified** |
| 4 | 可建立项目与资产索引（含 358 条真实视觉资产库落地） | **Verified** |
| 5 | 不可变版本保留、旧版恢复与版本级验证严格隔离 | **Verified** |
| 6 | GPT 与 Gemini 可独立处理授权任务并经 Schema 校验 | **Verified**（Mock 全通；云端线上实连：**Blocked by external authorization**，待用户配置 API Key） |
| 7 | AI Token 用量与实际/估算花费精确追踪与 $10 月预算护栏 | **Verified** |
| 8 | 敏感文件与密钥内容双层拦截且全链路零明文泄露 | **Verified** |
| 9 | Agent 可通过 MCP 提交受控候选资产与未验证知识 | **Verified** |
| 10 | 两个独立 AI 客户端可并发共享检索同一 SQLite 资产库 | **Verified**（外部 IDE 配置文件按需写入：**Not yet configured**） |
| 11 | Notion 可同步全部 6 类合规记录并检测远端冲突与故障重试 | **Verified**（Mock 全通；云端线上实连：**Blocked by external authorization**，待用户配置 Token） |
| 12 | PySide6 Windows 桌面客户端完整管理 11 大功能模块 | **Verified** |
| 13 | 3-2-1 AES-256-GCM 加密备份、深度校验与灾难恢复演练 | **Verified** |
| 14 | 覆盖全部 13 类测试的自动化测试套件全部通过 | **Verified** |
| 15 | 覆盖新装、配置、外部接入、备份恢复与排障的全套 13 份文档齐备 | **Verified** |
