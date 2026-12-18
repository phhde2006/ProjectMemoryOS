# Project Memory OS — MCP Server 与本地 REST API 接入指南（MCP_SETUP.md）

> **状态声明（严格区分原则）**  
> - **Implemented & Tested & Verified**：`Project Memory OS` 的 MCP Server（19 个工具、4 级权限、stdio/HTTP 协议）、FastAPI `/api/v1` 本地鉴权接口、以及双独立客户端共享数据库并发访问已在自动化测试（含真实 `stdio` 子进程 JSON-RPC 握手测试）中验证通过。  
> - **Not yet configured**：下方提供的 Codex / OpenCode / Gemini / Antigravity 客户端配置模板需由用户按需写入对应客户端的本地配置文件；在您实际于目标客户端发起测试调用前，系统不会宣称第三方外部客户端已自动连上。

---

## 1. 权限等级说明（显式 4 级控制）

MCP Server 通过 `--permission-level` 或环境变量 `PMOS_MCP_PERMISSION_LEVEL` 控制每个 AI 客户端的权限边界：

| 权限等级 | 允许调用的工具范围 | 适用场景推荐 |
| --- | --- | --- |
| `read` | 仅检索与上下文读取（`search_assets`, `get_asset`, `search_projects`, `get_project_context`, `get_related_assets`, `search_knowledge`, `list_recent_assets`, `get_job_status`, `list_registered_sources`, `find_reusable_components`, `get_asset_usage_guide`, `get_knowledge_context`） | 只读问答助手、代码评审助手 |
| `candidate_submission` | 在 `read` 基础上允许提交候选资产、验证证据、知识条目与项目会话（`register_asset`, `record_validation`, `register_knowledge`, `create_project_context`） | 日常编码 Agent（默认推荐最低写权限） |
| `metadata_update` | 在 `candidate_submission` 基础上允许修改资产描述、标签与使用说明（`update_asset_metadata`） | 信任的个人主力开发客户端（默认值） |
| `admin` | 在 `metadata_update` 基础上允许触发受控后台任务（`scan_source`, `sync_notion`） | 个人主控运维客户端 |

> **安全红线**：无论赋予何种权限等级，MCP Server **绝不暴露**无限制资产删除、项目删除、修改原始项目文件或执行外部未知代码的工具；所有提交均经由敏感凭据筛查（拦截私钥、API Key 等），所有越权与写入操作均记录至 `audit_logs`。

---

## 2. 全部 19 个 MCP 工具速览

- **Search and Read（7 个）**：`search_assets`、`get_asset`、`search_projects`、`get_project_context`、`get_related_assets`、`search_knowledge`、`list_recent_assets`
- **Submission（4 个）**：`register_asset`、`record_validation`、`register_knowledge`、`update_asset_metadata`
- **Automation（4 个）**：`scan_source`（异步返回 `job_id`）、`get_job_status`、`sync_notion`（异步返回 `job_id`）、`list_registered_sources`
- **Reuse（4 个）**：`find_reusable_components`、`get_asset_usage_guide`、`get_knowledge_context`、`create_project_context`

---

## 3. 各 AI 客户端配置示例（Windows 11）

以下配置模板已同步存放在 `config/mcp_examples/` 目录，可直接复制使用（若您移动了项目目录，请同步修改其中的 `.venv\Scripts\python.exe` 与 `scripts\run_mcp.py` 路径）。

### 3.1 Codex（`~/.codex/config.toml`）

模板文件：`config/mcp_examples/codex_mcp.toml`

```toml
[mcp_servers.project_memory_os]
command = "C:/path/to/ProjectMemoryOS/.venv/Scripts/python.exe"
args = [
  "C:/path/to/ProjectMemoryOS/scripts/run_mcp.py",
  "--transport", "stdio",
  "--client-name", "codex",
  "--permission-level", "metadata_update"
]
```

### 3.2 OpenCode（`opencode.json`）

模板文件：`config/mcp_examples/opencode_mcp.json`

```json
{
  "mcp": {
    "project-memory-os": {
      "type": "local",
      "command": [
        "C:/path/to/ProjectMemoryOS/.venv/Scripts/python.exe",
        "C:/path/to/ProjectMemoryOS/scripts/run_mcp.py",
        "--transport",
        "stdio",
        "--client-name",
        "opencode",
        "--permission-level",
        "metadata_update"
      ],
      "enabled": true
    }
  }
}
```

### 3.3 Gemini CLI / Gemini 兼容 MCP 客户端（`~/.gemini/settings.json`）

模板文件：`config/mcp_examples/gemini_mcp.json`

```json
{
  "mcpServers": {
    "project-memory-os": {
      "command": "C:/path/to/ProjectMemoryOS/.venv/Scripts/python.exe",
      "args": [
        "C:/path/to/ProjectMemoryOS/scripts/run_mcp.py",
        "--transport",
        "stdio",
        "--client-name",
        "gemini",
        "--permission-level",
        "candidate_submission"
      ]
    }
  }
}
```

### 3.4 Antigravity / 其他标准 JSON MCP 客户端

模板文件：`config/mcp_examples/antigravity_mcp.json`

```json
{
  "mcpServers": {
    "project-memory-os": {
      "command": "C:/path/to/ProjectMemoryOS/.venv/Scripts/python.exe",
      "args": [
        "C:/path/to/ProjectMemoryOS/scripts/run_mcp.py",
        "--transport",
        "stdio",
        "--client-name",
        "antigravity",
        "--permission-level",
        "admin"
      ]
    }
  }
}
```

---

## 4. 本地 REST API 启动与鉴权说明

本地 REST API 默认仅绑定 `127.0.0.1:8765`（严禁默认暴露至公网/局域网），并要求除 `/api/v1/health` 以外的所有路由携带本地 Token。

### 首次启动并自动生成 DPAPI 加密 Token

```powershell
& "C:\path\to\ProjectMemoryOS\.venv\Scripts\python.exe" `
  "C:\path\to\ProjectMemoryOS\scripts\run_api.py" --init-token
```

也可在运行前通过环境变量临时提供（不会落盘任何明文配置）：

```powershell
$env:PMOS_LOCAL_API_TOKEN = "<your-local-secret-token>"
& "C:\path\to\ProjectMemoryOS\.venv\Scripts\python.exe" `
  "C:\path\to\ProjectMemoryOS\scripts\run_api.py"
```

### 本地接口健康与搜索验证示例

```powershell
# 1. 健康探活（无需 Token，仅返回最小状态）
Invoke-RestMethod http://127.0.0.1:8765/api/v1/health

# 2. 中文资产检索（携带 Bearer Token）
$headers = @{ Authorization = "Bearer $env:PMOS_LOCAL_API_TOKEN" }
$body = @{ text = "品牌海报"; limit = 5 } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/v1/search -Headers $headers -ContentType "application/json" -Body $body
```

---

## 5. 常见排查要点

1. **stdio 模式报错非 JSON 输出**：确保没有在启动脚本或环境中启用 `console_output: true`；`settings.yaml` 默认仅写入 JSONL 轮转日志文件以保护 stdout 协议帧纯净。
2. **权限被拒绝（PermissionDeniedError）**：检查客户端配置中的 `--permission-level`（例如 `scan_source` 需要 `admin`，`register_asset` 需要至少 `candidate_submission`）。
3. **多客户端并发写入**：系统启用 SQLite WAL 模式 + 串行写队列 + `BEGIN IMMEDIATE` 有界锁重试，支持 Codex、Gemini、Antigravity 等多个独立进程同时访问同一本地数据库。
