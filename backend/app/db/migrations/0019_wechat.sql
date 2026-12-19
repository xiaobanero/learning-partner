BEGIN IMMEDIATE;
ALTER TABLE qa_session ADD COLUMN channel TEXT NOT NULL DEFAULT 'web';
ALTER TABLE qa_session ADD COLUMN wechat_user TEXT;
CREATE INDEX qa_session_channel ON qa_session(owner_id, kb_id, channel);

CREATE TABLE wechat_allow (
    user_id TEXT PRIMARY KEY,
    app_user_id TEXT NOT NULL REFERENCES app_user(id),
    default_kb_id TEXT REFERENCES kb(id),
    alias TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    added_at TEXT NOT NULL,
    last_seen_at TEXT
);
CREATE INDEX wechat_allow_app_user ON wechat_allow(app_user_id);

CREATE TABLE wechat_inbound (
    message_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done')),
    received_at TEXT NOT NULL,
    processed_at TEXT
);

CREATE TABLE wechat_outbound (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    session_id TEXT,
    message_id TEXT,
    seq INTEGER NOT NULL DEFAULT 1,
    total INTEGER NOT NULL DEFAULT 1,
    content TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (status IN ('pending', 'confirmed', 'unconfirmed', 'failed')),
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX wechat_outbound_user ON wechat_outbound(user_id, created_at);

CREATE TABLE wechat_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    direction TEXT NOT NULL CHECK (direction IN ('in', 'out', 'event')),
    user_id TEXT,
    kind TEXT NOT NULL DEFAULT 'message',
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX wechat_log_created ON wechat_log(created_at);

CREATE TABLE wechat_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

PRAGMA user_version=19;
COMMIT;
