# Project Memory OS — Notion 云端镜像同步配置指南（NOTION_SETUP.md）

> **重要架构定位与状态声明**  
> - **Implemented & Tested（Mock 离线验证）**：Notion 6 大数据库自动建表、全量/增量幂等 Upsert、敏感内容强拦截、大二进制元数据策略、远端独立编辑冲突检测与断网重试恢复均已在隔离测试环境通过全流程验证。  
> - **Blocked by external authorization（线上实连）**：在您创建个人 Notion Internal Integration 并将 Token 写入 Windows DPAPI 凭据库之前，系统不会也无法连接到线上 Notion 工作区；绝不会在未授权时宣称已连通。  
> - **安全底线**：**SQLite + 本地 CAS 是唯一权威记录系统**；Notion 仅用于多端浏览与云端镜像，**绝不可替代「备份中心」的 3-2-1 加密备份**。

---

## 1. 六大云端镜像数据库结构

同步引擎（`app/notion/sync_engine.py`）会自动在您授权的父页面下创建并维护以下 6 个数据库，并将其 `database_id` 持久化记录于本地 `notion_databases` 表：

1. **Projects**：项目名称、内部 UUID、类型、状态、来源、技术栈标签、描述。
2. **Assets**：资产名称、内部 UUID、归属项目 UUID、资产类型、验证状态、复用评分、安全分级、当前版本号、SHA-256 摘要、原路径、CAS 存储 URI、**最新备份引用（BackupReference）**、附件策略（`metadata_and_backup_ref_only` / `preview_eligible` / `metadata_only`）、标签、关联资产、摘要与使用说明。
3. **Versions**：不可变历史版本记录（版本号、SHA-256、体积、变更说明）。
4. **Knowledge**：可复用技术知识（标题、验证状态、可信度、适用前置条件、局限性、关联资产与正文）。
5. **Validation Records**：精确绑定 `asset_version_id` 的 9 类验证证据。
6. **Sources**：已显式注册的本地目录与 GitHub 仓库数据源。

---

## 2. 接入步骤（个人使用）

### 第一步：在 Notion 创建 Internal Integration
1. 访问 `https://www.notion.so/my-integrations`，点击 **New integration**（命名如 `Project Memory OS Mirror`）。
2. 权限按最小够用勾选：`Read content`、`Update content`、`Insert content`（无需勾选用户隐私读取权限）。
3. 复制生成的 `ntn_...` / `secret_...` Integration Secret。

### 第二步：准备一个父页面并授权该 Integration
1. 在 Notion 新建一个空白根页面（例如 `Project Memory OS 云端镜像`）。
2. 点击页面右上角 `...` -> **Connections** -> 勾选刚创建的 Integration。
3. 复制页面 URL 末尾的 32 位页面 ID，写入 `config/settings.yaml` 的 `notion.parent_page_id`（页面 ID 不是密钥，可写入配置；但 **Token 严禁写入任何 YAML、代码或 Git**）。

### 第三步：通过 Windows DPAPI 安全保存 Notion Token
推荐使用桌面端界面配置（密码框输入、永不回显明文）：
1. 启动桌面端 `scripts/run_desktop.py`。
2. 进入左侧 **Notion 同步** 页面 -> 点击 **配置 Notion Token (DPAPI)**。
3. 粘贴 Integration Secret 保存（界面仅展示如 `ntn***xxxx` 的脱敏掩码）。

### 第四步：首次建库与同步
在桌面端 **Notion 同步** 页面点击 **提交增量同步任务**（或通过 MCP 工具 `sync_notion` / 本地 REST API `POST /api/v1/sync/notion` 提交）：
- 系统自动检测 6 库是否齐全，首次同步时自动创建 6 个数据库并写入全部符合安全条件的本地记录。
- 后续同步仅对指纹发生变更的记录发起更新（增量跳过未变更项）。

---

## 3. 安全过滤、冲突保护与断网恢复机制

- **敏感内容永不上传**：任何标记为 `sensitive_excluded` / `restricted` 或经 `SensitiveContentScreener` 检出私钥/API Key 模式的资产、版本与知识，均被本地拦截并标记为 `blocked_sensitive`，同时写入 `audit_logs`。
- **大二进制策略**：大于 `notion.max_attachment_size_mb`（默认 5 MB）的资产绝不尝试上传大体积文件，仅同步元数据、SHA-256、本地路径与最新加密备份引用。
- **远端冲突检测（本地权威保护）**：更新已有远端页前先比对 `last_edited_time`。若您在 Notion 网页端手动修改了某页导致远端时间变化，系统默认标记为 `conflict` 并停止静默覆盖，既保护本地 SQLite 权威字段不被污染，也不意外抹除您的远端批注；确认后可显式触发以本地权威为准覆盖（`force_local_authoritative=True`）。
- **断网/限流重试队列**：Notion 出现网络不可达、429 限流或 5xx 故障时，失败条目进入 `pending_retry` 状态，本地数据毫发无损；网络恢复后点击桌面端 **重试失败队列** 即可自动补同步。
