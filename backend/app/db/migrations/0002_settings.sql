BEGIN IMMEDIATE;
CREATE TABLE setting (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
-- Keep the active embedding for each affected index until a rebuild succeeds.
CREATE TABLE pending_embedding (
    kb_id TEXT PRIMARY KEY,
    active_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
PRAGMA user_version=2;
COMMIT;
