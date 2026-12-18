BEGIN IMMEDIATE;
ALTER TABLE question ADD COLUMN kb_ids TEXT;

CREATE TABLE exam (
    id TEXT PRIMARY KEY,
    kb_id TEXT NOT NULL REFERENCES kb(id),
    title TEXT NOT NULL,
    owner_id TEXT NOT NULL REFERENCES app_user(id),
    config_json TEXT NOT NULL DEFAULT '{}',
    include_explanation INTEGER NOT NULL DEFAULT 1,
    skill_id TEXT,
    skill_version TEXT,
    skill_source TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX exam_owner ON exam(owner_id, kb_id, created_at);

CREATE TABLE exam_source (
    exam_id TEXT NOT NULL REFERENCES exam(id) ON DELETE CASCADE,
    kb_id TEXT NOT NULL REFERENCES kb(id),
    PRIMARY KEY (exam_id, kb_id)
);
CREATE INDEX exam_source_kb ON exam_source(kb_id);

CREATE TABLE exam_question (
    exam_id TEXT NOT NULL REFERENCES exam(id) ON DELETE CASCADE,
    question_id TEXT NOT NULL REFERENCES question(id),
    seq INTEGER NOT NULL,
    score REAL NOT NULL DEFAULT 1,
    snapshot_json TEXT NOT NULL,
    PRIMARY KEY (exam_id, question_id)
);

CREATE TABLE attempt (
    id TEXT PRIMARY KEY,
    exam_id TEXT NOT NULL REFERENCES exam(id) ON DELETE CASCADE,
    owner_id TEXT NOT NULL REFERENCES app_user(id),
    status TEXT NOT NULL DEFAULT 'in_progress'
        CHECK (status IN ('in_progress', 'submitted')),
    snapshot_json TEXT NOT NULL DEFAULT '[]',
    started_at TEXT NOT NULL,
    submitted_at TEXT,
    finished_at TEXT,
    score REAL,
    max_score REAL,
    duration_s INTEGER,
    updated_at TEXT NOT NULL
);
CREATE INDEX attempt_owner ON attempt(owner_id, exam_id, started_at);

CREATE TABLE attempt_answer (
    id TEXT PRIMARY KEY,
    attempt_id TEXT NOT NULL REFERENCES attempt(id) ON DELETE CASCADE,
    question_id TEXT NOT NULL,
    user_answer TEXT,
    is_correct INTEGER,
    score REAL,
    llm_comment TEXT,
    grading_status TEXT NOT NULL DEFAULT 'graded',
    grading_error TEXT,
    rubric_result_json TEXT,
    snapshot_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (attempt_id, question_id)
);
CREATE INDEX attempt_answer_attempt ON attempt_answer(attempt_id, question_id);

CREATE TABLE wrong_book (
    id TEXT PRIMARY KEY,
    kb_id TEXT NOT NULL REFERENCES kb(id),
    question_id TEXT NOT NULL,
    owner_id TEXT NOT NULL REFERENCES app_user(id),
    wrong_count INTEGER NOT NULL DEFAULT 1,
    consecutive_correct INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'mastered', 'removed')),
    last_wrong_at TEXT,
    updated_at TEXT NOT NULL,
    kb_ids TEXT,
    last_attempt_id TEXT,
    UNIQUE (owner_id, kb_id, question_id)
);
CREATE INDEX wrong_book_kb_status ON wrong_book(kb_id, status);

PRAGMA user_version=15;
COMMIT;
