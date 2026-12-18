-- Project Memory OS Discovery & GitHub Metadata Migration (002)
-- 非破坏性增量迁移：支持 M2 注册目录扫描、增量文件状态追踪、持久化候选事件队列与 GitHub 仓库身份索引。

CREATE TABLE IF NOT EXISTS scan_runs (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES source_registry(id) ON DELETE CASCADE,
    scan_mode TEXT NOT NULL,
    status TEXT NOT NULL,
    files_seen INTEGER NOT NULL DEFAULT 0,
    files_excluded INTEGER NOT NULL DEFAULT 0,
    candidates_created INTEGER NOT NULL DEFAULT 0,
    files_unchanged INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    error_message TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_scan_runs_source_id ON scan_runs(source_id);
CREATE INDEX IF NOT EXISTS idx_scan_runs_started_at ON scan_runs(started_at);

CREATE TABLE IF NOT EXISTS source_file_state (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES source_registry(id) ON DELETE CASCADE,
    file_path TEXT NOT NULL,
    file_size INTEGER NOT NULL DEFAULT 0,
    mtime_ns INTEGER NOT NULL DEFAULT 0,
    content_hash TEXT NOT NULL DEFAULT '',
    metadata_only INTEGER NOT NULL DEFAULT 0,
    last_seen_at TEXT NOT NULL,
    UNIQUE(source_id, file_path)
);

CREATE INDEX IF NOT EXISTS idx_source_file_state_source ON source_file_state(source_id);
CREATE INDEX IF NOT EXISTS idx_source_file_state_hash ON source_file_state(content_hash);

CREATE TABLE IF NOT EXISTS discovery_candidates (
    id TEXT PRIMARY KEY,
    source_id TEXT REFERENCES source_registry(id) ON DELETE SET NULL,
    source_type TEXT NOT NULL,
    file_path TEXT NOT NULL,
    event_type TEXT NOT NULL,
    content_hash TEXT NOT NULL DEFAULT '',
    file_size INTEGER NOT NULL DEFAULT 0,
    metadata_only INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    retry_count INTEGER NOT NULL DEFAULT 0,
    details TEXT NOT NULL DEFAULT '{}',
    detected_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_discovery_candidates_status ON discovery_candidates(status);
CREATE INDEX IF NOT EXISTS idx_discovery_candidates_source ON discovery_candidates(source_id);
CREATE INDEX IF NOT EXISTS idx_discovery_candidates_path ON discovery_candidates(file_path);

CREATE TABLE IF NOT EXISTS github_repositories (
    id TEXT PRIMARY KEY,
    github_repo_id INTEGER NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    name TEXT NOT NULL,
    owner TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT '',
    license_name TEXT NOT NULL DEFAULT '',
    default_branch TEXT NOT NULL DEFAULT 'main',
    html_url TEXT NOT NULL DEFAULT '',
    clone_url TEXT NOT NULL DEFAULT '',
    is_private INTEGER NOT NULL DEFAULT 0,
    analysis_level INTEGER NOT NULL DEFAULT 1,
    verification_tier TEXT NOT NULL DEFAULT 'external_reference',
    local_project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    readme_excerpt TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    last_pushed_at TEXT,
    synced_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_github_repos_full_name ON github_repositories(full_name);
CREATE INDEX IF NOT EXISTS idx_github_repos_local_project ON github_repositories(local_project_id);
