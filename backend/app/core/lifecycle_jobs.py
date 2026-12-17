import asyncio
import sqlite3

from app.core.timezone import to_local
from app.services.documents import DocumentError


class LifecycleJobs:
    def __init__(self, state):
        self.state = state
        self.clock = state.clock
        self.stopping = False
        self.task = None

    def start(self):
        self.stopping = False
        self.task = asyncio.create_task(self._loop())

    async def stop(self):
        self.stopping = True
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None

    async def _loop(self):
        while not self.stopping:
            try:
                await asyncio.sleep(30)
                if self.stopping:
                    return
                await self.scan()
            except asyncio.CancelledError:
                raise
            except (OSError, RuntimeError, ValueError, sqlite3.Error, DocumentError):
                self.state.settings.logger.exception("清理任务失败")

    def zone(self):
        return self.state.settings.active.system.timezone

    def scan_slot(self, moment, zone):
        local = to_local(moment, zone)
        return local.hour == 3 and local.minute == 30

    async def acquire(self, name, holder):
        if name not in {"backup", "export"}:
            raise DocumentError(422, "无法占用清理锁")
        stamp = self.clock.stamp()

        async def job(conn):
            await conn.execute(
                "INSERT INTO lifecycle_lock (name, holder, acquired_at) VALUES (?,?,?)",
                (name, holder, stamp),
            )

        try:
            await self.state.db.write(job)
        except sqlite3.IntegrityError:
            raise DocumentError(409, "已有备份或导出正在进行") from None

    async def release(self, name):
        async def job(conn):
            await conn.execute("DELETE FROM lifecycle_lock WHERE name=?", (name,))

        await self.state.db.write(job)

    async def locked(self):
        rows = await self.state.db.conn.execute_fetchall("SELECT 1 FROM lifecycle_lock LIMIT 1")
        return bool(rows)

    async def scan(self, now=None):
        moment = now or self.clock.now()
        if now is None and not self.scan_slot(moment, self.zone()):
            return {"ran": False, "deferred": False}
        if await self.locked():
            return {"ran": False, "deferred": True}
        await self.state.recycle.purge_expired(moment)
        await self.state.recycle.retry_residue()
        await self.state.versions.auto_prune()
        await self.state.recycle.release_libraries(moment)
        return {"ran": True, "deferred": False}
