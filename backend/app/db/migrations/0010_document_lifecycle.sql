BEGIN IMMEDIATE;
ALTER TABLE document ADD COLUMN pending_activation INTEGER NOT NULL DEFAULT 0;
ALTER TABLE document ADD COLUMN trash_batch TEXT;
ALTER TABLE folder ADD COLUMN deleted_at TEXT;
ALTER TABLE folder ADD COLUMN purge_after TEXT;
ALTER TABLE folder ADD COLUMN trash_batch TEXT;
UPDATE document SET doc_group_id = id WHERE doc_group_id IS NULL;
CREATE INDEX IF NOT EXISTS document_group_version ON document(doc_group_id, version);
CREATE INDEX IF NOT EXISTS folder_deleted ON folder(kb_id, deleted_at);
CREATE TABLE lifecycle_lock (
    name TEXT PRIMARY KEY,
    holder TEXT NOT NULL,
    acquired_at TEXT NOT NULL
);
CREATE TABLE cleanup_residue (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    target_id TEXT NOT NULL,
    kb_id TEXT,
    detail TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    isolated_at TEXT NOT NULL
);
CREATE TABLE version_policy (
    kb_id TEXT PRIMARY KEY,
    auto_prune INTEGER NOT NULL DEFAULT 0,
    keep_count INTEGER,
    updated_at TEXT NOT NULL
);
PRAGMA user_version=10;
COMMIT;
