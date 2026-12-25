-- Project Memory OS Migration 016: 深度复测加固持久化（Notion 三方投影基线、验证独立核验持久化、MCP 跨进程幂等去重表）
-- 非破坏性增量迁移：历史迁移 001-015 严格保持只读不可变。

ALTER TABLE notion_sync_mappings ADD COLUMN synced_projection_json TEXT NOT NULL DEFAULT '';

ALTER TABLE validation_records ADD COLUMN actor TEXT NOT NULL DEFAULT 'system';
ALTER TABLE validation_records ADD COLUMN promotion_eligible INTEGER NOT NULL DEFAULT 1;

CREATE TABLE IF NOT EXISTS mcp_proposal_receipts (
    client_name TEXT NOT NULL,
    request_id TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    proposal_kind TEXT NOT NULL,
    target_ref TEXT NOT NULL DEFAULT '',
    created_ref TEXT NOT NULL,
    response_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (client_name, request_id)
);

CREATE INDEX IF NOT EXISTS idx_mcp_proposal_created
    ON mcp_proposal_receipts(created_at DESC);
