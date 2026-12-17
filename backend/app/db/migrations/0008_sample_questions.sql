BEGIN IMMEDIATE;
CREATE TABLE question (
  id TEXT PRIMARY KEY,
  kb_id TEXT NOT NULL,
  owner_id TEXT NOT NULL REFERENCES app_user(id),
  type TEXT NOT NULL,
  stem TEXT NOT NULL,
  options_json TEXT,
  answer TEXT NOT NULL,
  explanation TEXT,
  rubric TEXT,
  difficulty INTEGER,
  source_refs TEXT,
  origin TEXT,
  created_at TEXT NOT NULL,
  deleted_at TEXT
);
CREATE INDEX question_kb ON question(kb_id, type, difficulty);
INSERT INTO setting (key, value_json, updated_at)
SELECT 'onboarded', 'true', strftime('%Y-%m-%dT%H:%M:%fZ','now')
WHERE EXISTS (SELECT 1 FROM kb WHERE deleted_at IS NULL)
  AND NOT EXISTS (SELECT 1 FROM setting WHERE key='onboarded');
PRAGMA user_version=8;
COMMIT;
