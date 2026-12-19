BEGIN IMMEDIATE;
ALTER TABLE question ADD COLUMN tags TEXT;
ALTER TABLE wrong_book ADD COLUMN mastered_at TEXT;

CREATE TABLE wrong_book_review (
    id TEXT PRIMARY KEY,
    wrong_book_id TEXT NOT NULL REFERENCES wrong_book(id) ON DELETE CASCADE,
    attempt_id TEXT NOT NULL,
    question_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (wrong_book_id, attempt_id)
);
CREATE INDEX wrong_book_review_book ON wrong_book_review(wrong_book_id, attempt_id);
CREATE INDEX wrong_book_order
    ON wrong_book(owner_id, status, wrong_count DESC, last_wrong_at ASC);
CREATE INDEX wrong_book_owner_kb ON wrong_book(owner_id, kb_id, status);

PRAGMA user_version=16;
COMMIT;
