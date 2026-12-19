BEGIN IMMEDIATE;
CREATE TABLE backup_job (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL DEFAULT 'export',
    scope TEXT NOT NULL CHECK (scope IN ('full', 'kb')),
    kb_id TEXT,
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'done', 'failed')),
    progress INTEGER NOT NULL DEFAULT 0,
    stage TEXT NOT NULL DEFAULT 'queued',
    filename TEXT,
    size_bytes INTEGER,
    manifest_json TEXT,
    error TEXT,
    created_by TEXT NOT NULL REFERENCES app_user(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX backup_job_created ON backup_job(created_at);

CREATE TABLE restore_job (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('preflight', 'staged', 'switched', 'verified', 'failed', 'aborted')
    ),
    mode TEXT,
    snapshot TEXT,
    package_dir TEXT NOT NULL,
    report_json TEXT,
    error TEXT,
    created_by TEXT NOT NULL REFERENCES app_user(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX restore_job_created ON restore_job(created_at);

CREATE TABLE restore_kb_map (
    restore_id TEXT NOT NULL REFERENCES restore_job(id),
    source_kb_id TEXT NOT NULL,
    target_kb_id TEXT,
    source_name TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('new', 'overwrite', 'skip')),
    PRIMARY KEY (restore_id, source_kb_id)
);

CREATE TABLE restore_account_map (
    id TEXT PRIMARY KEY,
    restore_id TEXT NOT NULL REFERENCES restore_job(id),
    source_user_id TEXT NOT NULL,
    source_username TEXT NOT NULL,
    source_role TEXT NOT NULL,
    target_user_id TEXT REFERENCES app_user(id),
    status TEXT NOT NULL CHECK (status IN ('pending', 'verified', 'quarantined')),
    created_at TEXT NOT NULL,
    verified_at TEXT
);
CREATE INDEX restore_account_status ON restore_account_map(status, target_user_id);
CREATE INDEX restore_account_restore ON restore_account_map(restore_id);

CREATE TABLE restore_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

PRAGMA user_version=18;
COMMIT;
