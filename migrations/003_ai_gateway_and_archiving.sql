-- Project Memory OS AI Gateway, Cost Control & Archiving Migration (003)
-- 非破坏性增量迁移：支持 M3 Token/费用追踪、失败分析队列，以及 M4 知识溯源与全文检索。

CREATE TABLE IF NOT EXISTS ai_usage_records (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    task_type TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens INTEGER NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    total_tokens INTEGER NOT NULL DEFAULT 0 CHECK (total_tokens >= 0),
    estimated_cost_usd REAL NOT NULL DEFAULT 0.0 CHECK (estimated_cost_usd >= 0.0),
    actual_cost_usd REAL,
    cost_source TEXT NOT NULL DEFAULT 'estimated',
    status TEXT NOT NULL,
    error_code TEXT NOT NULL DEFAULT '',
    latency_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ai_usage_created_at ON ai_usage_records(created_at);
CREATE INDEX IF NOT EXISTS idx_ai_usage_provider ON ai_usage_records(provider);
CREATE INDEX IF NOT EXISTS idx_ai_usage_task_type ON ai_usage_records(task_type);

CREATE TABLE IF NOT EXISTS failed_ai_analyses (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    task_type TEXT NOT NULL,
    target_ref TEXT NOT NULL DEFAULT '',
    error_type TEXT NOT NULL,
    error_message TEXT NOT NULL,
    raw_response_excerpt TEXT NOT NULL DEFAULT '',
    retry_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending_review',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_failed_ai_status ON failed_ai_analyses(status);
CREATE INDEX IF NOT EXISTS idx_failed_ai_created_at ON failed_ai_analyses(created_at);

CREATE TABLE IF NOT EXISTS knowledge_assets (
    id TEXT PRIMARY KEY,
    knowledge_id TEXT NOT NULL REFERENCES knowledge(id) ON DELETE CASCADE,
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    UNIQUE(knowledge_id, asset_id)
);

CREATE INDEX IF NOT EXISTS idx_knowledge_assets_kid ON knowledge_assets(knowledge_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_assets_aid ON knowledge_assets(asset_id);

CREATE TABLE IF NOT EXISTS knowledge_relations (
    id TEXT PRIMARY KEY,
    source_knowledge_id TEXT NOT NULL REFERENCES knowledge(id) ON DELETE CASCADE,
    target_knowledge_id TEXT NOT NULL REFERENCES knowledge(id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL DEFAULT 'related_to',
    CHECK (source_knowledge_id <> target_knowledge_id),
    UNIQUE(source_knowledge_id, target_knowledge_id, relation_type)
);

CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
    knowledge_id UNINDEXED,
    title,
    content,
    applicable_conditions,
    limitations,
    tokenize = 'unicode61'
);
