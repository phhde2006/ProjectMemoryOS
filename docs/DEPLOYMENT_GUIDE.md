# Project Memory OS 2.0 部署与外部授权指南（DEPLOYMENT_GUIDE.md）

> **3.0 使用提示**　以下保留旧版资料。当前安装、工作台、MCP 与备份入口见[首页使用指南](../README.md)和[3.0.0 更新说明](releases/v3.0.0.md)。

---

## 1. 运行环境要求

- **操作系统**：Windows 11（支持 Windows DPAPI 凭据隔离与原生桌面端）
- **Python**：Python 3.11+（本项目 `.venv` 已配置 Python 3.12.13）
- **可选桌面软件**：Obsidian（将 Vault 指向 `ProjectMemoryOS\data\vault` 或自定义 `PMOS_VAULT_DIR`）

---

## 2. 快速安装与启动命令（PowerShell）

```powershell
cd C:\path\to\ProjectMemoryOS

# 1. 幂等安装/更新依赖与迁移（含 006_personal_memory_os_v2.sql）
.\scripts\install.ps1 -UseTsinghuaMirror -IncludeDev

# 2. 启动 PySide6 2.0 中文桌面工作台（推荐）
.\scripts\start.ps1 -Mode desktop

# 3. 同时启动本机回环 REST Memory API (127.0.0.1:8765) + 桌面端
.\scripts\start.ps1 -Mode all -InitToken

# 4. 仅启动 MCP Server 2.0（stdio 模式，暴露全部 34 个工具）
.\scripts\start.ps1 -Mode mcp

# 5. 执行系统健康诊断并导出全脱敏诊断报告
.\scripts\start.ps1 -Mode doctor -ExportDiagnostics
```

---

## 3. 环境变量覆盖说明

所有路径均可无侵入覆盖，避免硬编码盘符：

| 环境变量 | 作用 | 默认值 |
| :--- | :--- | :--- |
| `PMOS_DATA_DIR` | 数据库、CAS 与默认 Vault 根目录 | `<项目根目录>/data` |
| `PMOS_VAULT_DIR` | 指定自定义 Obsidian Vault 路径 | `<PMOS_DATA_DIR>/vault` |
| `PMOS_LOGS_DIR` | 结构化脱敏日志与诊断导出目录 | `<项目根目录>/logs` |
| `PMOS_BACKUPS_DIR` | 本地主加密备份目录 | `<项目根目录>/backups` |
| `PMOS_MCP_PERMISSION_LEVEL` | MCP 会话权限等级（`read`/`candidate_submission`/`metadata_update`/`admin`） | `metadata_update` |
| `PMOS_MCP_CLIENT_NAME` | 审计日志中记录的外部 Agent 名称 | `mcp_client` |

---

## 4. 需要您手动执行的外部授权步骤

> 本系统遵循“绝不明文落盘密钥”原则，所有 API Key 均经由 Windows DPAPI 用户态加密存储。以下外部服务凭据可按需逐步配置，未配置前全部本地记忆、Obsidian Vault、图谱与离线 LLM Wiki 均可完整使用：

### 4.1 配置 OpenAI GPT API Key（启用 GPT 深度理解）
1. 在 OpenAI Platform 获取官方 API Key（`sk-...`）。
2. 打开桌面端 → 左侧导航 **「AI 模型与成本」** → 点击 **「配置 OpenAI Key (DPAPI)」** 粘贴保存。
3. 核对预算上限（默认日限 `$2.00`、月限 `$10.00`），按需切换模型（如 `gpt-4.1-mini` / `gpt-4.1`）。

### 4.2 配置 Google Gemini API Key（启用 Gemini 长文档理解）
1. 在 Google AI Studio 获取官方 Gemini API Key（`AIza...`）。
2. 在桌面端 **「AI 模型与成本」** → 点击 **「配置 Gemini Key (DPAPI)」** 粘贴保存。

### 4.3 配置 Notion Integration Token（启用双向云端同步）
1. 在 Notion Integrations 创建 Internal Integration，获取 `ntn_...` Token，并将目标根页面 Connect 给该集成。
2. 在桌面端 **「Notion 同步」** → 点击 **「配置 Notion Token (DPAPI)」** 粘贴保存（或运行 `python scripts\connect_integrations.py --notion-interactive`）。
3. 点击 **「提交增量同步任务」** 或 **「受控双向拉取远端变更」**。

### 4.4 连接 Obsidian 与推荐插件
1. 打开 Obsidian → 选择 **「打开本地仓库 (Open folder as vault)」** → 选择 `C:\path\to\ProjectMemoryOS\data\vault`。
2. （可选）安装 **Obsidian Homepage** 插件，主页目标指向 `Homepage.md`。
3. （可选）安装 **Obsidian Web Clipper** 浏览器扩展，将剪藏保存目录指向 `00-Inbox`。
4. **注意**：请勿安装自行维护独立记忆库的第三方 AI 记忆插件，避免与 PMOS 单一权威 SQLite 记忆库冲突。

### 4.5 接入外部 AI Agent（GPT / Codex / Gemini / Antigravity）
- 参考 `config/mcp_examples/` 中的模板（`codex_mcp.toml`、`gemini_mcp.json`、`opencode_mcp.json`、`antigravity_mcp.json`）将 `pmos-mcp` 注册为 MCP Server，即可让不同 AI 客户端通过 34 个标准工具共享同一套个人记忆、知识库与项目上下文。
- 如需让自定义 HTTP Agent 接入，先启动 `.\scripts\start.ps1 -Mode api -InitToken`，通过 `http://127.0.0.1:8765/api/v1` + `Authorization: Bearer <token>` 调用统一 Memory API。
