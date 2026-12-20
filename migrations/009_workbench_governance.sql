ALTER TABLE pending_approvals ADD COLUMN base_rev INTEGER;
ALTER TABLE person_interactions ADD COLUMN archived_at TEXT;
ALTER TABLE person_interactions ADD COLUMN updated_at TEXT;
ALTER TABLE people_entities ADD COLUMN manual_last_contact_date TEXT NOT NULL DEFAULT '';
UPDATE people_entities SET manual_last_contact_date=last_contact_date
 WHERE last_contact_date <> COALESCE((SELECT MAX(interaction_date) FROM person_interactions WHERE person_id=people_entities.id),'');
CREATE INDEX interaction_timeline ON person_interactions(person_id,archived_at,interaction_date DESC,created_at DESC,id DESC);
CREATE TRIGGER wb_approval_baseline AFTER INSERT ON pending_approvals WHEN NEW.action_type='memory_update_user_stated' BEGIN
 UPDATE pending_approvals SET base_rev=(SELECT current_revision FROM personal_memories WHERE memory_id=NEW.target_id)
 WHERE id=NEW.id;
END;
