"""Host commands that open the database directly and do not start the server."""

import argparse
import asyncio
import sys

from app.core.config import data_directory
from app.core.security import PasswordRejected, hash_password
from app.core.timezone import timestamp
from app.db.connection import Database


class CliError(Exception):
    pass


def read_password() -> str:
    if sys.stdin.isatty():
        import getpass

        return getpass.getpass("口令: ")
    return sys.stdin.readline().rstrip("\n")


async def _admin(conn):
    rows = await conn.execute_fetchall("SELECT id, password_hash FROM app_user WHERE role='admin'")
    if len(rows) != 1:
        raise CliError("需要恰好一个管理员")
    return rows[0]


async def init_admin(password: str):
    hashed = hash_password(password)
    db = await Database.open(data_directory())
    try:
        async def job(conn):
            admin_id, current = await _admin(conn)
            if current:
                raise CliError("管理员口令已设置，请使用 reset-admin-password")
            await conn.execute(
                "UPDATE app_user SET password_hash=? WHERE id=?", (hashed, admin_id)
            )

        await db.write(job)
    finally:
        await db.close()


async def reset_admin_password(password: str):
    hashed = hash_password(password)
    stamp = timestamp()
    db = await Database.open(data_directory())
    try:
        async def job(conn):
            admin_id, _current = await _admin(conn)
            await conn.execute(
                "UPDATE app_user SET password_hash=? WHERE id=?", (hashed, admin_id)
            )
            await conn.execute(
                """UPDATE auth_session SET revoked_at=?
                   WHERE user_id=? AND revoked_at IS NULL""",
                (stamp, admin_id),
            )

        await db.write(job)
    finally:
        await db.close()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-admin")
    commands.add_parser("reset-admin-password")
    args = parser.parse_args(argv)
    try:
        password = read_password()
        runner = init_admin if args.command == "init-admin" else reset_admin_password
        asyncio.run(runner(password))
    except (PasswordRejected, CliError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
