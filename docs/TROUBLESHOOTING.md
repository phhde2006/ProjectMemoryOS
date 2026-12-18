# 故障排查与运维诊断手册（TROUBLESHOOTING）

本文档汇总 `Project Memory OS v1.0.0` 在 Windows 11 环境下安装、启动、MCP 多客户端联调、加密备份恢复及外部集成时的常见问题与标准排查步骤。

---

## 1. 第一步：运行一键健康诊断与导出脱敏诊断包

遇到任何异常时，请先执行内置诊断工具（绝不会打印或导出任何明文密钥）：

```powershell
# 查看系统健康状态、SQLite 完整性、迁移版本与 12 步首次运行就绪清单
.\scripts\start.ps1 -Mode doctor

# 导出全脱敏诊断报告 JSON（默认输出至 logs\diagnostics\pmos_diagnostics_*.json）
.\scripts\start.ps1 -Mode doctor -ExportDiagnostics
```

也可在桌面客户端 **「系统设置」** 页面点击 **「查看首次运行就绪清单 (12 步)」** 或 **「导出脱敏诊断包」**。

---

## 2. 安装与 PowerShell 环境问题

### 2.1 PowerShell 禁止运行 `.ps1` 脚本（`UnauthorizedAccess` / 执行策略受限）
- **原因**：Windows 默认 `Restricted` 执行策略阻止本地未签名脚本运行。
- **解决**（仅对当前用户放行，安全且持久）：
  ```powershell
  Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
  ```
  或单次绕过执行：
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -UseTsinghuaMirror
  ```

### 2.2 官方 PyPI 下载 PySide6 / 依赖缓慢或超时
- **解决**：使用安装脚本内置的国内清华镜像开关：
  ```powershell
  .\scripts\install.ps1 -UseTsinghuaMirror -IncludeDev
  ```

### 2.3 桌面端中文显示异常或字体模糊
- **解决**：系统默认优先使用 Windows 微软雅黑（`Microsoft YaHei UI`）。如果在离屏/容器测试环境中运行 Qt，可设置环境变量 `QT_QPA_FONTDIR=C:\Windows\Fonts`。

---

## 3. SQLite 数据库锁与并发访问问题

### 3.1 提示 `database is locked`
- **背景**：系统已默认开启 `WAL` 日志模式、5000ms `busy_timeout`、进程内串行写队列与跨进程 `BEGIN IMMEDIATE` 退避重试。
- **排查**：
  1. 确认没有使用第三方 DB 浏览器（如 DB Browser for SQLite）以未提交写事务独占锁住 `data\database\project_memory_os.db`。
  2. 检查是否存在残留僵尸进程占用了数据库文件：
     ```powershell
     Get-Process python | Select-Object Id, ProcessName, StartTime
     ```
  3. 检查迁移与完整性：运行 `.\scripts\start.ps1 -Mode doctor`，确认 `db_integrity` 为 `ok`。

### 3.2 误将迁移脚本修改导致启动报校验和冲突（`MigrationError`）
- **原因**：`schema_migrations` 表保存了已执行 SQL 文件的 SHA-256 校验和，防止历史迁移被悄悄篡改。
- **解决**：不要修改已应用的 `migrations/001~005_*.sql`；如需演进表结构，必须新增下一个序号（如 `006_xxx.sql`）的非破坏性迁移文件。

---

## 4. 本地 REST API 与鉴权问题

### 4.1 API 启动报错：`安全策略禁止绑定非回环地址`
- **原因**：系统强制拒绝绑定 `0.0.0.0` 或局域网 IP，以防个人私有资产暴露给外部网络。
- **解决**：始终使用 `127.0.0.1` 或 `localhost` 启动（默认即 `127.0.0.1:8765`）。

### 4.2 请求 `/api/v1/*` 返回 `401 Unauthorized`
- **原因**：除 `/api/v1/health` 外，所有 REST API 默认强制要求本地高熵 Token。
- **解决**：
  1. 若尚未生成 Token，请使用 `.\scripts\start.ps1 -Mode api -InitToken` 或在桌面端 **「系统设置」→「生成 / 轮换本地 API Token」** 完成初始化。
  2. 调用方需在请求头传入 `Authorization: Bearer <token>` 或 `X-API-Key: <token>`。

### 4.3 端口 `8765` 已被占用
- **解决**：通过 `-Port` 参数指定空闲回环端口，例如：
  ```powershell
  .\scripts\start.ps1 -Mode api -Port 8769 -InitToken
  ```

---

## 5. MCP 多客户端联调问题（Codex / OpenCode / Gemini / Antigravity）

### 5.1 客户端连接 `stdio` MCP Server 后解析失败 / 握手超时
- **最常见原因**：启动包装脚本或 Python 环境向 `stdout` 打印了普通文本，污染了 JSON-RPC 帧流。
- **解决**：
  1. 务必使用 `scripts\run_mcp.py --transport stdio` 或 `.\scripts\start.ps1 -Mode mcp`（两者均严格禁止在 stdio 模式下向 stdout 输出多余日志）。
  2. 确认 `config/settings.yaml` 中 `logging.console_output: false`（默认已关闭控制台日志输出，日志统一写入 `logs/project_memory_os.jsonl`）。
  3. 参照 `docs/MCP_SETUP.md` 与 `config/mcp_examples/` 检查 Python 解释器绝对路径是否正确指向 `.venv\Scripts\python.exe`。

### 5.2 Agent 调用写工具被拒绝（`PermissionDeniedError`）
- **原因**：当前 MCP 会话运行在 `read` 或 `candidate_submission` 权限级别。
- **解决**：在对应客户端配置中按需调整 `--permission-level`（`read` / `candidate_submission` / `metadata_update` / `admin`）。注意：即便在 `admin` 级别，也不存在删除资产或清空数据库的工具。

---

## 6. 凭据、备份与灾难恢复问题

### 6.1 换机或重装 Windows 后原 DPAPI 凭据无法解密
- **原因**：Windows DPAPI 加密绑定于当前系统用户配置文件与机器 SID，换机后原 `credentials.dpapi.json` 无法直接解密。
- **解决**：
  1. **备份恢复**：使用你提前离线导出并异地妥善保管的独立主密钥文件恢复数据：
     ```powershell
     .\.venv\Scripts\python.exe scripts\backup_tool.py restore `
       --archive "D:\OffsiteBackups\pmos_backup_xxx.pmosbak.enc" `
       --target-data-dir "D:\ProjectMemoryOSData" `
       --key-file "E:\OfflineVault\pmos_master.key"
     ```
  2. **外部 API 凭据**：在新机器上重新录入 OpenAI / Gemini / GitHub / Notion 凭据，并重新生成本地 API Token。

### 6.2 备份校验报错：`GCM 认证失败` 或 `SHA-256 不匹配`
- **原因**：备份文件传输损坏、存储介质坏道、文件被篡改，或使用了错误的解密密钥文件。
- **解决**：立即切换至 3-2-1 策略中的另一份完好副本（次级本地盘副本或异地云端副本）执行 `verify` 与 `restore`，切勿强行导入校验失败的归档。

### 6.3 导出离线密钥被系统拒绝
- **原因**：`backup_tool.py export-key` 强制禁止将主密钥导出到主/次/异地任何备份目录内。
- **解决**：将 `--output` 指向独立加密 U 盘、密码管理器离线目录或其他非备份路径。

---

## 7. Notion 同步问题

- **状态显示 `blocked_sensitive`**：正常安全拦截行为；含敏感特征或被标为 `sensitive_excluded` 的本地记录绝不会上传到 Notion。
- **状态显示 `conflict`**：系统检测到你在 Notion 网页端手动修改了镜像页面；为保护本地 SQLite 权威数据不被覆盖，系统自动暂停该条目的覆盖并记录冲突详情。若确认以本地为准，可在复核后执行全量同步覆盖或手动合并。
- **网络故障导致 `pending_retry`**：无需人工重传，待网络恢复后在桌面端 **「Notion 同步」** 点击 **「重试失败队列」** 即可断点续传。

---

## 8. 日志文件位置说明

- 主结构化运行日志（JSON Lines，自动轮转 10MB × 5）：`logs/project_memory_os.jsonl`
- `-Mode all` 随启 REST API 进程日志：`logs/api_service_stdout.log`、`logs/api_service_stderr.log`
- 脱敏诊断快照归档：`logs/diagnostics/pmos_diagnostics_*.json`
