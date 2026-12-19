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


async def seed():
    from app.core.logging import start_log
    from app.services.auth import Actor
    from app.services.onboarding import Onboarding
    from app.services.settings import Settings

    data = data_directory()
    db = await Database.open(data)
    try:
        logger = await asyncio.to_thread(start_log, data)
        try:
            settings = Settings(db, (data / ".secret").read_bytes(), logger)
            await settings.load()
            rows = await db.conn.execute_fetchall(
                "SELECT id, username, role FROM app_user WHERE role='admin' AND enabled=1"
            )
            if len(rows) != 1:
                raise CliError("需要恰好一个管理员")
            actor = Actor(*rows[0])
            await Onboarding(data, settings).import_sample(actor, extended=True)
            from app.services.paths import ensure_sample_path

            await ensure_sample_path(db, settings, actor)
        finally:
            for handler in logger.handlers[:]:
                logger.removeHandler(handler)
                handler.close()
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
    commands.add_parser("seed")
    args = parser.parse_args(argv)
    try:
        if args.command == "seed":
            asyncio.run(seed())
            return 0
        password = read_password()
        runner = init_admin if args.command == "init-admin" else reset_admin_password
        asyncio.run(runner(password))
    except (PasswordRejected, CliError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
