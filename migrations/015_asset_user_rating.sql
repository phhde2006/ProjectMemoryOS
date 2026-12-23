-- Project Memory OS Migration (015)
-- 为资产表新增用户主观权重评分（1~5 星，NULL 表示未评分）、态度评语与最后评分时间。

ALTER TABLE assets
    ADD COLUMN user_rating INTEGER DEFAULT NULL
    CHECK (user_rating IS NULL OR (user_rating >= 1 AND user_rating <= 5));

ALTER TABLE assets
    ADD COLUMN user_attitude_note TEXT NOT NULL DEFAULT '';

ALTER TABLE assets
    ADD COLUMN rated_at TEXT;

CREATE INDEX IF NOT EXISTS idx_assets_user_rating ON assets(user_rating);
