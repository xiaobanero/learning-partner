BEGIN IMMEDIATE;
CREATE TABLE learning_path (
    id TEXT PRIMARY KEY,
    kb_id TEXT NOT NULL REFERENCES kb(id),
    kb_ids TEXT NOT NULL,
    goal TEXT NOT NULL,
    level TEXT NOT NULL CHECK (level IN ('入门', '有基础', '进阶')),
    owner_id TEXT NOT NULL REFERENCES app_user(id),
    daily_minutes INTEGER NOT NULL,
    start_date TEXT NOT NULL,
    target_date TEXT NOT NULL,
    timezone TEXT NOT NULL,
    review_enabled INTEGER NOT NULL DEFAULT 0,
    review_note TEXT,
    revision INTEGER NOT NULL DEFAULT 1,
    skill_id TEXT,
    skill_version TEXT,
    skill_source TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX learning_path_owner ON learning_path(owner_id, created_at);

CREATE TABLE path_stage (
    id TEXT PRIMARY KEY,
    path_id TEXT NOT NULL REFERENCES learning_path(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    title TEXT NOT NULL,
    objective TEXT,
    est_minutes INTEGER NOT NULL DEFAULT 0,
    start_date TEXT,
    end_date TEXT,
    status TEXT NOT NULL DEFAULT 'todo'
);
CREATE INDEX path_stage_path ON path_stage(path_id, seq);

CREATE TABLE path_task (
    id TEXT PRIMARY KEY,
    path_id TEXT NOT NULL REFERENCES learning_path(id) ON DELETE CASCADE,
    stage_id TEXT NOT NULL REFERENCES path_stage(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    title TEXT NOT NULL,
    task_type TEXT NOT NULL CHECK (task_type IN ('read', 'practice', 'review')),
    ref_doc_ids TEXT,
    ref_question_ids TEXT,
    question_count INTEGER NOT NULL DEFAULT 0,
    est_minutes INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'todo' CHECK (status IN ('todo', 'doing', 'done', 'skipped')),
    due_date TEXT,
    original_due_date TEXT,
    completed_at TEXT,
    duration_s INTEGER,
    updated_at TEXT NOT NULL
);
CREATE INDEX path_task_path ON path_task(path_id, due_date, seq);
CREATE INDEX path_task_stage ON path_task(stage_id, seq);

CREATE TABLE path_checkin (
    id TEXT PRIMARY KEY,
    path_id TEXT NOT NULL REFERENCES learning_path(id) ON DELETE CASCADE,
    owner_id TEXT NOT NULL REFERENCES app_user(id),
    task_id TEXT,
    action TEXT NOT NULL CHECK (action IN ('done', 'skipped', 'postponed')),
    local_date TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX path_checkin_owner ON path_checkin(path_id, owner_id, local_date);

PRAGMA user_version=17;
COMMIT;
