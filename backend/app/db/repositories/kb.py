import sqlite3


async def read(conn, uid=None):
    sql = "SELECT * FROM kb WHERE "
    clause, args = ("deleted_at IS NULL ORDER BY rowid", ()) if uid is None else ("id=?", (uid,))
    async with conn.execute(sql + clause, args) as cursor:
        cursor.row_factory = sqlite3.Row
        return [dict(row) for row in await cursor.fetchall()]


async def insert(conn, record):
    await conn.execute(
        """INSERT INTO kb (id,name,description,embedding_model,provider_version,dimension,
                           chunk_size,chunk_overlap,created_at,updated_at)
           VALUES (:id,:name,:description,:embedding_model,:provider_version,:dimension,
                   :chunk_size,:overlap,:stamp,:stamp)""",
        record,
    )


async def edit(conn, uid, name, description, pending, stamp):
    await conn.execute(
        """UPDATE kb SET name=?,description=?,pending_size=?,pending_overlap=?,updated_at=?
           WHERE id=? AND deleted_at IS NULL""",
        (name, description, *pending, stamp, uid),
    )


async def remove(conn, uid, stamp):
    await conn.execute(
        "UPDATE kb SET deleted_at=?,updated_at=? WHERE id=? AND deleted_at IS NULL",
        (stamp, stamp, uid),
    )
