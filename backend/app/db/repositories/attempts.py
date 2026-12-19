import json
import sqlite3
from uuid import uuid4


async def fetchall(conn, sql, args=()):
    async with conn.execute(sql, args) as cursor:
        cursor.row_factory = sqlite3.Row
        return [dict(row) for row in await cursor.fetchall()]


async def load_attempt(conn, attempt_id):
    rows = await fetchall(conn, "SELECT * FROM attempt WHERE id=?", (attempt_id,))
    return rows[0] if rows else None


async def load_answers(conn, attempt_id):
    rows = await fetchall(
        conn, "SELECT * FROM attempt_answer WHERE attempt_id=? ORDER BY question_id", (attempt_id,)
    )
    return {row["question_id"]: row for row in rows}


async def register_wrong(conn, owner_id, snapshot, attempt_id, stamp):
    kb_id = snapshot.get("kb_id")
    kb_ids = json.dumps(snapshot.get("kb_ids") or [kb_id], ensure_ascii=False)
    question_id = snapshot["question_id"]
    await conn.execute(
        """INSERT INTO wrong_book
           (id, kb_id, question_id, owner_id, wrong_count, consecutive_correct, status,
            last_wrong_at, updated_at, kb_ids, last_attempt_id)
           VALUES (?,?,?,?,1,0,'active',?,?,?,?)
           ON CONFLICT(owner_id, kb_id, question_id) DO UPDATE SET
             wrong_count=wrong_book.wrong_count+1,
             consecutive_correct=0,
             status='active',
             mastered_at=NULL,
             last_wrong_at=excluded.last_wrong_at,
             updated_at=excluded.updated_at,
             kb_ids=excluded.kb_ids,
             last_attempt_id=excluded.last_attempt_id""",
        (uuid4().hex, kb_id, question_id, owner_id, stamp, stamp, kb_ids, attempt_id),
    )


async def register_correct(conn, owner_id, question_id, attempt_id, threshold, stamp):
    rows = await fetchall(
        conn,
        "SELECT id, status, consecutive_correct FROM wrong_book WHERE owner_id=? AND question_id=?",
        (owner_id, question_id),
    )
    for row in rows:
        if row["status"] == "removed":
            continue
        cursor = await conn.execute(
            """INSERT OR IGNORE INTO wrong_book_review
               (id, wrong_book_id, attempt_id, question_id, created_at)
               VALUES (?,?,?,?,?)""",
            (uuid4().hex, row["id"], attempt_id, question_id, stamp),
        )
        if cursor.rowcount == 0:
            continue
        count = int(row["consecutive_correct"] or 0) + 1
        if row["status"] == "mastered" or count >= threshold:
            await conn.execute(
                """UPDATE wrong_book SET consecutive_correct=?, status='mastered',
                   mastered_at=COALESCE(mastered_at, ?), updated_at=? WHERE id=?""",
                (count, stamp, stamp, row["id"]),
            )
        else:
            await conn.execute(
                "UPDATE wrong_book SET consecutive_correct=?, updated_at=? WHERE id=?",
                (count, stamp, row["id"]),
            )


async def recompute_attempt_score(conn, attempt_id):
    rows = await conn.execute_fetchall(
        "SELECT COALESCE(SUM(score), 0) FROM attempt_answer WHERE attempt_id=? AND score IS NOT NULL",
        (attempt_id,),
    )
    score = float(rows[0][0] or 0)
    await conn.execute("UPDATE attempt SET score=? WHERE id=?", (score, attempt_id))
    return score
