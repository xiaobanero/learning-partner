BEGIN IMMEDIATE;
CREATE TABLE qa_session (
 id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES app_user(id),
 kb_id TEXT NOT NULL REFERENCES kb(id), title TEXT NOT NULL,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);
CREATE TABLE qa_message (
 id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES qa_session(id),
 question TEXT NOT NULL, answer TEXT NOT NULL DEFAULT '', mode TEXT NOT NULL DEFAULT 'common',
 sources_json TEXT NOT NULL DEFAULT '[]', model TEXT NOT NULL DEFAULT '',
 usage_json TEXT NOT NULL DEFAULT '{}', elapsed_ms REAL NOT NULL DEFAULT 0,
 status TEXT NOT NULL DEFAULT 'generating', created_at TEXT NOT NULL, deleted_at TEXT
);
CREATE INDEX qa_owner ON qa_session(owner_id,kb_id);
CREATE INDEX qa_history ON qa_message(session_id,created_at);
PRAGMA user_version=7;
COMMIT;
