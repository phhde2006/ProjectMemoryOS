CREATE TABLE wiki_runs(job_id TEXT PRIMARY KEY REFERENCES jobs(id),fingerprint TEXT NOT NULL UNIQUE,
 source_id TEXT,knowledge_id TEXT,mode TEXT,checkpoint INTEGER NOT NULL DEFAULT 0, dedup INTEGER NOT NULL DEFAULT 0);
CREATE TABLE wiki_steps(job_id TEXT REFERENCES wiki_runs(job_id), step INTEGER CHECK(step BETWEEN 1 AND 9),
 state TEXT NOT NULL,at TEXT,code TEXT, PRIMARY KEY(job_id,step));
CREATE TRIGGER wb_stage AFTER UPDATE ON wiki_steps BEGIN
 INSERT INTO ui_events(topic,entity_id,rev) VALUES('wiki',NEW.job_id,NULL);
END;
