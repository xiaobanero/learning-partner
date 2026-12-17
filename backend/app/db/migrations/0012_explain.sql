BEGIN IMMEDIATE;
CREATE TABLE explanation (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    kb_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    target TEXT NOT NULL,
    level TEXT NOT NULL,
    skill_id TEXT NOT NULL,
    skill_version TEXT NOT NULL,
    scope_json TEXT NOT NULL,
    markdown TEXT,
    sources_json TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT
);
CREATE INDEX explanation_owner ON explanation(owner_id, kb_id, created_at);
PRAGMA user_version=12;
COMMIT;
