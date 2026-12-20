-- A mirror is compared to two independent bases. Empty bases are never
-- reconstructed from a previously edited Markdown frontmatter.
ALTER TABLE vault_sync_state ADD COLUMN base_revision INTEGER;
ALTER TABLE vault_sync_state ADD COLUMN file_digest TEXT NOT NULL DEFAULT '';
ALTER TABLE vault_sync_state ADD COLUMN layout_digest TEXT NOT NULL DEFAULT '';
ALTER TABLE vault_sync_state ADD COLUMN tail_size INTEGER NOT NULL DEFAULT 0;
ALTER TABLE vault_sync_state ADD COLUMN approval_id TEXT;
CREATE INDEX vault_unresolved ON vault_sync_state(sync_status,entity_type);

-- Private, local history of the versions used in an explicit resolution.
CREATE TABLE vault_resolution_history (
    id TEXT PRIMARY KEY,
    sync_id TEXT NOT NULL REFERENCES vault_sync_state(id),
    local_revision INTEGER NOT NULL,
    label TEXT NOT NULL,
    local_body TEXT NOT NULL,
    reviewed_body TEXT NOT NULL,
    mirror_body TEXT NOT NULL,
    comparison TEXT NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN ('keep_local','accept_remote','request_approval')),
    decided_at TEXT NOT NULL
);
CREATE INDEX vault_resolution_index ON vault_resolution_history(sync_id,decided_at);
