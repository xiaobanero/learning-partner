BEGIN IMMEDIATE;
CREATE TABLE note (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES app_user(id),
    kb_id TEXT NOT NULL REFERENCES kb(id),
    title TEXT NOT NULL,
    draft_md TEXT NOT NULL DEFAULT '',
    draft_version INTEGER NOT NULL DEFAULT 1,
    published_document_id TEXT REFERENCES document(id),
    published_content_hash TEXT,
    parent_document_id TEXT REFERENCES document(id),
    created_at TEXT NOT NULL,
    updated_at TEXT,
    deleted_at TEXT
);
CREATE INDEX note_owner ON note(owner_id, kb_id);

CREATE TABLE note_attachment (
    id TEXT PRIMARY KEY,
    note_id TEXT NOT NULL REFERENCES note(id),
    owner_id TEXT NOT NULL REFERENCES app_user(id),
    kb_id TEXT NOT NULL REFERENCES kb(id),
    server_path TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    mime TEXT NOT NULL,
    size_bytes INTEGER NOT NULL
);
CREATE INDEX note_attachment_note ON note_attachment(note_id);
PRAGMA user_version=6;
COMMIT;
