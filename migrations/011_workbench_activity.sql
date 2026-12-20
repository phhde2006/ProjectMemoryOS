CREATE TABLE agent_activity(call_id TEXT PRIMARY KEY, at TEXT NOT NULL,client TEXT NOT NULL,tool TEXT NOT NULL,
 required TEXT NOT NULL,granted TEXT NOT NULL,decision TEXT NOT NULL,action TEXT NOT NULL,duration_ms INTEGER NOT NULL,reason_code TEXT);
CREATE INDEX activity_recent ON agent_activity(at DESC);
CREATE INDEX activity_client ON agent_activity(client,at DESC);
CREATE TRIGGER wb_activity AFTER INSERT ON agent_activity BEGIN
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('activity',NEW.call_id,NULL);
END;
CREATE TABLE notion_comparisons(id TEXT PRIMARY KEY REFERENCES notion_sync_mappings(id) ON DELETE CASCADE,
 remote_stamp TEXT NOT NULL,local_stamp TEXT NOT NULL,changes TEXT NOT NULL);
CREATE TRIGGER clear_comparison AFTER UPDATE ON notion_sync_mappings WHEN NEW.sync_status!='conflict' BEGIN
 DELETE FROM notion_comparisons WHERE id=NEW.id;
END;
