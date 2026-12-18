# Project Memory OS 安全架构与合规说明（SECURITY）

本文档定义 `Project Memory OS v1.0.0` 的安全边界、威胁防护模型、凭据隔离规范与日常安全运维准则。

---

## 1. 核心安全原则

1. **绝不修改原始项目文件**：本地扫描、Watchdog 监控、哈希计算、资产导入与评估流程对用户原有工程目录一律保持**严格只读**；从不执行删除、覆写或移动操作。
2. **绝不自动执行未知代码**：对本地发现脚本及 GitHub 外部仓库仅作静态结构分析与安全文本读取，绝不自动运行仓库内脚本、测试或安装命令。
3. **严禁明文落盘任何凭据**：API Key、OAuth/PAT Token、本地 REST API Token 及备份加密主密钥严禁写入源代码、YAML 配置、SQLite 数据库、JSONL 日志、审计表、诊断包、备份清单或 Git 仓库。
4. **严禁读取浏览器会话凭据**：禁止从 Chrome / Edge / Firefox Cookie 或本地缓存窃取 ChatGPT / Gemini / GitHub / Notion 登录态；仅支持用户显式录入官方 API 凭据。
5. **本地权威与回环最小暴露**：本地 REST API 默认仅绑定 `127.0.0.1`（禁止 `0.0.0.0` 或局域网地址暴露），默认强制 Bearer / `X-API-Key` 鉴权。
6. **绝不暴露无限制破坏性 MCP 工具**：全部 19 个 MCP 工具均不包含 `delete` / `drop` / `purge` / `remove` / `wipe` / `destroy` 等破坏性原语，并受 4 级最小权限矩阵约束。
7. **严禁未授权 AI 成本失控**：默认月消费上限 `$10`、日上限 `$2`、禁用静默付费回退（`allow_silent_paid_fallback: false`）、禁止自动提高预算上限。

---

## 2. 凭据隔离架构（Windows DPAPI）

`app/security/credentials.py` 封装了 Windows 原生 **Data Protection API (`CryptProtectData` / `CryptUnprotectData`)**，采用当前 Windows 用户上下文绑定的高强度加密存储：

- **存储位置**：`<data_dir>/security/credentials.dpapi.json`（已被 `.gitignore` 严格忽略，且备份打包默认跳过该目录，防止凭据随备份泄露）。
- **受管凭据槽位**：
  - `openai`：OpenAI 官方 API Key
  - `gemini`：Google Gemini 官方 API Key
  - `github`：GitHub 最小只读权限 PAT
  - `notion`：Notion Internal Integration Token
  - `figma`：可选 Figma Token
  - `local_api`：本地 REST API 高熵鉴权 Token（格式 `pmos_<token>`）
  - `backup_encryption_key`：备份归档 AES-256-GCM 主密钥
- **界面与接口零回显**：桌面客户端、REST API、MCP 工具与 `pmos-doctor` 仅允许返回脱敏状态字典（`configured`, `source`, `masked_preview`，例如 `sk-***7788`），任何路径均无法读回明文密钥。

---

## 3. 双层敏感内容筛查与排除规则

`app/discovery/exclusions.py` 与 `app/security/screening.py` 构成两道纵深防线：

1. **路径与目录级排除（`config/exclusions.yaml`）**：
   - 自动排除 `.git`、`node_modules`、`.venv`、`dist`、`build`、`__pycache__` 等 25 类构建/缓存目录；
   - 自动拦截 `.env`、`*.env.*`、`*.pem`、`*.key`、`*.p12`、`*.pfx`、`id_rsa`、`credentials.json` 等 29 类高危凭据文件。
2. **文件内容级正则扫描（`SensitiveContentScreener`）**：
   - 在资产准入、MCP 提交、AI 网关外发与 Notion 云端同步前，逐一检测 PEM 私钥块、OpenAI (`sk-`)、Google (`AIza`)、GitHub (`ghp_`/`github_pat_`)、Notion (`ntn_`/`secret_`)、本地 Token (`pmos_`)、Bearer 凭据及显式密码赋值模式；
   - 一旦命中即标记为 `sensitive_excluded`，**强制拦截**资产自动归档、禁止发往任何外部 AI Provider、禁止同步至 Notion，并写入 `audit_logs`（`admission.blocked_sensitive` / `notion.blocked_sensitive`）。

---

## 4. 日志、审计与诊断包自动脱敏

`app/core/logging_config.py` 对所有结构化 JSONL 日志与 `app/core/diagnostics.py` 导出的诊断包实施双层强制脱敏：

- **正则内容脱敏（`redact_text`）**：自动擦除 `sk-...`、`AIza...`、`gh[pousr]_...`、`github_pat_...`、`ntn_...`、`secret_...`、`pmos_...`、`Bearer ...`、PEM 私钥头以及 `api_key=/token=/password=/authorization:` 等键值对。
- **结构化键名递归脱敏（`redact_value`）**：自动将 `api_key`、`secret`、`password`、`token`、`credential`、`authorization`、`private_key` 等敏感键的值替换为 `[REDACTED]`，同时精准保留非敏感元数据（如 `credentials_status`、`per_task_max_tokens`）。

---

## 5. 本地服务网络与 MCP 权限边界

### 5.1 本地 REST API（`app/api/auth.py`）
- 启动时调用 `validate_bind_host()` 强制限制仅绑定 `127.0.0.1` / `localhost` / `::1`（除非显式修改 `settings.yaml` 中 `allow_non_loopback: true`，不推荐）。
- 除 `GET /api/v1/health` 仅返回最小存活状态外，全部 `/api/v1/*` 接口必须携带 `Authorization: Bearer <token>` 或 `X-API-Key: <token>`，并使用 `hmac.compare_digest` 恒定时间比对防时序攻击。

### 5.2 MCP Server 四级权限矩阵（`app/mcp/permissions.py`）
| 权限等级 | 允许能力 | 典型客户端场景 |
| :--- | :--- | :--- |
| `read` | 仅检索项目、资产、知识、关联图谱与使用说明 | 只读审阅 Agent |
| `candidate_submission` | 在 `read` 基础上允许提交候选资产（强制 `candidate`）、验证证据与未验证知识 | Codex / Antigravity 协作代理 |
| `metadata_update` | 在 `candidate_submission` 基础上允许补充标签与使用说明 | 信任主力开发客户端（默认） |
| `admin` | 允许触发受控只读扫描与 Notion 同步后台任务（仍无删除权限） | 本地显式授权运维会话 |

---

## 6. 备份加密与密钥分离（3-2-1 策略）

- 备份归档默认采用 **AES-256-GCM 认证加密**（`app/backup/crypto.py`），密文内嵌认证标签，任何单字节篡改都会在校验或恢复阶段立即报错拒绝。
- **强制异地加密**：将副本写入 `--offsite-dir`（如网盘/异地存储）时，底层代码强制禁止关闭加密。
- **密钥物理分离**：通过 `scripts/backup_tool.py export-key --output <离线路径>` 导出恢复主密钥时，系统会校验并**拒绝**将密钥写入主/次/异地任何备份目录中，避免密文与密钥同处一地。
- **解压路径穿越防护**：`_safe_extract_tar()` 拒绝符号链接、硬链接、设备节点与任何 `../` 越界路径，并启用 Python `tarfile.extractall(..., filter="data")`。

---

## 7. 安全验证与自检命令

```powershell
# 运行全链路安全攻防测试（凭据零泄露扫描、路径穿越拒绝、回环/鉴权/MCP/预算边界）
.\.venv\Scripts\python.exe -m pytest tests/test_integration_security_perf_m8.py -k security -v

# 执行系统安全态势与 12 步就绪自检
.\scripts\start.ps1 -Mode doctor
```
