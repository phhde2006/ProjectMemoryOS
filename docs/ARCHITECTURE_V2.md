# Project Memory OS 2.0 总体架构设计（ARCHITECTURE_V2.md）

> 文档版本：v2.0.0  
> 适用范围：从 Project Memory OS v1.0.0（个人跨项目数字资产管理系统）平滑升级为 Personal Memory OS 2.0（个人长期记忆与认知操作系统）。

---

## 1. 核心架构原则（不可更改的决策）

1. **单一权威数据边界（Single Source of Truth）**：
   - **SQLite（WAL + 串行写队列）**：结构化业务数据、记忆可信度、版本历史、关系图谱与同步状态的唯一权威来源。
   - **原始文件系统 & SHA-256 CAS**：原始证据层，严禁自动修改或覆盖用户原始项目/文档文件。
   - **Obsidian Markdown Vault**：人类可读、可编辑的知识表达与图谱视图层，与 SQLite 保持受控双向同步。
   - **Notion 云端数据库**：云端镜像、多端浏览与受控双向同步展示层，绝不替代本地加密备份。
2. **纯外部官方 AI API，禁止本地大模型**：
   - 通过 `app/ai_gateway` 的 `AIProvider` 抽象层调用 OpenAI GPT API、Google Gemini API 及未来可扩展官方 Provider。
   - 支持模型动态配置与切换、失败指数退避重试、Token 与费用追踪、日/月预算硬锁；无 API Key 时所有非 AI 核心能力与确定性结构解析器仍可独立运行。
3. **增量非破坏升级**：
   - 保留现有 PySide6 桌面端、FastAPI `/api/v1`、FastMCP 既有 19 工具、Watchdog、GitHub、Notion 6 库与 3-2-1 加密备份，全部通过新增模块与非破坏性迁移脚本（`006_personal_memory_os_v2.sql`）平滑演进。
4. **自动化安全边界**：
   - 低风险、可逆操作（入箱扫描、结构提取、草稿知识生成、定期备份、定期复盘）支持自动执行。
   - 高风险操作（修改用户确认的核心个人记忆、批量删除、覆盖原始材料）强制经过保护门禁与用户显式授权，全部写入支持版本回滚与审计追溯。

---

## 2. 六层系统架构（L1–L6）

```mermaid
flowchart TB
    subgraph L6["L6: 展示与同步层 (Presentation & Sync)"]
        UI["PySide6 桌面工作台<br/>(总览/个人记忆/知识库与Wiki/知识图谱/项目/资产/检索/数据源/AI与成本/Agent与MCP/Notion/备份/日志设置)"]
        OBS_UI["Obsidian Homepage & Vault<br/>(9目录标准知识库 + 双向链接)"]
        NOTION["Notion 双向同步引擎<br/>(6+1库镜像 + 远端拉取 + 冲突审阅)"]
        AUTO["自动化调度与高风险审批门禁<br/>(app/automation)"]
    end

    subgraph L5["L5: Agent 服务层 (Agent & Memory Service)"]
        MCP["MCP Server 2.0 (FastMCP)<br/>(19旧工具 + 14新记忆/知识/项目/复盘工具 = 33工具)"]
        REST["统一 Memory & Asset REST API<br/>(FastAPI /api/v1 回环 DPAPI 鉴权)"]
        REV["ReviewService<br/>(Daily Summary / Weekly Review)"]
    end

    subgraph L4["L4: 知识网络与个人认知层 (Knowledge & Cognitive Network)"]
        PKM["Personal Knowledge Model (app/memory)<br/>Identity/Goals/Preferences/Experiences/Decisions<br/>四级可信度(A/B/C/D) + 纠错回滚 + 影响检查"]
        WIKI["LLM Wiki 引擎 (app/wiki)<br/>9步流水线: 识别->保存->AI理解->提取->召回->关联->冲突->落盘->图谱"]
        GRAPH["Knowledge Graph 引擎 (app/graph)<br/>7类有依据关系 + 邻域/路径/矛盾检测"]
        VAULT["Obsidian Vault 引擎 (app/vault)<br/>9目录映射 + Frontmatter 双向同步 + Homepage"]
    end

    subgraph L3["L3: AI 理解层 (AI Understanding Gateway)"]
        GW["AIGateway + ModelRouter + CostController + RetryManager"]
        OAI["OpenAI GPT Provider"]
        GEM["Google Gemini Provider"]
        EXT["可扩展 Provider 抽象基类"]
    end

    subgraph L2["L2: 资产与存储底座 (Asset & Storage Core)"]
        CORE["ProjectManager / AssetManager / VersionManager / ValidationManager / KnowledgeManager / AuditManager"]
        JOBS["BackgroundJobManager (持久化队列 + 重启恢复)"]
        SQLITE["SQLite WAL + 串行写队列 + FTS5 + 迁移 001–006"]
        CAS["SHA-256 CAS 不可变对象库 & 3-2-1 AES-256-GCM 备份"]
    end

    subgraph L1["L1: 多源数据采集层 (Data Ingestion)"]
        MON["Watchdog 目录与 Inbox 监控"]
        DOC["文档解析器 (PDF/DOCX/PPTX/XLSX/MD/TXT)"]
        WEB["网页采集器 (URL/HTML -> Markdown)"]
        CHAT["聊天记录导入器 (ChatGPT/Gemini/Claude/JSON/MD)"]
        PROJ_IMP["历史项目批量导入与分析器"]
        GH["GitHub Level 1-3 选择性分析器"]
    end

    L1 --> L2
    L1 --> WIKI
    L6 --> L5
    L6 --> L4
    L5 --> L4
    L5 --> L2
    L4 --> L3
    L4 --> L2
    L3 --> L2
    AUTO --> JOBS
    AUTO --> WIKI
    AUTO --> NOTION
    AUTO --> REV
    WIKI --> VAULT
    WIKI --> GRAPH
    PKM --> VAULT
    CORE --> SQLITE
    CORE --> CAS
```

---

## 3. 核心数据流说明

### 3.1 LLM Wiki 自动知识整理主链路

```text
输入材料（本地文件 / 00-Inbox / PDF·DOCX·PPTX·XLSX / 网页URL / 聊天记录 / 历史项目）
  -> [1] 内容识别 & 格式解析 (app/ingestion) + 敏感内容双层拦截 (SensitiveContentScreener)
  -> [2] 原始材料保存：写入 source_materials（含 SHA-256 哈希去重）+ 生成 01-Sources/<slug>.md 索引页
  -> [3] AI 理解与深度提取：
         - 若 OpenAI/Gemini 已配置且授权：经 AIGateway 调用结构化 Schema v2.0（严格隔离 <UNTRUSTED_DATA>）
         - 若未配置 API Key：启用确定性离线结构解析器（如实标记 extraction_mode="deterministic_offline"，严禁伪装为 AI 推断或用户事实）
  -> [4] 现有知识召回：FTS5 + 中文词元检索已有 knowledge 条目作为上下文候选
  -> [5] 有依据的关系识别：识别 7 种关系（RELATED_TO / DEPENDS_ON / PART_OF / CONTRADICTS / SUPPORTS / DERIVED_FROM / APPLIED_IN），每条必须附带 evidence 依据说明
  -> [6] 冲突检测：发现与既有知识或个人记忆矛盾时，写入 knowledge_conflicts（status='open'）并记录 CONTRADICTS 边，绝不静默覆写旧事实
  -> [7] 持久化与 Markdown 生成：事务写入 SQLite knowledge / knowledge_relations / knowledge_revisions，同步渲染 02-Knowledge/*.md、07-Relations/Knowledge-Map.md 与 Homepage.md
  -> [8] 候选记忆提取（可选）：识别到的个人偏好/经验/决策写入 personal_memories，强制设为 verification_status='ai_inferred' (C级)，等待用户审阅确认
```

### 3.2 跨 AI 共享个人长期记忆主链路

```text
ChatGPT / Codex / Gemini / Antigravity / 其他 Agent
  -> MCP Server (stdio/HTTP) 或 REST API (/api/v1/memories, /api/v1/knowledge, /api/v1/projects)
  -> 权限与参数校验 (MCPPermissionPolicy / LocalAPIAuthManager) + 敏感内容筛查
  -> MemoryManager / KnowledgeManager / ProjectManager / ReviewService
       |-- 写操作前自动写入 Revision 版本快照（支持随时 undo/rollback）
       |-- 高敏操作（修改 user_stated 核心记忆、归档高可信记忆等）需显式确认或进入 pending_approvals
       |-- 用户纠正记忆时触发 impact_check，自动定位受影响的 knowledge 与 related_memories
  -> SQLite 权威事务提交 + Obsidian Vault Markdown 同步 + AuditManager 审计落库
```

### 3.3 Obsidian Vault 与 SQLite 双向一致机制

- **写向（SQLite → Vault）**：当知识、记忆、项目、目标、经历、复盘在系统内创建或更新时，渲染标准 YAML Frontmatter（含 `pmos_id`、`pmos_entity`、`pmos_checksum`、`updated_at`、`verification_status`、`source_refs`）与正文 Markdown 写入对应逻辑目录。
- **读向（Vault → SQLite）**：`VaultManager.sync_from_vault()` 扫描用户手动修改过的 Markdown 文件，通过 `pmos_id` 与 `pmos_checksum` 比对检测变更：
  - 若 `00-Inbox/` 出现新文件：自动入队触发解析与 LLM Wiki 处理。
  - 若已有笔记在 Obsidian 中被人工编辑且本地数据库未并发变更：创建版本快照后更新 SQLite 正文与标签，并更新 FTS5 索引。
  - 若本地数据库与 Obsidian 文件双向均发生改动：标记同步冲突并保留原文件副本，绝不静默丢弃任一方编辑。

---

## 4. 工具与外部插件评估与集成策略

| 工具 / 插件 | 评估维度 | 决策与集成方式 |
| :--- | :--- | :--- |
| **Obsidian Web Clipper** | 官方维护、安全可靠、仅输出本地 Markdown | **推荐集成**：配置保存目标至 Vault 的 `00-Inbox/`，系统自动捕获并触发 LLM Wiki 整理；同时 PMOS 内置 `WebClipper` 支持无浏览器直采 URL/HTML。 |
| **Obsidian Homepage** | 社区高活跃度、纯展示入口、零数据冲突 | **原生兼容**：系统自动生成并维护 Vault 根目录 `Homepage.md`（汇总当前目标、近期记忆、核心知识地图、活跃项目、待审阅冲突与最新复盘）。 |
| **Galaxy View / Graph View** | 第三方 3D 插件维护节奏不稳定 | **轻量替代**：优先利用 Obsidian 原生 Graph View（依赖标准 `[[双向链接]]` 与 `07-Relations/` 索引），并在 PMOS PySide6 桌面端内置原生交互式知识图谱视图，不强制捆绑第三方社区插件。 |
| **Claudian / Engram** | 外部 AI/记忆插件存在自建独立记忆存储导致“双脑冲突”的风险 | **严控边界，不重复建库**：不默认安装任何自行维护私有记忆库的第三方插件；所有外部 AI 工具（包括 Obsidian 内 AI 插件或外部 Agent）均通过 PMOS 统一 **MCP Server** 或 **REST Memory API** 访问同一套 SQLite 权威记忆。 |

---

## 5. 错误处理与降级策略

1. **AI Provider 故障**：网络超时/429/5xx 自动指数退避重试；预算超限或密钥缺失立即返回明确结构化错误码，LLM Wiki 可按需显式降级为确定性离线提取并如实标记，绝不静默付费切换 Provider。
2. **解析器故障**：单个损坏 PDF/Office 文件记录到 `source_materials.status='failed'` 与审计日志，不阻塞批处理队列。
3. **Notion 故障**：远端不可达时写入 `pending_retry`，远端冲突时保留本地权威数据并写入 `conflict` 状态等待用户决策。
4. **数据库锁与并发**：继续沿用单写线程串行写队列（`BEGIN IMMEDIATE`）+ 跨进程指数退避重试 + WAL 只读并发连接。
