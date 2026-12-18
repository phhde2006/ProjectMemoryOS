# Project Memory OS 数据库与接口设计文档（DATABASE_AND_API.md）

## 1. 数据库架构与运行策略

- **引擎**：SQLite 3（通过 Python 标准库 `sqlite3` 驱动，需支持 FTS5 扩展）。
- **连接配置**：
  - `PRAGMA foreign_keys = ON;`（强制外键完整性）
  - `PRAGMA journal_mode = WAL;`（支持读写并发）
  - `PRAGMA synchronous = NORMAL;`（兼顾性能与崩溃一致性）
  - `PRAGMA busy_timeout = 5000;`
- **并发写控制**：
  - 写操作全部通过 `DatabaseManager` 内置的**串行写队列**（专用单写工作线程 + `queue.Queue` + `BEGIN IMMEDIATE` 事务）顺序提交。
  - 读操作在 WAL 模式下通过只读连接池/按需只读连接并发执行。
- **备份安全**：
  - 提供基于 `sqlite3.Connection.backup()` 的一致性在线热备份方法（通过写队列调度，避免直接拷贝活跃数据库文件导致页不一致）。
- **非破坏性迁移机制**：
  - 所有 Schema 变更必须以编号 SQL 文件存入 `migrations/`（如 `001_initial_schema.sql`）。
  - 系统在 `schema_migrations` 表记录 `version`、`name`、`checksum`、`applied_at`，启动时按版本升序增量执行并校验已执行脚本的 SHA-256 摘要，绝不依赖删库重建。
- **实体主键规范**：所有业务核心表均使用 UUID v4 字符串作为稳定主键。

## 2. 核心数据表结构（Migration 001）

### 2.1 `projects`（项目表）

| 字段 | 类型 | 约束/说明 |
| --- | --- | --- |
| `id` | `TEXT` | PRIMARY KEY（UUID） |
| `name` | `TEXT` | NOT NULL |
| `description` | `TEXT` | NOT NULL DEFAULT `''` |
| `project_type` | `TEXT` | NOT NULL DEFAULT `'general'` |
| `tech_stack` | `TEXT` | NOT NULL DEFAULT `'[]'`（JSON 数组） |
| `status` | `TEXT` | NOT NULL DEFAULT `'active'` |
| `origin` | `TEXT` | NOT NULL DEFAULT `'local'` |
| `created_at` | `TEXT` | NOT NULL（ISO-8601 UTC） |
| `updated_at` | `TEXT` | NOT NULL（ISO-8601 UTC） |

### 2.2 `source_registry`（数据源注册表）

| 字段 | 类型 | 约束/说明 |
| --- | --- | --- |
| `id` | `TEXT` | PRIMARY KEY（UUID） |
| `source_type` | `TEXT` | NOT NULL（`local_directory` / `github_repo` 等） |
| `source_location` | `TEXT` | NOT NULL |
| `enabled` | `INTEGER` | NOT NULL DEFAULT `1` |
| `configuration` | `TEXT` | NOT NULL DEFAULT `'{}'`（JSON） |
| `sync_cursor` | `TEXT` | NULL |
| `last_scanned_at` | `TEXT` | NULL |

### 2.3 `assets`（资产主表）

| 字段 | 类型 | 约束/说明 |
| --- | --- | --- |
| `id` | `TEXT` | PRIMARY KEY（UUID） |
| `project_id` | `TEXT` | REFERENCES `projects(id)` ON DELETE SET NULL |
| `name` | `TEXT` | NOT NULL |
| `description` | `TEXT` | NOT NULL DEFAULT `''` |
| `asset_type` | `TEXT` | NOT NULL |
| `source_id` | `TEXT` | REFERENCES `source_registry(id)` ON DELETE SET NULL |
| `source_type` | `TEXT` | NOT NULL |
| `source_location` | `TEXT` | NOT NULL DEFAULT `''` |
| `storage_location` | `TEXT` | NOT NULL DEFAULT `''`（CAS URI，如 `cas://sha256/<hash>`） |
| `content_hash` | `TEXT` | NOT NULL（SHA-256 十六进制） |
| `validation_status` | `TEXT` | NOT NULL DEFAULT `'unverified'` |
| `reusability_score` | `REAL` | NOT NULL DEFAULT `0.0`（0.0–100.0） |
| `security_classification` | `TEXT` | NOT NULL DEFAULT `'internal'` |
| `usage_instructions` | `TEXT` | NOT NULL DEFAULT `''`（检索返回的使用说明） |
| `current_version` | `INTEGER` | NOT NULL DEFAULT `1` |
| `created_at` | `TEXT` | NOT NULL |
| `updated_at` | `TEXT` | NOT NULL |

### 2.4 `asset_versions`（不可变资产版本表）

| 字段 | 类型 | 约束/说明 |
| --- | --- | --- |
| `id` | `TEXT` | PRIMARY KEY（UUID） |
| `asset_id` | `TEXT` | NOT NULL REFERENCES `assets(id)` ON DELETE CASCADE |
| `version_number` | `INTEGER` | NOT NULL（同一 `asset_id` 内唯一递增，>=1） |
| `content_hash` | `TEXT` | NOT NULL（SHA-256） |
| `storage_uri` | `TEXT` | NOT NULL（`cas://sha256/<hash>` 或 `file://...`） |
| `file_size` | `INTEGER` | NOT NULL DEFAULT `0` |
| `created_at` | `TEXT` | NOT NULL |
| `change_description` | `TEXT` | NOT NULL DEFAULT `''` |

> **不可变性约束**：数据库触发器 + `VersionManager` 共同禁止对已有版本记录执行 `UPDATE` 修改核心内容字段；新变更一律创建 `version_number + 1`。

### 2.5 `asset_tags`（资产标签表）

- 字段：`id` (PK), `asset_id` (FK -> `assets.id`), `tag`, `category`（同一 `asset_id + tag + category` 唯一）。

### 2.6 `asset_relations`（资产关联关系表）

- 字段：`id` (PK), `source_asset_id` (FK -> `assets.id`), `target_asset_id` (FK -> `assets.id`), `relation_type`（同一三元组唯一，且禁止自引用）。

### 2.7 `validation_records`（版本级验证记录表）

- 字段：`id` (PK), `asset_version_id` (FK -> `asset_versions.id`), `validation_type`, `result`, `evidence_uri`, `environment`, `details`, `created_at`。
- 每条验证记录严格绑定精确的 `asset_version_id`，V1 验证不会自动传递到 V2。

### 2.8 `knowledge`（可复用知识表）

- 字段：`id` (PK), `title`, `content`, `source_project_id` (FK -> `projects.id`), `confidence`, `validation_status`, `applicable_conditions`, `limitations`, `created_at`, `updated_at`。

### 2.9 `agent_sessions`、`jobs`、`sync_records`、`audit_logs`

- `agent_sessions`：`id`, `agent_name`, `project_id`, `session_metadata`, `started_at`, `ended_at`。
- `jobs`：`id`, `job_type`, `status`, `payload`, `retry_count`, `created_at`, `updated_at`, `error_message`。
- `sync_records`：`id`, `asset_id`, `provider`, `remote_id`, `local_version`, `remote_version`, `sync_status`, `last_synced_at`。
- `audit_logs`：`id`, `actor`, `action`, `target_type`, `target_id`, `details`, `timestamp`。

### 2.10 全文索引表（SQLite FTS5）

- `assets_fts(asset_id UNINDEXED, name, description, asset_type, source_location, usage_instructions, tags, project_name)`
- `projects_fts(project_id UNINDEXED, name, description, project_type, tech_stack)`

## 3. 核心应用服务接口（M1 已实现）

- `ProjectManager`：`create_project`, `get_project`, `get_project_by_name`, `list_projects`, `update_project`, `search_projects`
- `AssetManager`：`import_file`, `import_bytes`, `add_version_from_file`, `add_version_from_bytes`, `get_asset`, `list_assets`, `find_duplicates_by_hash`, `find_all_duplicate_groups`, `add_tags`, `get_tags`, `add_relation`, `get_related_assets`, `check_source_paths`
- `VersionManager`：`list_versions`, `get_version`, `get_version_by_id`, `get_latest_version`, `recover_version_content`, `restore_version_to_file`
- `SearchEngine`：`search(SearchQuery) -> SearchResponse`（覆盖精确匹配、文件名、项目、标签、FTS5 全文检索、关联资产检索，返回完整 10 项规范字段）
- `AuditManager`：`record(...)`, `list_logs(...)`

## 4. 已实现的外部接口与后台任务系统（M5 已验证）

### 4.1 数据库迁移 004（`jobs` 表非破坏性扩展）

- 新增字段：`idempotency_key`（局部唯一索引）、`max_retries`、`progress`、`progress_message`、`result`、`actor`、`cancel_requested`、`next_retry_at`、`started_at`、`completed_at`。
- 由 `BackgroundJobManager`（`app/core/job_manager.py`）统一调度 10 类任务与 6 种状态，独立限制 AI 昂贵任务并发为 `1`，并支持应用重启后自动恢复中断的 `running` 任务。

### 4.2 本地 REST API（FastAPI `/api/v1`，默认只绑定 `127.0.0.1:8765` 并强制 DPAPI Bearer/X-API-Key 鉴权）

- `GET /api/v1/health`（最小健康探活，不暴露凭据与内部路径）
- `GET / POST /api/v1/projects`，`GET /api/v1/projects/{id}`
- `GET / POST /api/v1/assets`，`GET / PATCH /api/v1/assets/{id}`
- `POST /api/v1/assets/{id}/validate`，`GET /api/v1/assets/{id}/versions`
- `POST /api/v1/search`
- `POST /api/v1/sources/scan`（HTTP 202，立即返回 `job_id`）
- `GET /api/v1/jobs`，`GET /api/v1/jobs/{id}`，`POST /api/v1/jobs/{id}/cancel`
- `POST /api/v1/sync/notion`（HTTP 202，立即返回 `job_id`），`GET /api/v1/sync/status`
- `GET /api/v1/system/status`（凭据仅返回脱敏状态），`GET /api/v1/system/usage`
- `GET /api/v1/system/diagnostics`（系统健康报告、SQLite 完整性与 12 步首次运行就绪清单，需鉴权）
- `POST /api/v1/system/diagnostics/export`（生成并导出全脱敏 JSON 诊断包至 `logs/diagnostics/`，需鉴权）

### 4.3 MCP Server 工具集（`app/mcp/`，显式 4 级权限，零破坏性删除工具）

- **Search and Read（`read`）**：`search_assets`, `get_asset`, `search_projects`, `get_project_context`, `get_related_assets`, `search_knowledge`, `list_recent_assets`
- **Submission（`candidate_submission` / `metadata_update`）**：`register_asset`, `record_validation`, `register_knowledge`, `update_asset_metadata`
- **Automation（`read` / `admin`）**：`scan_source`, `get_job_status`, `sync_notion`, `list_registered_sources`
- **Reuse（`read` / `candidate_submission`）**：`find_reusable_components`, `get_asset_usage_guide`, `get_knowledge_context`, `create_project_context`

## 5. 数据库迁移 005 与打包 CLI 入口（M7–M8）

### 5.1 数据库迁移 005（`migrations/005_notion_and_backup.sql`）
- `notion_databases`：记录 6 类实体的 Notion Database ID 与父页面映射。
- `notion_sync_mappings`：持久化每条本地记录与远端 Notion Page ID、内容指纹哈希、远端 `last_edited_time` 及同步/冲突/重试状态。
- `backup_records`：持久化每次 3-2-1 备份归档的主/次/异地路径、加密状态、主密钥指纹、归档及 DB SHA-256、深度核验状态与错误信息。

### 5.2 标准命令行入口（`app/cli.py` & `pyproject.toml [project.scripts]`）
- `pmos-init`：初始化运行时目录、SQLite 数据库与版本迁移。
- `pmos-doctor`：执行 SQLite 完整性校验、凭据脱敏状态汇总、12 步首次运行检查与脱敏诊断包导出。
- `pmos-api`：启动仅限本机回环的受控 FastAPI REST API 服务。
- `pmos-mcp`：启动受控 MCP Server（支持 `stdio` / `streamable-http` / `sse`）。
- `pmos-desktop`：启动 PySide6 原生 Windows 桌面客户端。
- `pmos-search`：命令行中英文资产快速检索。
- `pmos-backup`：3-2-1 加密备份创建、深度校验、离线密钥导出与灾难恢复。
