BEGIN IMMEDIATE;
CREATE TABLE folder (
    id TEXT PRIMARY KEY,
    kb_id TEXT NOT NULL REFERENCES kb(id),
    parent_id TEXT REFERENCES folder(id),
    name TEXT NOT NULL,
    sort INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX folder_kb_parent ON folder(kb_id, parent_id);
CREATE TABLE document_tag (
    document_id TEXT NOT NULL REFERENCES document(id),
    tag TEXT NOT NULL,
    PRIMARY KEY (document_id, tag)
);
CREATE INDEX document_tag_tag ON document_tag(tag);
PRAGMA user_version=9;
COMMIT;
