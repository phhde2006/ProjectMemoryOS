-- Pre-dispatch reservation and final settlement share a single ledger row.
ALTER TABLE ai_usage_records ADD COLUMN request_group TEXT NOT NULL DEFAULT '';
ALTER TABLE ai_usage_records ADD COLUMN attempt_number INTEGER NOT NULL DEFAULT 1 CHECK(attempt_number >= 1);
ALTER TABLE ai_usage_records ADD COLUMN billing_state TEXT NOT NULL DEFAULT 'legacy';
CREATE UNIQUE INDEX ai_attempt ON ai_usage_records(request_group, attempt_number) WHERE request_group<>'';
