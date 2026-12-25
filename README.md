<div align="center">

<img src="app/desktop/resources/pmos_256.png" alt="Project Memory OS Logo" width="108" height="108" />

# Project Memory OS

**个人记忆与认知操作系统（Personal Memory & Cognitive OS）**  
面向 Windows 11 的 Local-First 跨项目资产、人脉手账、Obsidian 知识图谱与跨 AI 统一记忆中枢

[![Release](https://img.shields.io/badge/release-v2.1.0-2F4A8A?style=flat-square)](https://github.com/phhde2006/ProjectMemoryOS/releases)
[![Platform](https://img.shields.io/badge/platform-Windows%2011%20x64-475569?style=flat-square)](#立即下载与安装)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12-3B6B9B?style=flat-square)](#方式二源码安装与开发运行)
[![UI](https://img.shields.io/badge/PySide6-Daylight%20Workbench-8B6F47?style=flat-square)](#桌面端工作站与三端自动守护)
[![MCP](https://img.shields.io/badge/FastMCP-Profiles%20%7C%2039%20Tools-2E7D5B?style=flat-square)](#跨-ai-共享记忆协议mcp--rest-api)
[![Backup](https://img.shields.io/badge/Backup-AES--256--GCM%203--2--1-7C3AED?style=flat-square)](#安全隐私与-3-2-1-加密灾备)

[下载安装包](https://github.com/phhde2006/ProjectMemoryOS/releases) · [更新日志](CHANGELOG.md) · [项目汇报](PROJECT_REPORT.md) · [使用手册](docs/USER_GUIDE.md) · [安全架构](docs/SECURITY.md)

</div>

---

> **核心理念**：大语言模型是可随时替换的推理引擎，**Project Memory OS** 才是属于你自己的持久权威记忆与认知大脑（Local-First System of Record）。通过 **记住（Remember）→ 理解（Understand）→ 召回（Recall）→ 进化（Evolve）** 闭环，让 Antigravity、Codex、ChatGPT、Gemini、OpenCode 等不同 AI 客户端共享同一套经过验证的个人长期记忆、项目上下文、视觉/技能资产与人际关系档案。

---

## 主分支预览 · 白昼瓷釉星仪工坊

源码版默认打开昼光星仪。右侧「最近工作」可以切换项目，看到上次进展和下一步，点「续写进展」直接补两行。按 `Ctrl+K` 搜索，`Esc` 退一层。日常使用无需 Node.js。

- 「待核实」显示仍有效的 C/D 级记忆。「修改审批」只显示待处理的申请。关系罗盘上带数字的节点可展开组内所有名片。
- 编辑项目只保存有改动的字段。笔记保存后退出编辑，在修订记录点选旧版即可对照。离开前会提醒未保存的草稿，锁定会话后不保留草稿。
- Obsidian 与本机各自改过同一份记忆或知识正文时，前往「同步 → 镜像分歧」逐条对照。原稿备份在「同步 → 恢复点」单独开启，详见[备份与恢复](docs/RECOVERY_GUIDE.md)。

[启动与构建说明](workbench/README.md) · [前端设计稿](docs/FRONTEND_CREATIVE_DESIGN_SPEC.md) · [实际操作清单](app/workbench/routes.py)

> GitHub 上已有的 `v2.1.0` 安装包和便携包仍使用经典界面。下方源码安装脚本与首次运行会执行增量迁移 `008`–`017`。接入现有数据前请先确认有可恢复的近期加密备份。`--classic` 只切换界面，两个入口共用数据库。

## 核心特性

- **Local-First 唯一权威源**：SQLite WAL（迁移 `001`–`017` SHA-256 防篡改校验）+ SHA-256 内容寻址存储（CAS）为唯一真值；严禁修改、移动或删除用户原始项目与素材文件。
- **跨 AI 统一记忆与资产中枢（极简档位 + 内置 Skill Hub）**：内置 **FastMCP 2.0（支持 `--profile readonly|core|full` 三档按需裁剪：极简 3 读 / 4 核心工具 `pmos_brief`/`pmos_search`/`pmos_read`/`pmos_propose` 或全量 39 工具，按权限等级真实过滤 `tools/list`，零破坏性删除工具；内置 5 类只读 MCP Resources + 1 模板 + 3 个原生 Prompts）** 与 **FastAPI `/api/v1` 本机回环接口**；全部出站数据统一经 `app/security/egress.py` 出站守卫与可信度防自证校验；PMOS 专属操作技能（`pmos://skills/*`）原生托管于服务端。
- **「先 AI，再我」资产分类、权重评分与多维标签体系**：3 大作用域分舱（`curated` 核心精选 / `ppt_library` 大宗模板索引 / `all`）+ 9 大互斥中文业务分类（星仪工坊、经典端与 MCP 三端同源）；支持 1~5 星主观权重评分与态度评语（仅本机确认，高分提权、1★ 避雷降权并默认退出推荐）；支持 6 大分类标签维度（`项目`/`类型`/`问题/Bug`/`解决方法`/`主题/技术`/`通用`），6/6 无损往返、手工按 ID 精确增删与 AI 增量协同打标。
- **经典桌面端「暖灰纸感工作站」（Phase B1 · 15 视图）**：基于 `PySide6-Essentials` 打造的清爽低噪中文工作台——5 组线性 SVG 图标导航（含运维组折叠与实时角标）、4px 语义色边卡片与时间线、非侵入式 Toast 轻提示、交互式矢量知识图谱与高 DPI 资产预览。
- **三端自动同步与灾备组件**：总览仪表盘内置统一守护面板，支持 **Obsidian Vault 双向同步 / Notion 受控云端镜像（超长正文防截断合并与冲突拦截）/ D 盘 AES-256-GCM 加密备份（含脱盘恢复覆盖审计与高星选择性 CAS 托管）** 的独立开关、持久化周期、防重入后台排队、60 秒低频巡检与一键全同步。
- **人际关系表（Personal CRM）**：独立记录遇见的人及其昵称、关系圈子、1–5 星亲密度、喜好、雷区/忌讳、性格特点、工作协作偏好与互动时间线，配套 5 个 MCP 工具与 Obsidian `04-People/` 单向导出。
- **Obsidian 9 目录 Vault + 3D Galaxy View 星团**：自动生成 `Homepage.md`、`aliases` 防幽灵双链与主题星团索引，支持与 Web Clipper、Homepage、Galaxy View 插件协同。
- **防幻觉个人记忆治理**：覆盖 `Identity` / `Goals` / `Preferences` / `Experiences` / `Decisions` 五大子模块，强制 **A/B/C/D 四级可信度与严禁 AI 推断自动升格为 `user_stated`** 红线，支持高敏审批队列、版本回滚、来源溯源与日报/周报复盘。
- **独立 Windows 安装包 & 绿色便携版**：免安装 Python 与环境折腾，提供图形化安装向导（`.exe`）与解压即用便携版（`.zip`），内置无黑框桌面端 `ProjectMemoryOS.exe` 与统一命令行工具 `pmos.exe`。

---

## 立即下载与安装

### 方式一：下载 Windows 发行安装包（推荐 · 免装 Python）

前往 [GitHub Releases](https://github.com/phhde2006/ProjectMemoryOS/releases) 下载 `v2.1.0` 发行包（均纯净打包，不含任何预置个人数据）：

| 发行形态 | 文件名 | 适用场景与数据隔离说明 |
| :--- | :--- | :--- |
| **Windows 安装向导（推荐）** | `ProjectMemoryOS-v2.1.0-win64-setup.exe` | 图形化安装向导，默认安装至当前用户目录（免管理员 UAC 弹窗），可选创建桌面与开始菜单快捷方式；用户数据与配置自动隔离存放在 `%LOCALAPPDATA%\ProjectMemoryOS`，覆盖升级或卸载程序均**不会丢失个人数据**。 |
| **绿色免安装便携版** | `ProjectMemoryOS-v2.1.0-win64-portable.zip` | 内置 `PORTABLE_MODE` 标记，解压至任意目录（如 `D:\Tools\ProjectMemoryOS` 或移动硬盘）即可运行；配置、数据库、Vault 与日志全部保存在解压目录内，即拷即走。 |
| **完整性校验文件** | `SHA256SUMS.txt` | 用于校验下载文件完整性，防止传输损坏或篡改。 |

下载后可执行 PowerShell 哈希核验：

```powershell
Get-FileHash .\ProjectMemoryOS-v2.1.0-win64-setup.exe -Algorithm SHA256
Get-Content .\SHA256SUMS.txt
```

安装或解压后目录内包含两个免 Python 独立程序：
- **`ProjectMemoryOS.exe`**：双击直接启动无黑框 PySide6 原生中文桌面端。
- **`pmos.exe`**：统一命令行入口，可直接用于终端检索、灾备或接入 AI 客户端 MCP：

```powershell
# 查看版本与命令帮助
.\pmos.exe --version
.\pmos.exe --help

# 系统健康检查与脱敏诊断导出
.\pmos.exe doctor --json

# 作为 FastMCP Server (stdio) 接入 Antigravity / Codex / Gemini（推荐最小权限 + core 极简档位）
.\pmos.exe mcp --transport stdio --client-name codex --profile core --permission-level candidate_submission
# 如需完整运维接口，可显式指定 --profile full（metadata_update 暴露 37 工具，admin 暴露全部 39 工具）

# 启动本机回环 REST API (127.0.0.1:8765)
.\pmos.exe api --init-token

# 创建并核验 D 盘 AES-256-GCM 加密备份
.\pmos.exe backup create
```

---

### 方式二：源码安装与开发运行

环境要求：Windows 11（64 位）、Python 3.11 / 3.12（推荐配合 `uv`）。

```powershell
git clone https://github.com/phhde2006/ProjectMemoryOS.git
cd ProjectMemoryOS

# 1. 一键创建隔离 .venv、安装依赖、注册 pmos / pmos-* CLI、执行 001–016 迁移与自检
#    国内网络推荐附加 -UseTsinghuaMirror
.\scripts\install.ps1 -UseTsinghuaMirror -IncludeDev

# 2. 日常启动（按需选择模式）
.\scripts\start.ps1 -Mode desktop                # 启动记忆工坊
.\.venv\Scripts\python.exe scripts\run_desktop.py --classic  # 使用经典界面
.\scripts\start.ps1 -Mode all -InitToken         # 同时启动本机回环 REST API + 桌面端
.\scripts\start.ps1 -Mode mcp                    # 启动 FastMCP Server (stdio, 39 工具)
.\scripts\start.ps1 -Mode doctor -ExportDiagnostics  # 健康体检并导出脱敏诊断包

# 3. 运行自动化回归与隔离界面验收
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -B workbench\smoke.py
```

> 若系统提示 PowerShell 脚本执行策略受限，可先运行一次：`Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`。

如需从源码自行重新打包 Windows 安装向导与便携包（需要 PyInstaller 与 Inno Setup 6）：

```powershell
.\scripts\build_release.ps1
```

产物将生成在本地被 `.gitignore` 忽略的 `release\v2.1.0\` 目录中。

---

## 系统六层总体架构

```mermaid
flowchart TB
    subgraph L6["L6 交互展示与分发层"]
        GUI["PySide6 桌面端 · 白昼星仪工坊 / 经典界面"]
        OBS["Obsidian 客户端（9 目录 Vault + Homepage + 3D Galaxy View）"]
        CLI["独立打包程序（ProjectMemoryOS.exe / pmos.exe）& 运维脚本"]
        AI_CLIENTS["跨 AI 客户端（Antigravity / Codex / ChatGPT / Gemini / OpenCode）"]
    end

    subgraph L5["L5 跨 AI 交互与云端镜像层"]
        BR["工作台 QWebChannel 与进程内 ASGI / 经典 DesktopServiceBridge"]
        MCP["FastMCP Server 2.0（readonly/core/full · 4 级权限交集过滤 · 零破坏删除）"]
        API["FastAPI REST API（127.0.0.1 /api/v1 · DPAPI 鉴权）"]
        NOTION["NotionSyncEngine 2.0（受控云端镜像 · 超长正文防截断与冲突拦截）"]
    end

    subgraph L4["L4 认知、记忆、人脉与自动化层"]
        WIKI["9 步 LLM Wiki 流水线 & Inbox 批处理"]
        PKM["Personal Knowledge Model（5 子模块 · A/B/C/D · 审批/回滚）"]
        CRM["人际关系表 PeopleManager（画像 · 喜好/雷区 · 互动时间线）"]
        GRAPH["知识图谱（7 类有据边 · 冲突台）& 日报/周报复盘"]
        AUTO["AutomationManager（Obsidian / Notion / 备份低风险守护）"]
    end

    subgraph L3["L3 外部官方 AI 网关与安全层（无本地大模型）"]
        GW["AI Gateway 2.0（OpenAI / Gemini 官方 API · 显式输出上限 · 预算发前拦截）"]
        SEC["Windows DPAPI 凭据隔离 · 敏感内容筛查 · EgressGuard 统一出站守卫"]
    end

    subgraph L2["L2 权威混合存储与灾备层"]
        DB["SQLite WAL + FTS5（唯一权威源 · 迁移 001–016）"]
        CAS["SHA-256 不可变对象存储（CAS）"]
        VAULT["Obsidian 9 目录 Vault 双向同步"]
        BKP["AES-256-GCM 密钥分离 3-2-1 加密备份（默认 D 盘）"]
    end

    subgraph L1["L1 多源只读摄取与发现层"]
        ING["文档解析（PDF/DOCX/PPTX/XLSX/HTML）· 网页剪藏 · 聊天/项目归档"]
        DISC["受控目录只读扫描 · Watchdog 监控 · GitHub Level 1-3 只读分析"]
    end

    GUI --> BR
    AI_CLIENTS --> MCP
    AI_CLIENTS --> API
    OBS <--> VAULT
    BR & MCP & API --> L4
    AUTO --> VAULT & NOTION & BKP
    L4 --> GW & SEC
    L4 & L1 --> DB & CAS
    DB & CAS --> VAULT & NOTION & BKP
```

---

## 桌面端工作站与三端自动守护

**记忆工坊** 提供星仪、项目、记忆、灯箱、知识、人脉、信号桥、同步和检修九个工作面。记忆升为 A 级需要逐条核对和原生确认。灯箱引用具体版本，知识桌按九步显示手稿进度。凭据配置与恢复从经典界面进入。

**经典桌面端** 采用 **方案 B1「温润笔记感」暖灰纸感视觉体系**（暖底 `#F5F3EF`、实色暖灰侧栏 `#EDEAE4`、纸白浮起卡片 `#FFFDF9`、墨蓝主操作色 `#2F4A8A`），全部 15 个导航视图按 5 组清晰分区，并支持将低频系统运维组一键折叠：

| 导航分组 | 包含视图 | 核心职责 |
| :--- | :--- | :--- |
| **日常** | 总览仪表盘、智能检索 | 快捷录入（记记忆 / 记朋友 / 导入资产）、验证覆盖率进展、**三端自动同步与灾备面板**、中英无空格组合词秒搜 |
| **知识沉淀** | 个人记忆中心、人际关系表、知识库、知识图谱 | A/B/C/D 分布与溯源时间线、高敏审批、人物画像与互动手账、7 类有据关系矢量图谱与冲突裁决 |
| **项目与资产** | 项目管理、资产中心 | 项目全生命周期档案、类型 Chip 快捷筛选、16:10 高 DPI 图片/SVG/GIF/安全文本预览与版本验证 |
| **数据接入** | 监控源与扫描、GitHub 仓库、Notion 同步 | 受控目录 Watchdog 监控、GitHub 公私仓只读分析、Notion 受控云端镜像同步（超长正文防截断合并与冲突裁决） |
| **系统运维（可折叠）** | Agent · MCP · 复盘、AI 模型与成本、后台任务、备份中心、系统设置与日志 | 39 MCP 工具权限概览、OpenAI/Gemini 密钥与预算监控、任务队列、D 盘加密备份与脱敏 JSONL 实时日志 |

---

## 跨 AI 共享记忆协议（MCP + REST API）

源码版工作台通过 Qt WebChannel 调用进程内的私有接口，未新增网络监听。独立 HTTP API 只接受本机 `127.0.0.1` 上主机和端口匹配且不含 `Origin` 的客户端请求。外部调用不能代替本人确认记忆升级。

- **FastMCP Server（三档 Profile + 4 级权限真实交集过滤）**：
  - **推荐低熵档位**：`--profile readonly`（仅暴露 `pmos_brief`、`pmos_search`、`pmos_read` 3 个核心只读工具）与 `--profile core`（增加幂等候选提议工具 `pmos_propose`，首包 ≤ 2 KiB、无越权升格与无感改星）；
  - **兼容全量档位（`--profile full`，39 工具）**：覆盖资产与项目检索/登记/复用分析、个人长期记忆（`memory_*`）、结构化知识与图谱（`knowledge_*`）、人际关系表（`people_*`）及复盘与同步，并按客户端权限等级真实裁剪 `tools/list`（`read` 仅见 20 个只读工具）；
  - **4 级权限与可信度护栏**：`read` / `candidate_submission` / `metadata_update` / `admin`，全局刻意不暴露物理删除或覆写原文件工具；外部 MCP 禁止自封 A 级、禁止直接打星、禁止空证据或同提交者自证 `verified`；全部出站载荷统一经 `app/security/egress.py` 拦截受限内容。
- 客户端配置模板见 `config/mcp_examples/`（覆盖 Antigravity / Codex / Gemini / OpenCode）与 [docs/MCP_SETUP.md](docs/MCP_SETUP.md)、[docs/CHATGPT_PROMPT_AND_SETUP.md](docs/CHATGPT_PROMPT_AND_SETUP.md)。

---

## Obsidian 9 目录 Vault 结构

在 Obsidian 中通过 **「打开本地仓库（Open folder as vault）」** 指向 `data/vault/`（安装版默认位于 `%LOCALAPPDATA%\ProjectMemoryOS\data\vault`），即可与 SQLite 保持受控双向同步：

```text
data/vault/
├── Homepage.md                 # 认知仪表盘首页（适配 Obsidian Homepage 插件）
├── 00-Inbox/                   # 待消化剪藏收件箱（适配 Obsidian Web Clipper）
├── 01-Sources/                 # 原始文档 / 网页 / 聊天 / 仓库来源索引
├── 02-Knowledge/               # 结构化知识笔记（含来源引用、置信度与 aliases）
├── 03-Projects/                # 项目档案（目标、计划、进展、技术笔记、复盘）
├── 04-People/                  # 个人身份与人际关系表（单向导出，含双链与互动时间线）
├── 05-Goals/                   # 长期目标、原则与稳定偏好
├── 06-Experiences/             # 个人经历、关键决策与日报/周报复盘
├── 07-Relations/               # Knowledge-Map.md 与主题星团索引（适配 3D Galaxy View）
└── 99-System/                  # 模板与同步状态元数据
```

---

## 安全、隐私与 3-2-1 加密灾备

系统默认**零外部配置即可离线完整运行**本地检索、个人记忆、人际关系表、Obsidian Vault、桌面工作站与加密备份。如需开启云端能力，所有凭据仅经桌面端写入 **Windows DPAPI** 系统加密库，严禁明文落盘：

1. **零明文密钥与日志强脱敏**：`app/core/logging_config.py` 对 `sk-*`、`AIza*`、`gh*`、`ntn_*`、`secret_*`、`pmos_*`、`Bearer` 与私钥头强制脱敏；UI 严禁明文回显任何凭据。
2. **仅限本机回环**：FastAPI REST API 默认锁定 `127.0.0.1:8765`，默认拒绝非回环监听且强制 Bearer / X-API-Key 鉴权。
3. **禁止本地大模型 & 预算硬限**：AI 网关仅调用官方 OpenAI / Gemini REST API，受 `$10/月`、`$2/日` 预算硬门禁保护，绝不自动抬高额度。
4. **3-2-1 AES-256-GCM 加密备份**：默认备份至 `D:\ProjectMemoryOSBackups`（无 D 盘时自动回退可用非系统盘，可在桌面端自由切换），密钥与归档严格分离；支持防篡改深度校验与隔离灾难恢复，强烈建议定期执行 `pmos backup export-key --output <独立U盘路径>` 离线保管主密钥。

---

## 环境变量覆盖

所有存储目录均支持环境变量动态覆盖（源码版、安装版与便携版均生效）：

- `PMOS_PROJECT_ROOT`：显式指定可写运行根目录
- `PMOS_DATA_DIR`：指定数据目录（SQLite、CAS 与默认 Vault）
- `PMOS_VAULT_DIR`：指定 Obsidian Vault 路径
- `PMOS_BACKUPS_DIR`：指定主备份目录（默认 `D:\ProjectMemoryOSBackups`）
- `PMOS_LOGS_DIR`：指定结构化日志与脱敏诊断目录
- `PMOS_CONFIG_DIR`：指定 YAML 配置目录
- `PMOS_LOG_LEVEL`：`DEBUG` / `INFO` / `WARNING` / `ERROR`

---

## 仓库目录结构

```text
ProjectMemoryOS/
├── app/                # 核心应用包（v2.1.0）
│   ├── core/           # 配置（含冻结/便携路径解析）、日志脱敏、统一分类投影（facets.py）、诊断、项目管理、资产/版本、审计、任务队列与容器
│   ├── storage/        # SQLite WAL 串行写队列、防篡改迁移（001–016）、SHA-256 CAS
│   ├── retrieval/      # FTS5 + 中文双字词元联合检索引擎
│   ├── discovery/      # 受控目录扫描、Watchdog 实时监控、排除规则与视觉策展器
│   ├── ingestion/      # 多源文档/网页/聊天/历史项目只读解析
│   ├── ai_gateway/     # OpenAI / Gemini 官方网关、运行时切模型、显式输出上限与预算发前拦截
│   ├── classification/ # 6 维价值评估、版本哈希绑定验证、防伪知识库与 7 阶段准入
│   ├── wiki/           # 9 步 LLM Wiki 流水线与 Inbox 自动处理
│   ├── graph/          # 7 类有据知识图谱、最短路径与冲突台
│   ├── memory/         # Personal Knowledge Model（A/B/C/D + 审批回滚）& 人际关系表 PeopleManager
│   ├── vault/          # Obsidian 9 目录双向同步、aliases 防幽灵节点与主题星团
│   ├── automation/     # Obsidian / Notion / 加密备份低风险自动守护调度器
│   ├── github/         # GitHub REST API Level 1-3 只读分析
│   ├── notion/         # Notion 受控云端镜像（超长正文防截断合并、分页拉取、路径脱敏与冲突拦截）
│   ├── backup/         # AES-256-GCM 密钥分离加密备份、脱盘覆盖审计、高星 CAS 托管与隔离恢复
│   ├── security/       # Windows DPAPI 凭据库、双层敏感筛查与统一出站守卫（egress.py）
│   ├── api/            # FastAPI 本机回环统一记忆 REST API（/api/v1）
│   ├── mcp/            # FastMCP（readonly/core/full 档位、39 工具、5 类只读 Resources、3 Prompts 与内置 Skill Hub）
│   ├── desktop/        # PySide6 桌面壳、内嵌资源（workbench.rcc）和经典视图
│   ├── workbench/      # 工作台私有接口、同源分类检索、预览、授权与事件
│   └── cli.py          # 统一命令入口（pmos + pmos-init/doctor/api/mcp/desktop/search/backup）
├── config/             # 脱敏默认 YAML 配置与最小权限 MCP 客户端模板
├── migrations/         # 非破坏性 SQL 迁移脚本（001–016，SHA-256 防篡改）
├── packaging/          # Windows 打包入口、PyInstaller 多入口 spec 与 Inno Setup 6 安装向导脚本
├── scripts/            # install.ps1 / start.ps1 / build_release.ps1 / doctor.py 等运维与打包脚本
├── tests/              # 32 个测试模块（145 项用例），覆盖迁移、安全护栏、计费、同步、分类、备份和工作台
├── workbench/          # React、TypeScript 源码、锁文件、资源构建与离屏验收
├── docs/               # 架构、迁移、API、MCP、部署、使用、灾备与外部接入全套指南
├── CHANGELOG.md        # 完整版本变更日志（与 docs/CHANGELOG.md 同步）
└── PROJECT_REPORT.md   # 中文项目汇报总览（含六层架构图、调用链、测试与修改记录）
```

---

## 完整文档索引

- **记忆工坊** · [日常操作与离线构建](workbench/README.md) · [设计目标与验收标准](docs/FRONTEND_CREATIVE_DESIGN_SPEC.md)

- **第一性原则与 AI 协作**：[第一性原则与演进计划（FIRST_PRINCIPLES_AND_PLAN.md）](docs/FIRST_PRINCIPLES_AND_PLAN.md) · [给 AI 看的操作说明（AI_AGENT_PLAYBOOK.md）](docs/AI_AGENT_PLAYBOOK.md)
- **总览与发布**：[版本变更日志（CHANGELOG.md）](CHANGELOG.md) · [项目中文汇报（PROJECT_REPORT.md）](PROJECT_REPORT.md) · [测试与恢复演练报告（TEST_REPORT.md）](docs/TEST_REPORT.md)
- **架构与协议**：[2.0 六层总体架构](docs/ARCHITECTURE_V2.md) · [数据库无损迁移方案](docs/DATABASE_MIGRATION.md) · [统一 Memory REST API 规范](docs/API_DESIGN.md) · [跨 AI MCP Server 设计](docs/MCP_DESIGN.md) · [个人知识模型与图谱 Schema](docs/KNOWLEDGE_SCHEMA.md)
- **安装、使用与灾备**：[部署与安全授权指南](docs/DEPLOYMENT_GUIDE.md) · [日常使用与跨 AI 协作手册](docs/USER_GUIDE.md) · [备份校验与灾难恢复指南](docs/RECOVERY_GUIDE.md) · [故障排查与诊断手册](docs/TROUBLESHOOTING.md)
- **安全与外部接入**：[安全架构与合规说明](docs/SECURITY.md) · [MCP 多客户端配置](docs/MCP_SETUP.md) · [ChatGPT 便携协议与提示词](docs/CHATGPT_PROMPT_AND_SETUP.md) · [OpenAI 配置](docs/OPENAI_SETUP.md) · [Gemini 配置](docs/GEMINI_SETUP.md) · [GitHub 集成](docs/GITHUB_SETUP.md) · [Notion 同步配置](docs/NOTION_SETUP.md)

## 许可 / License

本仓库中由 phhde2006 持有版权的原创内容采用 [MITNC-1.0](LICENSE)（MIT + NO CLAUDE）。第三方代码、依赖、数据和素材仍按原许可使用，原有署名与声明保留。
