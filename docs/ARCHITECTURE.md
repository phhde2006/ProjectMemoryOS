# Project Memory OS 架构设计文档（ARCHITECTURE.md）

## 1. 设计目标与产品原则

Project Memory OS 是面向 Windows 11 的个人跨项目 AI 资产管理与复用基础设施，核心目标是收集、组织、理解、索引、保存并跨客户端检索用户在各类工程、AI 实验、3D 建模、脚本与文档中积累的高价值技术资产。

关键架构原则：

1. **权威本地记录（Local-First System of Record）**：SQLite 与本地内容寻址资产仓库（CAS）是唯一权威数据源；Notion 等外部服务仅作为云端镜像。
2. **模型无关与客户端无关**：ChatGPT / Codex、OpenCode、Gemini、Antigravity 及未来 MCP 客户端均通过标准化 MCP Server 与本地 REST API 访问同一资产底座。
3. **非破坏性保护原始文件**：原始项目文件默认保留在原位置，索引过程严格只读；任何删除或覆写均需显式用户授权。
4. **不可变版本与可验证性分离**：历史版本不可变且可恢复；价值评估与验证状态严格分离，V1 验证通过绝不自动继承至 V2。
5. **严禁部署本地 LLM**：AI 分析统一通过外部官方 API（OpenAI API / Google Gemini API）经由统一 `AI Provider Gateway` 访问，且在缺少凭据时系统非 AI 能力仍须完整可用。
6. **默认安全与零密钥落盘明文**：凭据绝不写入代码、SQLite 资产表、YAML 配置、日志、Notion 或 AI Prompt。

## 2. 冻结技术栈决策

| 维度 | 冻结选型 | 落地里程碑 |
| --- | --- | --- |
| 操作系统 | Windows 11 | M1 |
| 核心语言 | Python (>=3.11，开发环境 Python 3.12) | M1 |
| 本地数据库 | SQLite（Foreign Keys + WAL + 串行写队列 + 迁移） | M1 |
| 全文检索 | SQLite FTS5（Phase 1）+ 可扩展外部 Embedding 向量层（Phase 2） | M1 / 后续 |
| 内容哈希与存储 | SHA-256 + 内容寻址存储（CAS） | M1 |
| 本地文件监控 | watchdog（去抖、稳定文件检测、事件队列） | M2 |
| GitHub 集成 | GitHub REST API（三层选择性分析） | M2 |
| AI 接入 | 统一 AI Provider Gateway（OpenAI API + Google Gemini API） | M3 |
| 后端本地 API | FastAPI + Pydantic v2（版本化 `/api/v1`） | M5 |
| Agent 集成 | MCP Server（分级权限控制） | M5 |
| 桌面客户端 | PySide6 原生 Windows 桌面应用 | M6 |
| 云端镜像与备份 | Notion API + 3-2-1 本地/加密云备份 | M7 |

## 3. 四层系统架构

```mermaid
flowchart TB
    subgraph LayerA["Layer A: 客户端与接入层 (Client Integration)"]
        MCP["MCP Server<br/>(Codex / OpenCode / Gemini / Antigravity)"]
        API["Local REST API<br/>(FastAPI /api/v1)"]
        UI["Windows 桌面应用<br/>(PySide6)"]
    end

    subgraph LayerB["Layer B: 应用核心层 (Application Core)"]
        PM["1. Project Manager [M1]"]
        AM["2. Asset Manager [M1]"]
        VM["7. Version Manager [M1]"]
        RE["6. Retrieval Engine [M1]"]
        AUD["13. Audit Manager [M1]"]
        DE["3. Discovery Engine [M2]"]
        CE["4. Classification Engine [M4]"]
        AIG["5. AI Provider Gateway [M3]"]
        VAL["8. Validation Manager [M4]"]
        SM["9. Synchronization Manager [M7]"]
        SEC["10. Security Manager [M4/M5]"]
        BM["11. Backup Manager [M7]"]
        BJM["12. Background Job Manager [M2+]"]
    end

    subgraph LayerC["Layer C: 持久化与存储层 (Storage)"]
        DB["SQLite Database<br/>(WAL + 串行写队列 + Migrations)"]
        FTS["SQLite FTS5 全文索引"]
        CAS["内容寻址资产仓库<br/>(SHA-256 CAS Objects)"]
        REF["原始项目路径引用<br/>(只读索引 + 断链检测)"]
        LOG["结构化脱敏日志 (logs/)"]
        BKP["备份归档 (backups/)"]
    end

    subgraph LayerD["Layer D: 外部服务层 (External Services)"]
        OAI["OpenAI API"]
        GEM["Google Gemini API"]
        GH["GitHub REST API"]
        NOTION["Notion API"]
        FIGMA["Figma API (可选)"]
        CLOUD["加密异地备份存储"]
    end

    MCP --> LayerB
    API --> LayerB
    UI --> LayerB
    LayerB --> DB
    LayerB --> FTS
    LayerB --> CAS
    LayerB --> REF
    LayerB --> LOG
    BM --> BKP
    AIG --> OAI
    AIG --> GEM
    DE --> GH
    SM --> NOTION
    LayerB -.-> FIGMA
    BM -.-> CLOUD
```

## 4. 模块边界与解耦约定

1. **业务逻辑与存储隔离**：`app/core/` 中的服务通过 `DatabaseManager` 与 `ContentAddressedStorage` 操作持久化状态，不将原始 SQL 分散到上层接口或 UI。
2. **接口层严禁直连数据库**：后续 MCP Server（`app/mcp/`）、REST API（`app/api/`）与 PySide6 桌面端（`app/desktop/`）均只能调用 `Layer B` 的应用服务接口。
3. **并发安全写路径**：`DatabaseManager` 使用专用单写线程 + 串行任务队列执行所有写事务（`BEGIN IMMEDIATE`），并发读通过 WAL 模式独立只读连接完成，避免多组件并发写入导致锁冲突或数据损坏。
4. **内容寻址存储（CAS）规则**：
   - 采用两级分片目录：`data/assets/objects/<sha256[0:2]>/<sha256[2:4]>/<sha256>`。
   - 写入采用“同目录临时文件 -> fsync -> 原子替换（`os.replace`）-> 只读权限保护”。
   - 支持两种导入模式：
     - `reference`（默认不盲目复制大文件/项目内文件，仅记录原始路径、SHA-256 哈希与元数据，支持断链检测）；
     - `managed_copy`（将重要独立资产原子复制到 CAS 中进行不可变托管，同时保持原文件完好无损）。
   - 相同 SHA-256 内容在 CAS 中仅保存一份物理对象，跨资产与跨版本自动检测重复内容。
5. **可扩展检索架构**：
   - Phase 1（M1 已实现）：支持精确匹配（ID / SHA-256 / 精确名称）、文件名与路径检索、项目检索、标签检索、SQLite FTS5 全文检索（含中文/子串安全回退）、资产关系检索，并返回规范化结构结果。
   - Phase 2（后续扩展）：在不改动 `assets` 领域模型的前提下，通过 `AI Provider Gateway` 生成外部向量并挂载向量索引与混合重排。

## 5. 目录布局与路径可配置性

- 代码仓库与默认运行目录采用规范化的 `ProjectMemoryOS/` 分层结构。
- `data/`、`logs/`、`backups/` 路径均可通过 `config/settings.yaml` 或环境变量（`PMOS_DATA_DIR` 等）重定向至任意盘符（如 `D:\ProjectMemoryOSData`）。
- 提供盘符探测建议工具（优先建议非系统盘 `D:` 等可用盘符），但绝不假设特定盘符必然存在。

## 6. 可观测性、健康诊断与打包分发（M8 加固）

- **全链路结构化日志（`app/core/logging_config.py`）**：默认以 JSON Lines 格式轮转写入 `logs/project_memory_os.jsonl`（10MB × 5），在消息与上下文双层自动擦除 OpenAI (`sk-`)、Gemini (`AIza`)、GitHub (`ghp_`/`github_pat_`)、Notion (`ntn_`/`secret_`)、本地 Token (`pmos_`)、HTTP `Bearer` 头及 PEM 私钥块。
- **系统健康诊断与 12 步首次运行清单（`app/core/diagnostics.py`）**：汇总 SQLite `PRAGMA integrity_check`、已应用迁移、实体规模、脱敏凭据状态、AI 实际/估算预算、Notion 与备份状态、安全策略态势及 12 步首次运行就绪进度，支持一键导出经二次脱敏的 JSON 诊断包（CLI `pmos-doctor --export`、REST `POST /api/v1/system/diagnostics/export`、桌面端「系统设置」）。
- **打包与 Windows 运维入口**：`pyproject.toml`（v1.0.0）注册 7 个标准命令（`pmos-init` / `pmos-doctor` / `pmos-api` / `pmos-mcp` / `pmos-desktop` / `pmos-search` / `pmos-backup`），并配套 Windows PowerShell 5.1 完全兼容的 `scripts/install.ps1` 与 `scripts/start.ps1`。
