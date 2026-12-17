BEGIN IMMEDIATE;
CREATE TABLE skill (
    id TEXT NOT NULL,
    name TEXT,
    version TEXT,
    source TEXT NOT NULL CHECK (source IN ('builtin', 'imported')),
    dir_path TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    trigger_desc TEXT,
    applied_count INTEGER NOT NULL DEFAULT 0,
    imported_at TEXT,
    last_used_at TEXT,
    PRIMARY KEY (id, source)
);
CREATE TABLE skill_use (
    skill_id TEXT NOT NULL,
    version TEXT NOT NULL,
    applied_count INTEGER NOT NULL DEFAULT 0,
    last_used_at TEXT,
    PRIMARY KEY (skill_id, version)
);
CREATE TABLE skill_issue (
    dir_path TEXT PRIMARY KEY,
    skill_id TEXT,
    reason TEXT NOT NULL,
    scanned_at TEXT NOT NULL
);
PRAGMA user_version=11;
COMMIT;
