-- Project Memory OS Initial Schema Migration (001)
-- 所有业务表均使用稳定 UUID 字符串作为主键，启用外键约束与不可变版本保护。

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    project_type TEXT NOT NULL DEFAULT 'general',
    tech_stack TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'active',
    origin TEXT NOT NULL DEFAULT 'local',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_projects_name ON projects(name);
CREATE INDEX IF NOT EXISTS idx_projects_status ON projects(status);

CREATE TABLE IF NOT EXISTS source_registry (
    id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL,
    source_location TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    configuration TEXT NOT NULL DEFAULT '{}',
    sync_cursor TEXT,
    last_scanned_at TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_source_registry_type_loc
    ON source_registry(source_type, source_location);

CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    asset_type TEXT NOT NULL,
    source_id TEXT REFERENCES source_registry(id) ON DELETE SET NULL,
    source_type TEXT NOT NULL,
    source_location TEXT NOT NULL DEFAULT '',
    storage_location TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL,
    validation_status TEXT NOT NULL DEFAULT 'unverified',
    reusability_score REAL NOT NULL DEFAULT 0.0,
    security_classification TEXT NOT NULL DEFAULT 'internal',
    usage_instructions TEXT NOT NULL DEFAULT '',
    current_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_assets_project_id ON assets(project_id);
CREATE INDEX IF NOT EXISTS idx_assets_content_hash ON assets(content_hash);
CREATE INDEX IF NOT EXISTS idx_assets_name ON assets(name);
CREATE INDEX IF NOT EXISTS idx_assets_asset_type ON assets(asset_type);
CREATE INDEX IF NOT EXISTS idx_assets_validation_status ON assets(validation_status);
CREATE INDEX IF NOT EXISTS idx_assets_source_location ON assets(source_location);

CREATE TABLE IF NOT EXISTS asset_versions (
    id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    content_hash TEXT NOT NULL,
    storage_uri TEXT NOT NULL,
    file_size INTEGER NOT NULL DEFAULT 0 CHECK (file_size >= 0),
    created_at TEXT NOT NULL,
    change_description TEXT NOT NULL DEFAULT '',
    UNIQUE(asset_id, version_number)
);

CREATE INDEX IF NOT EXISTS idx_asset_versions_asset_id ON asset_versions(asset_id);
CREATE INDEX IF NOT EXISTS idx_asset_versions_content_hash ON asset_versions(content_hash);

-- 数据库层强制保护历史版本不可篡改
CREATE TRIGGER IF NOT EXISTS trg_asset_versions_immutable_update
BEFORE UPDATE ON asset_versions
BEGIN
    SELECT RAISE(ABORT, 'asset_versions records are immutable and cannot be updated');
END;

CREATE TABLE IF NOT EXISTS asset_tags (
    id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general',
    UNIQUE(asset_id, tag, category)
);

CREATE INDEX IF NOT EXISTS idx_asset_tags_asset_id ON asset_tags(asset_id);
CREATE INDEX IF NOT EXISTS idx_asset_tags_tag ON asset_tags(tag);

CREATE TABLE IF NOT EXISTS asset_relations (
    id TEXT PRIMARY KEY,
    source_asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    target_asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL,
    CHECK (source_asset_id <> target_asset_id),
    UNIQUE(source_asset_id, target_asset_id, relation_type)
);

CREATE INDEX IF NOT EXISTS idx_asset_relations_source ON asset_relations(source_asset_id);
CREATE INDEX IF NOT EXISTS idx_asset_relations_target ON asset_relations(target_asset_id);

CREATE TABLE IF NOT EXISTS validation_records (
    id TEXT PRIMARY KEY,
    asset_version_id TEXT NOT NULL REFERENCES asset_versions(id) ON DELETE CASCADE,
    validation_type TEXT NOT NULL,
    result TEXT NOT NULL,
    evidence_uri TEXT NOT NULL DEFAULT '',
    environment TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_validation_records_version_id
    ON validation_records(asset_version_id);

CREATE TABLE IF NOT EXISTS knowledge (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    source_project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    confidence REAL NOT NULL DEFAULT 0.0,
    validation_status TEXT NOT NULL DEFAULT 'unverified',
    applicable_conditions TEXT NOT NULL DEFAULT '',
    limitations TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_knowledge_project_id ON knowledge(source_project_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_validation_status ON knowledge(validation_status);

CREATE TABLE IF NOT EXISTS agent_sessions (
    id TEXT PRIMARY KEY,
    agent_name TEXT NOT NULL,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    session_metadata TEXT NOT NULL DEFAULT '{}',
    started_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_agent_sessions_project_id ON agent_sessions(project_id);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    job_type TEXT NOT NULL,
    status TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    retry_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    error_message TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_job_type ON jobs(job_type);

CREATE TABLE IF NOT EXISTS sync_records (
    id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    remote_id TEXT NOT NULL DEFAULT '',
    local_version INTEGER NOT NULL DEFAULT 1,
    remote_version TEXT NOT NULL DEFAULT '',
    sync_status TEXT NOT NULL,
    last_synced_at TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_sync_records_asset_provider
    ON sync_records(asset_id, provider);

CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '{}',
    timestamp TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_target ON audit_logs(target_type, target_id);
CREATE INDEX IF NOT EXISTS idx_audit_logs_timestamp ON audit_logs(timestamp);

-- SQLite FTS5 全文检索虚拟表（Phase 1 检索引擎使用）
CREATE VIRTUAL TABLE IF NOT EXISTS assets_fts USING fts5(
    asset_id UNINDEXED,
    name,
    description,
    asset_type,
    source_location,
    usage_instructions,
    tags,
    project_name,
    tokenize = 'unicode61'
);

CREATE VIRTUAL TABLE IF NOT EXISTS projects_fts USING fts5(
    project_id UNINDEXED,
    name,
    description,
    project_type,
    tech_stack,
    tokenize = 'unicode61'
);
