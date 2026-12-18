# Project Memory OS 2.0 数据库迁移设计（DATABASE_MIGRATION.md）

> 迁移目标：通过单个非破坏性增量脚本 `migrations/006_personal_memory_os_v2.sql`，在**完全保留 `001`–`005` 既有全部表结构、触发器、索引及生产数据（39 项目、368 资产、71 Notion 映射）**的前提下，升级支持个人认知模型、LLM Wiki 原始材料、知识图谱强类型关系、冲突检测、版本回滚、复盘报告与高风险审批门禁。

---

## 1. 迁移安全铁律

1. **严禁修改 `001`–`005` 历史 SQL 文件**：`MigrationRunner` 会校验已应用脚本的 SHA-256 摘要，任何历史脚本修改均会触发 `MigrationError`。
2. **执行迁移前强制备份**：通过 `BackupManager.create_backup()` 创建 AES-256-GCM 加密备份并校验 `PRAGMA integrity_check = ok`。
3. **仅增量建表与安全扩展**：
   - 新增独立核心表使用 `CREATE TABLE IF NOT EXISTS`。
   - 对既有 `knowledge`、`knowledge_relations`、`projects` 表仅通过 `ALTER TABLE ... ADD COLUMN ... DEFAULT ...` 追加可向后兼容的列，绝不 `DROP` 或重建既有数据表。
4. **完全幂等可重复验证**：迁移由 `MigrationRunner` 在单事务内原子执行并在 `schema_migrations` 登记 `version='006'`。

---

## 2. `006_personal_memory_os_v2.sql` 变更明细

### 2.1 既有表兼容扩展（ALTER TABLE）

1. **`projects` 表扩展**（支持项目目标、计划、进展、技术方案与复盘，`03-Projects/` 同步）：
   - `goals TEXT NOT NULL DEFAULT ''`
   - `plan_summary TEXT NOT NULL DEFAULT ''`
   - `progress_summary TEXT NOT NULL DEFAULT ''`
   - `technical_notes TEXT NOT NULL DEFAULT ''`
   - `retrospective TEXT NOT NULL DEFAULT ''`
   - `vault_note_path TEXT NOT NULL DEFAULT ''`

2. **`knowledge` 表扩展**（支持 LLM Wiki 深度提取与 Vault 同步）：
   - `knowledge_type TEXT NOT NULL DEFAULT 'concept'`（`concept` / `fact` / `method` / `experience` / `architecture` / `troubleshooting` / `summary`）
   - `source_material_id TEXT REFERENCES source_materials(id) ON DELETE SET NULL`
   - `source_citations TEXT NOT NULL DEFAULT '[]'`（JSON 数组：来源引用与定位摘录）
   - `core_concepts TEXT NOT NULL DEFAULT '[]'`
   - `key_facts TEXT NOT NULL DEFAULT '[]'`
   - `key_methods TEXT NOT NULL DEFAULT '[]'`
   - `prerequisites TEXT NOT NULL DEFAULT '[]'`
   - `open_questions TEXT NOT NULL DEFAULT '[]'`
   - `potential_contradictions TEXT NOT NULL DEFAULT '[]'`
   - `extraction_mode TEXT NOT NULL DEFAULT 'manual'`（`manual` / `ai_openai` / `ai_gemini` / `deterministic_offline` / `mcp_agent`）
   - `is_ai_inferred INTEGER NOT NULL DEFAULT 0`
   - `vault_note_path TEXT NOT NULL DEFAULT ''`
   - `vault_checksum TEXT NOT NULL DEFAULT ''`
   - `current_revision INTEGER NOT NULL DEFAULT 1`

3. **`knowledge_relations` 表扩展**（支持 7 类有依据的图谱边）：
   - `evidence TEXT NOT NULL DEFAULT ''`（必填关系依据说明，禁止无依据连边）
   - `confidence REAL NOT NULL DEFAULT 0.7`
   - `source_material_id TEXT`
   - `created_by TEXT NOT NULL DEFAULT 'system'`
   - `created_at TEXT NOT NULL DEFAULT ''`

### 2.2 新增核心表

| 表名 | 核心用途 | 关键索引与约束 |
| :--- | :--- | :--- |
| `source_materials` | L1/L4 原始输入材料索引（文件/网页/聊天/历史项目/Inbox），保存来源类型、URI、SHA-256、提取纯文本摘要、`01-Sources/` 路径与处理状态 | `idx_source_materials_hash`, `idx_source_materials_status`, `idx_source_materials_type` |
| `personal_memories` | Personal Knowledge Model 核心表：5 子模块（`identity`/`goals`/`preferences`/`experiences`/`decisions`）、四级可信度（`user_stated`/`source_backed`/`ai_inferred`/`unconfirmed`）、过期状态（`active`/`expiring_soon`/`expired`/`archived`/`merged`/`revoked`）、关联记忆与 Vault 映射 | `idx_pm_category`, `idx_pm_verification`, `idx_pm_expiration`, `idx_pm_source_id` |
| `personal_memories_fts` | FTS5 虚拟表，支持个人长期记忆的中英文毫秒级全文检索 | `tokenize = 'unicode61'` |
| `memory_revisions` | 个人记忆不可变修改历史与回滚快照表（含操作类型、前后内容、原因、操作者、时间） | `idx_mem_rev_memory_id`, `UNIQUE(memory_id, revision_number)` |
| `knowledge_revisions` | 知识笔记修改历史与撤销快照表 | `idx_know_rev_kid`, `UNIQUE(knowledge_id, revision_number)` |
| `knowledge_conflicts` | 知识/记忆矛盾检测记录表（记录冲突双方、冲突描述、严重度、`open`/`resolved`/`dismissed` 及解决方案） | `idx_conflicts_status`, `idx_conflicts_entities` |
| `people_entities` | 人物与组织档案表（映射 `04-People/`，记录角色、组织、关联项目与互动备注） | `idx_people_name` |
| `review_reports` | 每日总结（`daily`）与每周复盘（`weekly`）持久化报告表（含时间窗口、汇总指标、Markdown 正文、Vault 路径） | `idx_reviews_type_period` |
| `vault_sync_state` | Obsidian Vault 文件路径 <-> SQLite 实体双向同步状态、校验和与冲突追踪 | `UNIQUE(relative_path)`, `idx_vault_entity` |
| `pending_approvals` | 高风险操作保护门禁队列（如修改 `user_stated` 核心记忆、批量归档等，待用户显式批准或拒绝） | `idx_approvals_status` |
| `automation_rules` | 低风险自动化策略配置与最近执行状态/异常记录表 | `idx_auto_rules_enabled` |

---

## 3. 数据兼容与回滚方案

1. **老数据兼容**：既有 1 条 `knowledge` 记录的扩展字段将自动获得安全默认值（`knowledge_type='concept'`、`extraction_mode='manual'`、`current_revision=1`）；既有 39 条 `projects`、368 条 `assets` 与 71 条 `notion_sync_mappings` 保持原值零改动。
2. **回滚步骤**：
   - 如升级迁移出现任何异常，立即停止服务；
   - 使用 `pmos-backup restore --archive <升级前备份.pmosbak.enc> --target-data-dir <目录> --overwrite` 一键还原至 v1.0.0 完整一致快照。
