BEGIN IMMEDIATE;
CREATE TABLE kb (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    embedding_model TEXT NOT NULL,
    provider_version TEXT NOT NULL,
    dimension INTEGER NOT NULL CHECK (dimension > 0),
    chunk_size INTEGER NOT NULL,
    chunk_overlap INTEGER NOT NULL CHECK (chunk_overlap >= 0 AND chunk_overlap < chunk_size),
    pending_size INTEGER,
    pending_overlap INTEGER,
    doc_count INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    entity_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);
CREATE UNIQUE INDEX kb_active_name ON kb(name) WHERE deleted_at IS NULL;
PRAGMA user_version=3;
COMMIT;
