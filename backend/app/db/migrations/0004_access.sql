BEGIN IMMEDIATE;
CREATE TABLE auth_session (
  token_hash TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES app_user(id),
  expires_at TEXT NOT NULL,
  revoked_at TEXT
);
CREATE INDEX auth_session_user ON auth_session(user_id, expires_at);
CREATE TABLE member_invite (
  id TEXT PRIMARY KEY,
  token_hash TEXT NOT NULL UNIQUE,
  created_by TEXT NOT NULL REFERENCES app_user(id),
  expires_at TEXT NOT NULL,
  used_at TEXT,
  revoked_at TEXT
);
CREATE TABLE password_reset (
  token_hash TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES app_user(id),
  created_by TEXT NOT NULL REFERENCES app_user(id),
  expires_at TEXT NOT NULL,
  used_at TEXT,
  revoked_at TEXT
);
CREATE TABLE invite_kb (
  invite_id TEXT NOT NULL REFERENCES member_invite(id),
  kb_id TEXT NOT NULL REFERENCES kb(id),
  PRIMARY KEY (invite_id, kb_id)
);
CREATE TABLE kb_member (
  kb_id TEXT NOT NULL REFERENCES kb(id),
  user_id TEXT NOT NULL REFERENCES app_user(id),
  granted_by TEXT NOT NULL REFERENCES app_user(id),
  granted_at TEXT NOT NULL,
  PRIMARY KEY (kb_id, user_id)
);
CREATE INDEX kb_member_user ON kb_member(user_id, kb_id);
CREATE TABLE access_event (
  id TEXT PRIMARY KEY,
  actor_id TEXT NOT NULL REFERENCES app_user(id),
  target_user_id TEXT REFERENCES app_user(id),
  kb_id TEXT REFERENCES kb(id),
  action TEXT NOT NULL CHECK (action IN ('grant', 'revoke', 'disable')),
  created_at TEXT NOT NULL
);
PRAGMA user_version=4;
COMMIT;
