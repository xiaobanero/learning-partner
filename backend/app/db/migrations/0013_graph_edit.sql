BEGIN IMMEDIATE;
CREATE TABLE graph_state (
 kb_id TEXT PRIMARY KEY REFERENCES kb(id),
 revision INTEGER NOT NULL DEFAULT 0,
 cursor INTEGER NOT NULL DEFAULT 0,
 snapshot_json TEXT NOT NULL DEFAULT '{}'
 ,manual_json TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE graph_edit (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 kb_id TEXT NOT NULL REFERENCES kb(id),
 seq INTEGER NOT NULL,
 before_json TEXT NOT NULL,
 after_json TEXT NOT NULL,
 action_json TEXT NOT NULL,
 active INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL
);
CREATE INDEX graph_edit_kb_seq ON graph_edit(kb_id, seq);
PRAGMA user_version=13;
COMMIT;
