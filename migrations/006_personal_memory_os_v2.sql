-- Project Memory OS 2.0 Migration (006): Personal Memory OS & LLM Wiki 知识网络升级
-- 非破坏性增量迁移：完全保留 001-005 既有全部表、触发器、索引与生产数据，
-- 新增原始材料索引、Personal Knowledge Model 长期记忆、版本回滚快照、
-- 7 类有依据知识图谱关系、冲突检测、Obsidian Vault 双向同步、复盘报告与高风险审批门禁。

-- =============================================================================
-- 1. L1/L4 原始输入材料索引表（所有知识与记忆的原始证据来源）
-- =============================================================================
CREATE TABLE IF NOT EXISTS source_materials (
    id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL,                 -- file | web | chat | inbox | project | manual | github
    title TEXT NOT NULL,
    origin_uri TEXT NOT NULL DEFAULT '',       -- 原始文件路径 / URL / 会话标识
    content_hash TEXT NOT NULL DEFAULT '',     -- SHA-256 去重与完整性校验
    mime_type TEXT NOT NULL DEFAULT 'text/plain',
    raw_excerpt TEXT NOT NULL DEFAULT '',      -- 脱敏后的纯文本摘录/解析正文
    metadata_json TEXT NOT NULL DEFAULT '{}',  -- 附加元信息（页数、作者、对话轮数等）
    vault_source_path TEXT NOT NULL DEFAULT '',-- 01-Sources/<slug>.md 相对路径
    linked_asset_id TEXT REFERENCES assets(id) ON DELETE SET NULL,
    linked_project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'inbox',      -- inbox | processed | failed | archived
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_source_materials_hash ON source_materials(content_hash);
CREATE INDEX IF NOT EXISTS idx_source_materials_status ON source_materials(status);
CREATE INDEX IF NOT EXISTS idx_source_materials_type ON source_materials(source_type);

-- =============================================================================
-- 2. 兼容扩展既有 projects / knowledge / knowledge_relations 表
-- =============================================================================
ALTER TABLE projects ADD COLUMN goals TEXT NOT NULL DEFAULT '';
ALTER TABLE projects ADD COLUMN plan_summary TEXT NOT NULL DEFAULT '';
ALTER TABLE projects ADD COLUMN progress_summary TEXT NOT NULL DEFAULT '';
ALTER TABLE projects ADD COLUMN technical_notes TEXT NOT NULL DEFAULT '';
ALTER TABLE projects ADD COLUMN retrospective TEXT NOT NULL DEFAULT '';
ALTER TABLE projects ADD COLUMN vault_note_path TEXT NOT NULL DEFAULT '';

ALTER TABLE knowledge ADD COLUMN knowledge_type TEXT NOT NULL DEFAULT 'concept';
ALTER TABLE knowledge ADD COLUMN source_material_id TEXT REFERENCES source_materials(id) ON DELETE SET NULL;
ALTER TABLE knowledge ADD COLUMN source_citations TEXT NOT NULL DEFAULT '[]';
ALTER TABLE knowledge ADD COLUMN core_concepts TEXT NOT NULL DEFAULT '[]';
ALTER TABLE knowledge ADD COLUMN key_facts TEXT NOT NULL DEFAULT '[]';
ALTER TABLE knowledge ADD COLUMN key_methods TEXT NOT NULL DEFAULT '[]';
ALTER TABLE knowledge ADD COLUMN prerequisites TEXT NOT NULL DEFAULT '[]';
ALTER TABLE knowledge ADD COLUMN open_questions TEXT NOT NULL DEFAULT '[]';
ALTER TABLE knowledge ADD COLUMN potential_contradictions TEXT NOT NULL DEFAULT '[]';
ALTER TABLE knowledge ADD COLUMN extraction_mode TEXT NOT NULL DEFAULT 'manual';
ALTER TABLE knowledge ADD COLUMN is_ai_inferred INTEGER NOT NULL DEFAULT 0;
ALTER TABLE knowledge ADD COLUMN vault_note_path TEXT NOT NULL DEFAULT '';
ALTER TABLE knowledge ADD COLUMN vault_checksum TEXT NOT NULL DEFAULT '';
ALTER TABLE knowledge ADD COLUMN current_revision INTEGER NOT NULL DEFAULT 1;

CREATE INDEX IF NOT EXISTS idx_knowledge_type ON knowledge(knowledge_type);
CREATE INDEX IF NOT EXISTS idx_knowledge_source_material ON knowledge(source_material_id);

ALTER TABLE knowledge_relations ADD COLUMN evidence TEXT NOT NULL DEFAULT '';
ALTER TABLE knowledge_relations ADD COLUMN confidence REAL NOT NULL DEFAULT 0.7;
ALTER TABLE knowledge_relations ADD COLUMN source_material_id TEXT REFERENCES source_materials(id) ON DELETE SET NULL;
ALTER TABLE knowledge_relations ADD COLUMN created_by TEXT NOT NULL DEFAULT 'system';
ALTER TABLE knowledge_relations ADD COLUMN created_at TEXT NOT NULL DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_knowledge_relations_source ON knowledge_relations(source_knowledge_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_relations_target ON knowledge_relations(target_knowledge_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_relations_type ON knowledge_relations(relation_type);

-- =============================================================================
-- 3. Personal Knowledge Model（个人长期记忆与认知模型）
-- =============================================================================
CREATE TABLE IF NOT EXISTS personal_memories (
    memory_id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('identity', 'goals', 'preferences', 'experiences', 'decisions')),
    source_id TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL DEFAULT 0.6 CHECK (confidence >= 0.0 AND confidence <= 1.0),
    verification_status TEXT NOT NULL DEFAULT 'unconfirmed'
        CHECK (verification_status IN ('user_stated', 'source_backed', 'ai_inferred', 'unconfirmed')),
    expiration_status TEXT NOT NULL DEFAULT 'active'
        CHECK (expiration_status IN ('active', 'expiring_soon', 'expired', 'archived', 'merged', 'revoked')),
    related_memory_ids TEXT NOT NULL DEFAULT '[]',
    tags TEXT NOT NULL DEFAULT '[]',
    merged_into_id TEXT REFERENCES personal_memories(memory_id) ON DELETE SET NULL,
    expires_at TEXT,
    vault_note_path TEXT NOT NULL DEFAULT '',
    vault_checksum TEXT NOT NULL DEFAULT '',
    current_revision INTEGER NOT NULL DEFAULT 1,
    actor TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pm_category ON personal_memories(category);
CREATE INDEX IF NOT EXISTS idx_pm_verification ON personal_memories(verification_status);
CREATE INDEX IF NOT EXISTS idx_pm_expiration ON personal_memories(expiration_status);
CREATE INDEX IF NOT EXISTS idx_pm_source_id ON personal_memories(source_id);
CREATE INDEX IF NOT EXISTS idx_pm_updated_at ON personal_memories(updated_at DESC);

CREATE VIRTUAL TABLE IF NOT EXISTS personal_memories_fts USING fts5(
    memory_id UNINDEXED,
    title,
    content,
    category,
    tags,
    tokenize = 'unicode61'
);

-- =============================================================================
-- 4. 不可变修改历史与撤销/回滚快照表（Memory & Knowledge）
-- =============================================================================
CREATE TABLE IF NOT EXISTS memory_revisions (
    id TEXT PRIMARY KEY,
    memory_id TEXT NOT NULL REFERENCES personal_memories(memory_id) ON DELETE CASCADE,
    revision_number INTEGER NOT NULL CHECK (revision_number >= 1),
    operation TEXT NOT NULL,                   -- create | update | merge | archive | expire | revoke | rollback | confirm
    snapshot_json TEXT NOT NULL,               -- 修订时刻完整状态快照
    change_reason TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    UNIQUE(memory_id, revision_number)
);

CREATE INDEX IF NOT EXISTS idx_memory_revisions_mid ON memory_revisions(memory_id, revision_number DESC);

CREATE TABLE IF NOT EXISTS knowledge_revisions (
    id TEXT PRIMARY KEY,
    knowledge_id TEXT NOT NULL REFERENCES knowledge(id) ON DELETE CASCADE,
    revision_number INTEGER NOT NULL CHECK (revision_number >= 1),
    operation TEXT NOT NULL,                   -- create | update | rollback | vault_sync
    snapshot_json TEXT NOT NULL,
    change_reason TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    UNIQUE(knowledge_id, revision_number)
);

CREATE INDEX IF NOT EXISTS idx_knowledge_revisions_kid ON knowledge_revisions(knowledge_id, revision_number DESC);

-- =============================================================================
-- 5. 知识与记忆矛盾检测表
-- =============================================================================
CREATE TABLE IF NOT EXISTS knowledge_conflicts (
    id TEXT PRIMARY KEY,
    entity_a_type TEXT NOT NULL,               -- knowledge | memory
    entity_a_id TEXT NOT NULL,
    entity_b_type TEXT NOT NULL,               -- knowledge | memory
    entity_b_id TEXT NOT NULL,
    conflict_summary TEXT NOT NULL,
    evidence TEXT NOT NULL DEFAULT '',
    severity TEXT NOT NULL DEFAULT 'medium' CHECK (severity IN ('low', 'medium', 'high')),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved', 'dismissed')),
    resolution_note TEXT NOT NULL DEFAULT '',
    detected_by TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_conflicts_status ON knowledge_conflicts(status);
CREATE INDEX IF NOT EXISTS idx_conflicts_a ON knowledge_conflicts(entity_a_type, entity_a_id);
CREATE INDEX IF NOT EXISTS idx_conflicts_b ON knowledge_conflicts(entity_b_type, entity_b_id);

-- =============================================================================
-- 6. 人物/组织、每日总结/每周复盘、Obsidian 同步状态、高风险审批与自动化规则
-- =============================================================================
CREATE TABLE IF NOT EXISTS people_entities (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    organization TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT '',
    relationship TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    related_project_ids TEXT NOT NULL DEFAULT '[]',
    vault_note_path TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_people_name ON people_entities(name);

CREATE TABLE IF NOT EXISTS review_reports (
    id TEXT PRIMARY KEY,
    review_type TEXT NOT NULL CHECK (review_type IN ('daily', 'weekly')),
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    title TEXT NOT NULL,
    summary_markdown TEXT NOT NULL,
    metrics_json TEXT NOT NULL DEFAULT '{}',
    vault_note_path TEXT NOT NULL DEFAULT '',
    generated_by TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_reviews_type_period ON review_reports(review_type, period_end DESC);

CREATE TABLE IF NOT EXISTS vault_sync_state (
    id TEXT PRIMARY KEY,
    relative_path TEXT NOT NULL UNIQUE,
    entity_type TEXT NOT NULL,                 -- knowledge | memory | project | source | person | review | system
    entity_id TEXT NOT NULL,
    file_checksum TEXT NOT NULL DEFAULT '',
    db_checksum TEXT NOT NULL DEFAULT '',
    last_synced_at TEXT NOT NULL,
    sync_status TEXT NOT NULL DEFAULT 'synced',-- synced | conflict | pending
    conflict_note TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_vault_sync_entity ON vault_sync_state(entity_type, entity_id);

CREATE TABLE IF NOT EXISTS pending_approvals (
    id TEXT PRIMARY KEY,
    action_type TEXT NOT NULL,                 -- memory_update_user_stated | memory_archive_core | bulk_operation | overwrite_source
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    summary TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    requested_by TEXT NOT NULL DEFAULT 'agent',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    decision_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_pending_approvals_status ON pending_approvals(status, created_at DESC);

CREATE TABLE IF NOT EXISTS automation_rules (
    rule_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    rule_type TEXT NOT NULL,                   -- inbox_auto_ingest | periodic_vault_sync | periodic_notion_sync | periodic_backup | periodic_review
    enabled INTEGER NOT NULL DEFAULT 1,
    interval_minutes INTEGER NOT NULL DEFAULT 60 CHECK (interval_minutes >= 1),
    risk_level TEXT NOT NULL DEFAULT 'low' CHECK (risk_level IN ('low', 'high')),
    config_json TEXT NOT NULL DEFAULT '{}',
    last_run_at TEXT,
    last_status TEXT NOT NULL DEFAULT 'never_run',
    last_error TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
