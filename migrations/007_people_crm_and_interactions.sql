-- Project Memory OS Migration (007): 人际关系表（Personal CRM）与互动时间线
-- 非破坏性增量迁移：完全保留 001-006 既有全部表、触发器、索引与生产数据，
-- 扩展既有 people_entities 预留表，新增喜好、雷区、性格特点、工作偏好、亲密度等字段，
-- 并新增 people_fts 中文全文检索索引与 person_interactions 轻量化互动记录表。

-- =============================================================================
-- 1. 扩展 people_entities 预留表
-- =============================================================================
ALTER TABLE people_entities ADD COLUMN nickname TEXT NOT NULL DEFAULT '';
ALTER TABLE people_entities ADD COLUMN relationship_type TEXT NOT NULL DEFAULT 'other';
ALTER TABLE people_entities ADD COLUMN closeness INTEGER NOT NULL DEFAULT 3 CHECK (closeness BETWEEN 1 AND 5);
ALTER TABLE people_entities ADD COLUMN status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived'));
ALTER TABLE people_entities ADD COLUMN how_met TEXT NOT NULL DEFAULT '';
ALTER TABLE people_entities ADD COLUMN first_met_date TEXT NOT NULL DEFAULT '';
ALTER TABLE people_entities ADD COLUMN last_contact_date TEXT NOT NULL DEFAULT '';
ALTER TABLE people_entities ADD COLUMN birthday TEXT NOT NULL DEFAULT '';
ALTER TABLE people_entities ADD COLUMN contact_info TEXT NOT NULL DEFAULT '';
ALTER TABLE people_entities ADD COLUMN likes TEXT NOT NULL DEFAULT '';
ALTER TABLE people_entities ADD COLUMN dislikes TEXT NOT NULL DEFAULT '';
ALTER TABLE people_entities ADD COLUMN traits TEXT NOT NULL DEFAULT '';
ALTER TABLE people_entities ADD COLUMN work_preferences TEXT NOT NULL DEFAULT '';
ALTER TABLE people_entities ADD COLUMN communication_style TEXT NOT NULL DEFAULT '';
ALTER TABLE people_entities ADD COLUMN tags TEXT NOT NULL DEFAULT '[]';
ALTER TABLE people_entities ADD COLUMN related_memory_ids TEXT NOT NULL DEFAULT '[]';
ALTER TABLE people_entities ADD COLUMN vault_checksum TEXT NOT NULL DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_people_rel_type ON people_entities(relationship_type);
CREATE INDEX IF NOT EXISTS idx_people_status ON people_entities(status);
CREATE INDEX IF NOT EXISTS idx_people_closeness ON people_entities(closeness DESC, last_contact_date DESC);

-- =============================================================================
-- 2. 全文检索虚拟表（people_fts）
-- =============================================================================
CREATE VIRTUAL TABLE IF NOT EXISTS people_fts USING fts5(
    person_id UNINDEXED,
    name,
    nickname,
    organization,
    role,
    relationship,
    likes,
    dislikes,
    traits,
    work_preferences,
    communication_style,
    how_met,
    notes,
    tags,
    tokenize = 'unicode61'
);

-- =============================================================================
-- 3. 轻量化互动 / 见面记录表（person_interactions）
-- =============================================================================
CREATE TABLE IF NOT EXISTS person_interactions (
    id TEXT PRIMARY KEY,
    person_id TEXT NOT NULL REFERENCES people_entities(id) ON DELETE CASCADE,
    interaction_date TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT '线下见面',
    summary TEXT NOT NULL,
    follow_up TEXT NOT NULL DEFAULT '',
    mood TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_person_interactions_pid
    ON person_interactions(person_id, interaction_date DESC, created_at DESC);
