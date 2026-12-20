-- UI change feed. Only identifiers and monotonic revisions enter this log.
CREATE TABLE ui_events(seq INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL,
 entity_id TEXT, rev INTEGER, at TEXT NOT NULL DEFAULT(strftime('%Y-%m-%dT%H:%M:%fZ','now')));
CREATE INDEX ui_events_topic ON ui_events(topic,seq);
CREATE INDEX ui_events_at ON ui_events(at);
CREATE TABLE entity_versions(kind TEXT NOT NULL,id TEXT NOT NULL,rev INTEGER NOT NULL,PRIMARY KEY(kind,id));
CREATE TABLE operation_receipts(id TEXT PRIMARY KEY, digest TEXT NOT NULL, target_id TEXT, result_rev INTEGER,
 job_ids TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE mirror_outbox(kind TEXT NOT NULL,id TEXT NOT NULL,rev INTEGER NOT NULL,state TEXT NOT NULL DEFAULT 'pending',
 PRIMARY KEY(kind,id));
CREATE INDEX assets_newest ON assets(updated_at DESC,id DESC);
CREATE INDEX projects_recent ON projects(status,updated_at DESC,id DESC);
CREATE TRIGGER ui_trim AFTER INSERT ON ui_events WHEN NEW.seq % 256=0 BEGIN
 DELETE FROM ui_events WHERE seq<=NEW.seq-49744 OR at < strftime('%Y-%m-%dT%H:%M:%fZ','now','-1 day');
 DELETE FROM operation_receipts WHERE created_at < datetime('now','-1 day');
END;
CREATE TRIGGER wb_memory_insert AFTER INSERT ON personal_memories BEGIN
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('memory',NEW.memory_id,NEW.current_revision);
END;
CREATE TRIGGER wb_memory_update AFTER UPDATE ON personal_memories WHEN OLD.current_revision<>NEW.current_revision BEGIN
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('memory',NEW.memory_id,NEW.current_revision);
END;
CREATE TRIGGER wb_knowledge_insert AFTER INSERT ON knowledge BEGIN
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('knowledge',NEW.id,NEW.current_revision);
END;
CREATE TRIGGER wb_knowledge_update AFTER UPDATE ON knowledge WHEN OLD.current_revision<>NEW.current_revision BEGIN
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('knowledge',NEW.id,NEW.current_revision);
END;
INSERT INTO entity_versions SELECT 'job',id,1 FROM jobs;
CREATE TRIGGER wb_job_insert AFTER INSERT ON jobs BEGIN
 INSERT INTO entity_versions VALUES('job',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('job',NEW.id,(SELECT rev FROM entity_versions WHERE kind='job' AND id=NEW.id));
END;
CREATE TRIGGER wb_job_update AFTER UPDATE ON jobs BEGIN
 INSERT INTO entity_versions VALUES('job',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('job',NEW.id,(SELECT rev FROM entity_versions WHERE kind='job' AND id=NEW.id));
END;
INSERT INTO entity_versions SELECT 'project',id,1 FROM projects;
CREATE TRIGGER wb_project_insert AFTER INSERT ON projects BEGIN
 INSERT INTO entity_versions VALUES('project',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('project',NEW.id,(SELECT rev FROM entity_versions WHERE kind='project' AND id=NEW.id));
END;
CREATE TRIGGER wb_project_update AFTER UPDATE OF name,status,description,updated_at,tech_stack,progress_summary,technical_notes,retrospective,plan_summary,goals ON projects BEGIN
 INSERT INTO entity_versions VALUES('project',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('project',NEW.id,(SELECT rev FROM entity_versions WHERE kind='project' AND id=NEW.id));
END;
INSERT INTO entity_versions SELECT 'asset',id,1 FROM assets;
CREATE TRIGGER wb_asset_insert AFTER INSERT ON assets BEGIN
 INSERT INTO entity_versions VALUES('asset',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('asset',NEW.id,(SELECT rev FROM entity_versions WHERE kind='asset' AND id=NEW.id));
END;
CREATE TRIGGER wb_asset_update AFTER UPDATE ON assets BEGIN
 INSERT INTO entity_versions VALUES('asset',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('asset',NEW.id,(SELECT rev FROM entity_versions WHERE kind='asset' AND id=NEW.id));
END;
INSERT INTO entity_versions SELECT 'person',id,1 FROM people_entities;
CREATE TRIGGER wb_person_insert AFTER INSERT ON people_entities BEGIN
 INSERT INTO entity_versions VALUES('person',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('person',NEW.id,(SELECT rev FROM entity_versions WHERE kind='person' AND id=NEW.id));
END;
CREATE TRIGGER wb_person_update AFTER UPDATE OF updated_at,status,closeness,last_contact_date ON people_entities BEGIN
 INSERT INTO entity_versions VALUES('person',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('person',NEW.id,(SELECT rev FROM entity_versions WHERE kind='person' AND id=NEW.id));
END;
INSERT INTO entity_versions SELECT 'approval',id,1 FROM pending_approvals;
CREATE TRIGGER wb_approval_insert AFTER INSERT ON pending_approvals BEGIN
 INSERT INTO entity_versions VALUES('approval',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('approval',NEW.id,(SELECT rev FROM entity_versions WHERE kind='approval' AND id=NEW.id));
END;
CREATE TRIGGER wb_approval_update AFTER UPDATE ON pending_approvals BEGIN
 INSERT INTO entity_versions VALUES('approval',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('approval',NEW.id,(SELECT rev FROM entity_versions WHERE kind='approval' AND id=NEW.id));
END;
INSERT INTO entity_versions SELECT 'conflict',id,1 FROM knowledge_conflicts;
CREATE TRIGGER wb_conflict_insert AFTER INSERT ON knowledge_conflicts BEGIN
 INSERT INTO entity_versions VALUES('conflict',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('conflict',NEW.id,(SELECT rev FROM entity_versions WHERE kind='conflict' AND id=NEW.id));
END;
CREATE TRIGGER wb_conflict_update AFTER UPDATE ON knowledge_conflicts BEGIN
 INSERT INTO entity_versions VALUES('conflict',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('conflict',NEW.id,(SELECT rev FROM entity_versions WHERE kind='conflict' AND id=NEW.id));
END;
INSERT INTO entity_versions SELECT 'sync',rule_id,1 FROM automation_rules;
CREATE TRIGGER wb_sync_insert AFTER INSERT ON automation_rules BEGIN
 INSERT INTO entity_versions VALUES('sync',NEW.rule_id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('sync',NEW.rule_id,(SELECT rev FROM entity_versions WHERE kind='sync' AND id=NEW.rule_id));
END;
CREATE TRIGGER wb_sync_update AFTER UPDATE OF enabled,interval_minutes ON automation_rules BEGIN
 INSERT INTO entity_versions VALUES('sync',NEW.rule_id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('sync',NEW.rule_id,(SELECT rev FROM entity_versions WHERE kind='sync' AND id=NEW.rule_id));
END;
INSERT INTO entity_versions SELECT 'interaction',id,1 FROM person_interactions;
CREATE TRIGGER wb_interaction_insert AFTER INSERT ON person_interactions BEGIN
 INSERT INTO entity_versions VALUES('interaction',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('person',NEW.person_id,NULL);
END;
CREATE TRIGGER wb_interaction_update AFTER UPDATE ON person_interactions BEGIN
 INSERT INTO entity_versions VALUES('interaction',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('person',NEW.person_id,NULL);
END;
INSERT INTO entity_versions SELECT 'vault',id,1 FROM vault_sync_state;
CREATE TRIGGER wb_vault_insert AFTER INSERT ON vault_sync_state BEGIN
 INSERT INTO entity_versions VALUES('vault',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('sync',NEW.id,(SELECT rev FROM entity_versions WHERE kind='vault' AND id=NEW.id));
END;
CREATE TRIGGER wb_vault_update AFTER UPDATE ON vault_sync_state BEGIN
 INSERT INTO entity_versions VALUES('vault',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('sync',NEW.id,(SELECT rev FROM entity_versions WHERE kind='vault' AND id=NEW.id));
END;
INSERT INTO entity_versions SELECT 'notion',id,1 FROM notion_sync_mappings;
CREATE TRIGGER wb_notion_insert AFTER INSERT ON notion_sync_mappings BEGIN
 INSERT INTO entity_versions VALUES('notion',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('sync',NEW.id,(SELECT rev FROM entity_versions WHERE kind='notion' AND id=NEW.id));
END;
CREATE TRIGGER wb_notion_update AFTER UPDATE ON notion_sync_mappings BEGIN
 INSERT INTO entity_versions VALUES('notion',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('sync',NEW.id,(SELECT rev FROM entity_versions WHERE kind='notion' AND id=NEW.id));
END;
INSERT INTO entity_versions SELECT 'backup',id,1 FROM backup_records;
CREATE TRIGGER wb_backup_insert AFTER INSERT ON backup_records BEGIN
 INSERT INTO entity_versions VALUES('backup',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('sync',NEW.id,(SELECT rev FROM entity_versions WHERE kind='backup' AND id=NEW.id));
END;
CREATE TRIGGER wb_backup_update AFTER UPDATE ON backup_records BEGIN
 INSERT INTO entity_versions VALUES('backup',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('sync',NEW.id,(SELECT rev FROM entity_versions WHERE kind='backup' AND id=NEW.id));
END;
INSERT INTO entity_versions SELECT 'source',id,1 FROM source_materials;
CREATE TRIGGER wb_source_insert AFTER INSERT ON source_materials BEGIN
 INSERT INTO entity_versions VALUES('source',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('knowledge',NEW.id,(SELECT rev FROM entity_versions WHERE kind='source' AND id=NEW.id));
END;
CREATE TRIGGER wb_source_update AFTER UPDATE ON source_materials BEGIN
 INSERT INTO entity_versions VALUES('source',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('knowledge',NEW.id,(SELECT rev FROM entity_versions WHERE kind='source' AND id=NEW.id));
END;
INSERT INTO entity_versions SELECT 'review',id,1 FROM review_reports;
CREATE TRIGGER wb_review_insert AFTER INSERT ON review_reports BEGIN
 INSERT INTO entity_versions VALUES('review',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('knowledge',NEW.id,(SELECT rev FROM entity_versions WHERE kind='review' AND id=NEW.id));
END;
CREATE TRIGGER wb_review_update AFTER UPDATE ON review_reports BEGIN
 INSERT INTO entity_versions VALUES('review',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('knowledge',NEW.id,(SELECT rev FROM entity_versions WHERE kind='review' AND id=NEW.id));
END;
INSERT INTO entity_versions SELECT 'session',id,1 FROM agent_sessions;
CREATE TRIGGER wb_session_insert AFTER INSERT ON agent_sessions BEGIN
 INSERT INTO entity_versions VALUES('session',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('activity',NEW.id,(SELECT rev FROM entity_versions WHERE kind='session' AND id=NEW.id));
END;
CREATE TRIGGER wb_session_update AFTER UPDATE ON agent_sessions BEGIN
 INSERT INTO entity_versions VALUES('session',NEW.id,1) ON CONFLICT(kind,id) DO UPDATE SET rev=rev+1;
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('activity',NEW.id,(SELECT rev FROM entity_versions WHERE kind='session' AND id=NEW.id));
END;
