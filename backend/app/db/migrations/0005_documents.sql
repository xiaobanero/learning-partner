BEGIN IMMEDIATE;
CREATE TABLE document (
    id TEXT PRIMARY KEY,
    kb_id TEXT NOT NULL REFERENCES kb(id),
    title TEXT NOT NULL,
    visibility TEXT NOT NULL CHECK (visibility IN ('shared', 'personal')),
    owner_id TEXT REFERENCES app_user(id),
    source_type TEXT NOT NULL CHECK (source_type IN ('upload', 'note', 'url')),
    source_path TEXT,
    source_url TEXT,
    mime TEXT,
    size_bytes INTEGER,
    content_hash TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'pending', 'parsing', 'chunking', 'embedding', 'indexed', 'indexed_partial', 'failed'
    )),
    error TEXT,
    warning TEXT,
    page_count INTEGER,
    meta_json TEXT,
    folder_id TEXT,
    doc_group_id TEXT,
    doc_type TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    is_current INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT,
    deleted_at TEXT,
    purge_after TEXT,
    CHECK (visibility = 'shared' OR owner_id IS NOT NULL)
);
CREATE INDEX document_kb_status ON document(kb_id, status);
CREATE INDEX document_scope ON document(kb_id, visibility, owner_id);
CREATE UNIQUE INDEX document_shared_hash ON document(kb_id, content_hash)
    WHERE visibility = 'shared' AND deleted_at IS NULL AND is_current = 1;
CREATE UNIQUE INDEX document_personal_hash ON document(kb_id, owner_id, content_hash)
    WHERE visibility = 'personal' AND deleted_at IS NULL AND is_current = 1;

CREATE TABLE chunk (
    id TEXT PRIMARY KEY,
    kb_id TEXT NOT NULL,
    document_id TEXT NOT NULL REFERENCES document(id),
    seq INTEGER,
    text TEXT NOT NULL,
    tokens INTEGER,
    page_no INTEGER,
    section TEXT,
    lightrag_chunk_id TEXT,
    generation INTEGER NOT NULL
);
CREATE INDEX chunk_document_seq ON chunk(document_id, seq);

CREATE TABLE index_generation (
    kb_id TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    generation INTEGER NOT NULL,
    fingerprint TEXT NOT NULL,
    model_name TEXT NOT NULL,
    dimension INTEGER NOT NULL,
    chunk_size INTEGER NOT NULL,
    chunk_overlap INTEGER NOT NULL,
    vector_only INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('building', 'ready', 'partial')),
    active INTEGER NOT NULL DEFAULT 0,
    rebuild INTEGER NOT NULL DEFAULT 0,
    manifest TEXT,
    created_at TEXT NOT NULL,
    ready_at TEXT,
    PRIMARY KEY (kb_id, scope_key, generation)
);

CREATE TABLE ingest_task (
    id TEXT PRIMARY KEY,
    document_id TEXT REFERENCES document(id),
    kb_id TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    generation INTEGER NOT NULL,
    fingerprint TEXT NOT NULL,
    stage TEXT NOT NULL,
    claimed INTEGER NOT NULL DEFAULT 0,
    warning TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX ingest_task_document ON ingest_task(document_id);
PRAGMA user_version=5;
COMMIT;
