BEGIN IMMEDIATE;
CREATE TABLE search_history (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
    filters TEXT NOT NULL,
    hit_count INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (owner_id, filters)
);
CREATE INDEX search_history_owner ON search_history(owner_id, created_at DESC);
PRAGMA user_version=20;
COMMIT;
