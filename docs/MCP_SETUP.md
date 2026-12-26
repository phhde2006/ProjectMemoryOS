# 记忆工坊 3.0 · MCP 与本机 REST 接入

从只读访问开始。先用一个客户端确认工具能正常读取目标资料库，再按需要添加其他客户端或开放提议权限。安装版和便携版可直接调用随附的 `pmos.exe`。只使用 stdio MCP 时，无须常驻 API 服务，也无须填写模型 API 密钥。

## 1. 确认入口和资料库

在应用程序目录中打开 PowerShell。

```powershell
(Resolve-Path .\pmos.exe).Path
.\pmos.exe --version
.\pmos.exe doctor --json
```

记下第一行返回的可执行文件绝对路径。检查 `version` 和 `paths.db_path`，避免客户端连接到新建的空库。诊断输出可能包含本机路径，分享前请先脱敏。

| 运行方式 | command | args 的第一项 | 默认根目录 |
| --- | --- | --- | --- |
| 安装版 | 应用目录内的 `pmos.exe` | `mcp` | `%LOCALAPPDATA%\ProjectMemoryOS` |
| 便携版 | 解压目录内的 `pmos.exe` | `mcp` | 含 `PORTABLE_MODE` 的解压目录 |
| 源码版 | 仓库内 `.venv\Scripts\python.exe` | 仓库内 `scripts\run_mcp.py` 的完整路径 | 仓库根目录 |

自定义 `PMOS_PROJECT_ROOT` 等变量时，确保桌面和客户端指向同一库。避免为所有应用设置不必要的全局覆盖值。凭据不要写进 MCP 参数或配置文件。

## 2. 配置客户端

[首页的 TOML 与 JSON 示例](../README.md#先用只读-mcp)可直接用于安装版和便携版。请将示例路径替换为实际绝对路径，将新条目合并到已有配置，保留无关服务。

| 使用端 | 如何找到配置 | 建议的 `--client-name` |
| --- | --- | --- |
| Codex | `%CODEX_HOME%\config.toml`，未自定义时为 `%USERPROFILE%\.codex\config.toml`。合并到 `mcp_servers` | `codex` |
| Claude Desktop | 从应用打开开发者设置中的 MCP 配置，合并到 `claude_desktop_config.json` 的 `mcpServers` | `claude` |
| Antigravity | 从当前客户端的 MCP 管理入口打开正在使用的 `mcp_config.json`，合并到 `mcpServers` | `antigravity` |

源码用户还可参考 [Codex](../config/mcp_examples/codex_mcp.toml)、[Antigravity](../config/mcp_examples/antigravity_mcp.json)、[Gemini](../config/mcp_examples/gemini_mcp.json) 和 [OpenCode](../config/mcp_examples/opencode_mcp.json) 模板。不同客户端的配置格式与支持能力各异。

在源码根目录手动检查入口时可运行下面的命令。stdio 会等待 MCP 消息，看到命令行处于等待状态是正常的。按 `Ctrl+C` 结束，由客户端在需要时启动服务。

```powershell
.\.venv\Scripts\python.exe .\scripts\run_mcp.py --transport stdio --profile readonly --permission-level read --client-name codex
```

## 3. 确定工具与权限

两个选项同时生效。`--profile` 选择工具组，`--permission-level` 决定允许执行哪些操作。建议始终显式给出两项。

| 工具组 | 允许的工具 |
| --- | --- |
| `readonly` | `pmos_brief`、`pmos_search`、`pmos_read`，无写入口 |
| `core` | 三个读工具。权限至少是 `candidate_submission` 时增加 `pmos_propose` |
| `full` | 使用完整工具集的命名，依据权限过滤，最高 39 个工具。详见[权限映射](../app/mcp/permissions.py) |

| 权限 | 用途 |
| --- | --- |
| `read` | 查询和读取上下文，适合默认接入 |
| `candidate_submission` | 可提交候选内容。在允许的工具组内，可登记记录或关联会话 |
| `metadata_update` | 可更新部分既有元数据、标签或记录，授予前请核对需要修改的范围 |
| `admin` | 可触发受控后台任务，如已登记来源的扫描。仅在明确需要这些操作时使用 |

客户端额外设置的工具白名单、禁用列表或授权规则也会影响可用工具。`full` 并不会取消权限检查。完整设计见 [MCP 说明](MCP_DESIGN.md)。

## 4. 验证一次真实读取

1. 重新载入配置或重启客户端。检查工具列表中能否看到与工具组匹配的名称。
2. 在使用 `readonly` 的客户端请求“调用 pmos_brief，goal 为继续整理观测记录”。`goal` 必填。新库可能返回空摘要。
3. 用 `pmos_search(kind="project", q="观测")` 搜索已建立的示例项目。如有命中，使用返回的带版本 `ref` 请求 `pmos_read`，不要编造引用。
4. 在「07 跨 AI 共享」核对活动与客户端。ChatGPT 分组包含 Codex，Antigravity 分组包含 Gemini，Claude 分组包含 Claude Desktop。这里展示的是活动归类，不能代替对应客户端实际的连接测试。

如果活动正常但“已配置”未亮，先核对客户端正在使用的文件、路径、工具过滤条件与资料库。本机识别只读取可核实的本地配置。自定义启动脚本、网络地址、其他客户端或非常规目录可能无法自动识别。旧的活动回执也不能证明本次连接在线。

## 5. 选择性启动本机 REST API

用于本机脚本或应用集成时，在安装目录单独运行服务。桌面端已打开时，使用 `--no-worker` 将任务调度留给桌面端。`--init-token` 仅在没有现有令牌时初始化。

```powershell
.\pmos.exe api --host 127.0.0.1 --port 8765 --init-token --no-worker
```

在另一个窗口访问 `http://127.0.0.1:8765/api/v1/health`。读取项目等受保护接口需要 `Authorization: Bearer <token>` 或 `X-API-Key`。请使用本机凭据管理或仅当前进程可见的受控环境，避免把真实令牌写进终端历史、示例或日志。停止服务时按 `Ctrl+C`。

若返回 401，先核对调用程序是否仍使用旧令牌。界面中更换令牌会使旧值失效。需要详细字段时参考 [REST 设计](API_DESIGN.md) 与[当前服务实现](../app/api/server.py)。
