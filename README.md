# Project Memory OS 2.0 (`v2.0.0`)

**个人记忆与认知操作系统（Personal Memory & Cognitive OS）** —— 面向 Windows 11 / Python 3.11+ 的跨项目、跨 AI 统一权威记忆与知识基础设施。

> **核心定位**：模型是可随时替换的推理引擎，**Project Memory OS 2.0** 才是属于你的持久权威记忆与知识大脑（Local-First System of Record）。通过 **记住（Remember）→ 理解（Understand）→ 召回（Recall）→ 进化（Evolve）** 闭环，让 ChatGPT / OpenAI、Google Gemini、Codex、OpenCode、Antigravity 等不同 AI 共享同一套经过验证的个人长期记忆、项目上下文与结构化知识库。

---

## 2.0 核心架构与能力总览（Phase 0 – Phase 5 全部交付）

| 架构层 | 核心模块 | 2.0 交付能力与状态 |
| :--- | :--- | :--- |
| **L1 数据摄取层** | `app/discovery/`, `app/github/`, `app/ingestion/` | **Verified**：保留本地目录只读扫描、Watchdog 实时监控、GitHub 公开/私有分层分析、个人视觉资产策展与自建 Skills 导入；新增 **PDF / DOCX / PPTX / XLSX / HTML / Markdown** 文档解析、网页剪藏（Web Clipper）、ChatGPT / 通用聊天记录导入、历史项目只读归档与 `00-Inbox/` 自动摄取 |
| **L2 权威混合存储层** | `app/storage/`, `app/vault/`, `app/backup/` | **Verified**：**四层各司其职** —— SQLite WAL（结构化权威源，无损升级 `001`–`006`）、SHA-256 CAS（原始证据与不可变版本）、**Obsidian 9 目录 Markdown Vault**（`data/vault/` 人类可读知识表达层，双向同步与冲突检测）、Notion（云端同步展示层）；配合 AES-256-GCM 密钥分离 3-2-1 加密灾备（默认 `D:\ProjectMemoryOSBackups`，支持自定义路径） |
| **L3 外部 AI 网关层** | `app/ai_gateway/`, `app/security/` | **Verified（线上实连待录入 Key）**：**严格不引入本地大模型**，仅使用官方外部 REST API（OpenAI GPT API、Google Gemini API 及可扩展 OpenAI 兼容抽象）；支持运行时免重启切换模型、2.0 五类认知任务路由、Windows DPAPI 凭据隔离、敏感内容双层拦截、有界重试与 `$10/月` / `$2/日` 预算护栏 |
| **L4 知识、记忆与认知层** | `app/wiki/`, `app/classification/`, `app/graph/`, `app/memory/`, `app/automation/` | **Verified**：**9 步 LLM Wiki 流水线**（强制溯源引用，严禁将 AI 推断伪装成原始事实）；**7 类带证据知识关系**与冲突检测台；**Personal Knowledge Model**（`Identity` / `Goals` / `Preferences` / `Experiences` / `Decisions` 5 子模块、10 项必填字段、A/B/C/D 四级确信度与**禁止 AI 推断自动升级为 `user_stated`** 红线、高敏修改审批队列、合并/过期/撤销/回滚/来源追踪/纠错联动）；日报/周报复盘引擎与 5 项低风险自动化规则 |
| **L5 跨 AI 交互与同步层** | `app/mcp/`, `app/api/`, `app/notion/` | **Verified**：**FastMCP 34 个标准化工具**（保留 19 个 v1.0 工具 + 新增 15 个 v2.0 记忆/知识/项目/复盘工具，零破坏性删除工具，4 级权限与审计回滚）；**FastAPI `/api/v1`** 本地回环统一记忆 REST API；**Notion 受控双向同步**（6 库推/拉、字段级冲突检测与人工裁决、断网/缺 Token 零损本地数据） |
| **L6 桌面展示与交互层** | `app/desktop/` | **Verified**：保留并升级 `PySide6-Essentials` 原生中文桌面端至 **14 大导航视图**（新增个人记忆中心与审批队列、交互式 `QGraphicsView` 知识图谱矢量画布、Agent & MCP / Obsidian Vault / 复盘 / 自动化运维中心，以及系统设置脱敏运行日志查看器），坚持 `DesktopServiceBridge` 零直连 SQL 安全边界 |

---

## Windows 快速安装与首次启动（PowerShell）

### 1. 一键安装与初始化（幂等，国内用户推荐加 `-UseTsinghuaMirror`）

```powershell
cd C:\path\to\ProjectMemoryOS

# 首次安装或升级（自动创建/复用 .venv、注册 pmos-* CLI、执行 001-006 非破坏性迁移与健康自检）
.\scripts\install.ps1 -UseTsinghuaMirror -IncludeDev
```

> 若系统提示 PowerShell 脚本执行策略受限，可先执行一次 `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`。

### 2. 日常一键启动

```powershell
# 启动 PySide6 原生中文桌面客户端（14 大视图，也可直接双击桌面快捷方式）
.\scripts\start.ps1 -Mode desktop

# 同时启动本机回环 REST API（含健康探活）+ 桌面客户端（关闭桌面端自动回收 API）
.\scripts\start.ps1 -Mode all -InitToken

# 仅启动本机受控 REST API（127.0.0.1:8765）
.\scripts\start.ps1 -Mode api -InitToken

# 启动 MCP Server（stdio 模式，34 工具，供 Codex / OpenCode / Gemini / Antigravity 共享记忆）
.\scripts\start.ps1 -Mode mcp

# 运行系统健康检查、查看就绪清单并导出脱敏诊断包
.\scripts\start.ps1 -Mode doctor -ExportDiagnostics
```

### 3. 常用命令行快捷工具（安装后位于 `.venv\Scripts\`）

```powershell
# 中文/英文秒搜个人记忆、项目与资产库
.\.venv\Scripts\pmos-search.exe 品牌海报
.\.venv\Scripts\pmos-search.exe --tag 高复用

# 一键创建并深度核验 3-2-1 加密备份（默认 D:\ProjectMemoryOSBackups，支持 -o 自定义路径）
.\.venv\Scripts\pmos-backup.exe create
.\.venv\Scripts\pmos-backup.exe create -o "E:\MyBackups"

# 将 AES-256 备份主密钥导出至独立离线 U 盘/加密目录（严禁放进备份目录）
.\.venv\Scripts\pmos-backup.exe export-key --output "E:\OfflineKeyVault\pmos_master.key"

# 运行全量 72 项自动化测试
.\.venv\Scripts\python.exe -m pytest -v
```

---

## Obsidian 9 目录 Vault 结构（`data/vault/`）

在 Obsidian 中通过 **「打开本地仓库（Open folder as vault）」** 直接选择 `data/vault/`（或由 `PMOS_VAULT_DIR` 指定的目录）即可浏览与编辑，并与 SQLite 保持受控双向同步：

```text
data/vault/
├── Homepage.md                 # 认知仪表盘首页（兼容 Obsidian Homepage 插件）
├── 00-Inbox/                   # 待处理收件箱（兼容 Obsidian Web Clipper 剪藏落盘）
├── 01-Sources/                 # 原始资料索引（文档 / 网页 / 聊天记录 / 仓库来源卡片）
├── 02-Knowledge/               # 结构化知识笔记（含来源引用、版本与置信度）
├── 03-Projects/                # 项目档案（目标、计划、进展、技术笔记、复盘与关联资产）
├── 04-People/                  # 个人身份（Identity）、人脉与人物实体档案
├── 05-Goals/                   # 长期目标、偏好与阶段规划（Goals / Preferences）
├── 06-Experiences/             # 个人经历、决策记录（Experiences / Decisions）与日报/周报复盘
├── 07-Relations/               # 关系图谱摘要（Knowledge-Map.md，含 Mermaid 视图）
└── 99-System/                  # 系统模板（Templates）与同步元信息
```

> **Obsidian 插件建议**：推荐搭配 **Obsidian Web Clipper**（剪藏直落 `00-Inbox/`）与 **Obsidian Homepage**（启动直达 `Homepage.md`）；**不建议**安装独立维护另一套记忆库的第三方 AI 记忆插件（如 Claudian / Engram），以免与 PMOS 权威记忆层产生双写冲突。详见 [ARCHITECTURE_V2.md](docs/ARCHITECTURE_V2.md)。

---

## 首次启用外部能力（待用户授权项）

系统遵循本地优先、渐进启用原则——**不配置任何外部 API 即可离线使用全部本地检索、个人记忆、Obsidian Vault、桌面端管理与 3-2-1 加密备份**。如需开启云端 AI 提炼与 Notion 同步，请通过桌面端经 Windows DPAPI 安全录入（绝不写入明文配置文件）：

1. **OpenAI GPT API Key**：桌面端 **「AI 模型与成本」** 录入 `openai`（参见 [OPENAI_SETUP.md](docs/OPENAI_SETUP.md) 与 [DEPLOYMENT_GUIDE.md](docs/DEPLOYMENT_GUIDE.md)）
2. **Google Gemini API Key**：桌面端 **「AI 模型与成本」** 录入 `gemini`（参见 [GEMINI_SETUP.md](docs/GEMINI_SETUP.md)）
3. **Notion Integration Token**：桌面端 **「Notion 同步」** 录入 `notion` 以启用双向同步（参见 [NOTION_SETUP.md](docs/NOTION_SETUP.md)）
4. **GitHub 只读 PAT** & **备份加密主密钥**：本地环境已在 DPAPI 就绪；强烈建议尽快执行 `pmos-backup export-key` 将主密钥离线保管至独立 U 盘（参见 [RECOVERY_GUIDE.md](docs/RECOVERY_GUIDE.md)）

---

## 目录结构

```text
ProjectMemoryOS/
├── app/                # 核心应用包（v2.0.0）
│   ├── core/           # 配置、脱敏日志、诊断导出、模型、项目/资产/版本/审计/任务调度与运行时容器
│   ├── storage/        # SQLite WAL 串行写队列、防篡改迁移（001-006）、SHA-256 哈希与原子 CAS 存储
│   ├── retrieval/      # FTS5 + 中文双字词元联合检索引擎
│   ├── discovery/      # 目录注册、排除引擎、只读扫描、Watchdog 监控、候选队列与视觉策展器
│   ├── ingestion/      # v2.0 L1 多源摄取：PDF/DOCX/PPTX/XLSX/HTML 文档解析、网页剪藏、聊天导入、历史项目归档
│   ├── ai_gateway/     # v2.0 L3 外部官方 API 网关（OpenAI / Gemini）、运行时切模型、2.0 五类任务 Schema 与预算护栏
│   ├── classification/ # 6 维价值评估、9 类版本级验证、防伪知识库（含版本修订/7 类证据关系/冲突检测）与 7 阶段准入
│   ├── wiki/           # v2.0 L4 9 步 LLM Wiki 知识提炼流水线与 Inbox 自动处理器
│   ├── graph/          # v2.0 L4 知识图谱查询、关系路径、局部邻域与 Mermaid 导出
│   ├── memory/         # v2.0 L4 Personal Knowledge Model（5 子模块/A-D 确信分级/审批/回滚/溯源/复盘）
│   ├── vault/          # v2.0 L2 Obsidian 9 目录 Markdown Vault 管理器与受控双向同步引擎
│   ├── automation/     # v2.0 L4 低风险自动化调度器（5 项安全规则 + 高风险硬门禁）
│   ├── github/         # GitHub REST API Level 1-3 只读选择性分析
│   ├── notion/         # v2.0 L5 Notion 六库云端双向同步、字段冲突检测、人工裁决与重试队列
│   ├── backup/         # AES-256-GCM 认证加密、密钥分离、D 盘默认/自定义路径 3-2-1 备份校验与灾难恢复
│   ├── security/       # Windows DPAPI 凭据隔离库与双层敏感内容筛查器
│   ├── api/            # v2.0 L5 FastAPI 本地回环统一记忆 REST API（/api/v1）与鉴权守卫
│   ├── mcp/            # v2.0 L5 FastMCP 34 工具集与 4 级权限矩阵（零破坏性删除工具）
│   ├── desktop/        # v2.0 L6 PySide6 原生中文桌面客户端（14 大视图 + 交互式知识图谱画布 + DesktopServiceBridge）
│   └── cli.py          # 统一打包 CLI 入口（pmos-init/doctor/api/mcp/desktop/search/backup）
├── config/             # 强类型 YAML 配置与 MCP 客户端模板（零明文凭据）
├── migrations/         # 非破坏性 SQL 迁移脚本（001–006，SHA-256 校验防篡改）
├── scripts/            # Windows install.ps1 / start.ps1 / 无黑框桌面快捷方式与运维脚本
├── tests/              # 19 个全隔离自动化测试模块（72 项用例全部通过）
├── docs/               # 完整 v2.0 架构、迁移、API、MCP、Schema、测试、部署、使用、灾备与历史接入指南
├── PROJECT_AUDIT.md    # Phase 0 现状深度审计报告
└── PROJECT_REPORT.md   # 项目中文汇报总览（含六层架构图、调用链、72 项测试与全量修改记录）
```

---

## 环境变量与自定义路径

所有存储路径均支持环境变量覆盖，不硬编码盘符：

- `PMOS_DATA_DIR`：指定数据根目录（例如 `D:\ProjectMemoryOSData`）
- `PMOS_VAULT_DIR`：指定 Obsidian 9 目录 Vault 路径（默认 `<data_dir>/vault`）
- `PMOS_LOGS_DIR`：指定日志与诊断导出目录
- `PMOS_BACKUPS_DIR`：指定本地主备份目录（默认 `D:\ProjectMemoryOSBackups`）
- `PMOS_CONFIG_DIR`：指定配置目录
- `PMOS_LOG_LEVEL`：日志级别（`DEBUG` / `INFO` / `WARNING` / `ERROR`）

---

## 完整文档索引

### Project Memory OS 2.0 核心交付文档
- [项目中文汇报总览（PROJECT_REPORT.md）](PROJECT_REPORT.md)
- [Phase 0 现有系统深度审计报告（PROJECT_AUDIT.md）](PROJECT_AUDIT.md)
- [2.0 六层总体架构与插件评估（ARCHITECTURE_V2.md）](docs/ARCHITECTURE_V2.md)
- [数据库无损迁移方案 001–006（DATABASE_MIGRATION.md）](docs/DATABASE_MIGRATION.md)
- [统一 Memory REST API 2.0 规范（API_DESIGN.md）](docs/API_DESIGN.md)
- [跨 AI 共享 MCP Server 2.0（34 工具）设计（MCP_DESIGN.md）](docs/MCP_DESIGN.md)
- [个人知识模型、Obsidian Vault 与知识图谱 Schema（KNOWLEDGE_SCHEMA.md）](docs/KNOWLEDGE_SCHEMA.md)
- [自动化测试与真实恢复演练报告（TEST_REPORT.md）](docs/TEST_REPORT.md)
- [2.0 部署、安全授权与运行指南（DEPLOYMENT_GUIDE.md）](docs/DEPLOYMENT_GUIDE.md)
- [2.0 日常使用与跨 AI 协作手册（USER_GUIDE.md）](docs/USER_GUIDE.md)
- [备份、校验与灾难恢复演练指南（RECOVERY_GUIDE.md）](docs/RECOVERY_GUIDE.md)
- [版本变更日志（CHANGELOG.md）](docs/CHANGELOG.md)

### 外部接入、安全与排障专项指南
- [ChatGPT 接入与提示词指南（CHATGPT_PROMPT_AND_SETUP.md）](docs/CHATGPT_PROMPT_AND_SETUP.md)
- [安全架构与合规说明（SECURITY.md）](docs/SECURITY.md)
- [MCP 多客户端配置指南（MCP_SETUP.md）](docs/MCP_SETUP.md)
- [OpenAI 官方 API 配置指南（OPENAI_SETUP.md）](docs/OPENAI_SETUP.md)
- [Google Gemini 官方 API 配置指南（GEMINI_SETUP.md）](docs/GEMINI_SETUP.md)
- [GitHub 只读集成配置指南（GITHUB_SETUP.md）](docs/GITHUB_SETUP.md)
- [Notion 云端同步配置指南（NOTION_SETUP.md）](docs/NOTION_SETUP.md)
- [3-2-1 加密备份底座说明（BACKUP_AND_RECOVERY.md）](docs/BACKUP_AND_RECOVERY.md)
- [故障排查与诊断运维手册（TROUBLESHOOTING.md）](docs/TROUBLESHOOTING.md)
- [v1.0 历史架构与实施存档](docs/ARCHITECTURE.md) / [DATABASE_AND_API.md](docs/DATABASE_AND_API.md) / [IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md)
