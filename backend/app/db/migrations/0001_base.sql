BEGIN IMMEDIATE;
CREATE TABLE app_user (
  id TEXT PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  role TEXT NOT NULL CHECK (role IN ('admin','member')),
  password_hash TEXT,
  enabled INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);
INSERT INTO app_user (id, username, role, created_at)
VALUES (lower(hex(randomblob(16))), 'admin', 'admin', strftime('%Y-%m-%dT%H:%M:%fZ','now'));
PRAGMA user_version=1;
COMMIT;
