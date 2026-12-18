BEGIN IMMEDIATE;
ALTER TABLE document ADD COLUMN stale INTEGER NOT NULL DEFAULT 0;
CREATE TABLE mindmap (
    id TEXT PRIMARY KEY,
    kb_id TEXT NOT NULL REFERENCES kb(id),
    title TEXT NOT NULL,
    owner_id TEXT NOT NULL REFERENCES app_user(id),
    mode TEXT NOT NULL CHECK (mode IN ('single', 'multi')),
    source_refs TEXT NOT NULL DEFAULT '[]',
    tree_json TEXT NOT NULL,
    aliases_json TEXT NOT NULL DEFAULT '{}',
    skill_id TEXT,
    skill_version TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX mindmap_owner ON mindmap(owner_id, kb_id, created_at);
PRAGMA user_version=14;
COMMIT;
