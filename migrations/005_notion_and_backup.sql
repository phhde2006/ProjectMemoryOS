-- Project Memory OS Migration 005: Notion 六库云端镜像同步与 3-2-1 加密备份记录
-- 非破坏性增量迁移：保留既有全部表结构，新增跨实体 Notion 映射表、六库登记表与备份审计历史表。

CREATE TABLE IF NOT EXISTS notion_databases (
    entity_type TEXT PRIMARY KEY,
    database_id TEXT NOT NULL,
    title TEXT NOT NULL,
    parent_page_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notion_sync_mappings (
    id TEXT PRIMARY KEY,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    database_id TEXT NOT NULL DEFAULT '',
    remote_page_id TEXT NOT NULL DEFAULT '',
    local_fingerprint TEXT NOT NULL DEFAULT '',
    local_updated_at TEXT NOT NULL DEFAULT '',
    remote_last_edited_time TEXT NOT NULL DEFAULT '',
    sync_status TEXT NOT NULL DEFAULT 'pending',
    retry_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT '',
    last_synced_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(entity_type, entity_id)
);

CREATE INDEX IF NOT EXISTS idx_notion_sync_status
    ON notion_sync_mappings(sync_status);
CREATE INDEX IF NOT EXISTS idx_notion_sync_entity_type
    ON notion_sync_mappings(entity_type, sync_status);

CREATE TABLE IF NOT EXISTS backup_records (
    id TEXT PRIMARY KEY,
    backup_type TEXT NOT NULL,
    backup_path TEXT NOT NULL,
    manifest_path TEXT NOT NULL DEFAULT '',
    secondary_path TEXT NOT NULL DEFAULT '',
    offsite_path TEXT NOT NULL DEFAULT '',
    encrypted INTEGER NOT NULL DEFAULT 1,
    key_fingerprint TEXT NOT NULL DEFAULT '',
    archive_sha256 TEXT NOT NULL DEFAULT '',
    db_sha256 TEXT NOT NULL DEFAULT '',
    file_count INTEGER NOT NULL DEFAULT 0,
    total_size_bytes INTEGER NOT NULL DEFAULT 0,
    verification_status TEXT NOT NULL DEFAULT 'pending',
    verification_details TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'completed',
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    verified_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_backup_records_created
    ON backup_records(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_backup_records_status
    ON backup_records(status, verification_status);
