"""Immutable runtime settings. Provider requests never hold the database write lock."""

import asyncio
import json
from typing import Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cryptography.fernet import Fernet
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from app.core import timezone
from app.db.repositories import kb
from app.services.model_clients import probe

SERVICES = ("llm", "embedding", "rerank", "tavily")


class Options(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", strict=True, allow_inf_nan=False, str_strip_whitespace=True
    )


class Credential(Options):
    api_key: SecretStr | None = None
    last_test_at: str | None = None

    @field_validator("api_key")
    @classmethod
    def safe_key(cls, key):
        if key is not None:
            raw = key.get_secret_value()
            if (
                not raw
                or len(raw) > 4096
                or "*" in raw
                or not all(33 <= ord(c) <= 126 for c in raw)
            ):
                raise ValueError("请填写有效密钥")
        return key


class Model(Credential):
    base_url: str = Field(default="", max_length=2048)
    model: str = Field(default="", max_length=256)

    @field_validator("base_url")
    @classmethod
    def safe_url(cls, value):
        if not value:
            return ""
        try:
            parsed = urlsplit(value)
            port = parsed.port
        except ValueError:
            raise ValueError("服务地址或端口无效") from None
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or port == 0
            or any(c in value for c in "?#\\")
            or any(c.isspace() or ord(c) < 32 for c in value)
        ):
            raise ValueError("需要无凭证、无查询参数的 HTTP(S) 地址")
        return value.rstrip("/")

    @model_validator(mode="after")
    def complete(self):
        if (self.model or self.base_url or self.api_key) and not (self.model and self.base_url):
            raise ValueError("请填写 Base URL 和模型名称")
        return self


class LLM(Model):
    temperature: float = Field(default=0.3, ge=0, le=2)
    max_tokens: int = Field(default=2048, ge=1)
    timeout: int = Field(default=60, ge=1, le=600)
    enable_thinking: bool = False


class Embedding(Model):
    batch_size: int = Field(default=32, ge=1)
    dimension: int | None = None

    def fingerprint(self):
        return self.base_url, self.model, self.dimension


class Rerank(Model):
    top_n: int = Field(default=6, ge=1)


class Tavily(Credential):
    max_results: int = Field(default=5, ge=1, le=20)
    search_depth: Literal["basic", "advanced"] = "basic"


class Retrieval(Options):
    threshold: float = Field(default=0.30, ge=0.10, le=0.90)
    chunk_size: int = Field(default=1000, gt=0)
    overlap: int = Field(default=120, ge=0)
    rrf_k: int = Field(default=60, gt=0)
    bm25: bool = True
    vector_only: bool = False

    @model_validator(mode="after")
    def validate_chunk(self):
        if self.chunk_size <= self.overlap:
            raise ValueError("切块长度必须大于重叠长度")
        return self


class System(Options):
    timezone: str = "Asia/Shanghai"
    language: Literal["zh-CN", "en-US"] = "zh-CN"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    upload_limit_mb: int = Field(default=100, gt=0)
    suggest_tags: bool = False
    mastery_threshold: int = Field(default=2, ge=1, le=10)

    @field_validator("timezone")
    @classmethod
    def valid_zone(cls, name):
        try:
            ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError, OSError, UnicodeError):
            raise ValueError("请输入有效的 IANA 时区") from None
        return name


class Snapshot(Options):
    llm: LLM = LLM()
    embedding: Embedding = Embedding()
    rerank: Rerank = Rerank()
    tavily: Tavily = Tavily()
    retrieval: Retrieval = Retrieval()
    system: System = System()


class InvalidSettings(Exception):
    pass


class ConfirmationRequired(Exception):
    pass


def patch_item(old, patch):
    if not isinstance(patch, dict) or {"dimension", "last_test_at"} & patch.keys():
        raise InvalidSettings("检测时间与向量维度由自检生成")
    updated = type(old).model_validate({**old.model_dump(), **patch})
    if isinstance(old, Credential) and old != updated:
        if (
            isinstance(old, Model)
            and old.api_key
            and "api_key" not in patch
            and old.base_url != updated.base_url
        ):
            raise InvalidSettings("地址已改变，请重新填写或清除密钥")
        clear = {"last_test_at": None}
        if isinstance(old, Embedding) and (old.base_url, old.model) != (
            updated.base_url,
            updated.model,
        ):
            clear["dimension"] = None
        updated = updated.model_copy(update=clear)
    return updated


class Settings:
    def __init__(self, db, key, logger):
        self.db = db
        self.cipher = Fernet(key)
        self.logger = logger
        self.active = Snapshot()
        self.pinned = {}
        self.chunks = {}
        self.probes = {}
        self.lock = asyncio.Lock()
        self.transport = None

    def encode(self, item):
        data = item.model_dump()
        if item.api_key:
            data["api_key"] = self.cipher.encrypt(item.api_key.get_secret_value().encode()).decode()
        return data

    def decode(self, data):
        if data["api_key"]:
            data["api_key"] = self.cipher.decrypt(data["api_key"].encode()).decode()
        return data

    async def load(self):
        rows = await self.db.conn.execute_fetchall(
            "SELECT value_json FROM setting WHERE key='settings'"
        )
        if rows:
            data = json.loads(rows[0][0])
            for name in SERVICES:
                self.decode(data[name])
            self.active = Snapshot.model_validate(data)
        for uid, value in await self.db.conn.execute_fetchall(
            "SELECT kb_id, active_json FROM pending_embedding"
        ):
            self.pinned[uid] = Embedding.model_validate(self.decode(json.loads(value)))
        for uid, size, overlap in await self.db.conn.execute_fetchall(
            "SELECT id,chunk_size,chunk_overlap FROM kb WHERE deleted_at IS NULL"
        ):
            self.chunks[uid] = (size, overlap)
        self.logger.setLevel(self.active.system.log_level)

    def get_model_snapshot(self, kb_id=None):
        if kb_id is None:
            return self.active
        size, overlap = self.chunks[kb_id]
        return self.active.model_copy(
            update={
                "embedding": self.pinned.get(kb_id, self.active.embedding),
                "retrieval": self.active.retrieval.model_copy(
                    update={"chunk_size": size, "overlap": overlap}
                ),
            }
        )

    async def public(self):
        data = self.active.model_dump()
        for name in SERVICES:
            key = data[name]["api_key"]
            if key:
                value = key.get_secret_value()
                data[name]["api_key"] = "sk-****" + (value[-4:] if len(value) > 4 else "")
        data["tavily"]["enabled"] = bool(self.active.tavily.api_key)
        data["rebuild_required"] = [
            row["name"]
            for row in await kb.read(self.db.conn)
            if row["id"] in self.pinned or row["pending_size"] is not None
        ]
        return data

    def export(self):
        zone = self.active.system.timezone
        fields = {
            "llm": {"model", "temperature", "max_tokens", "timeout", "enable_thinking"},
            "embedding": {"model", "batch_size", "dimension"},
            "rerank": {"model", "top_n"},
            "tavily": {"max_results", "search_depth"},
            "retrieval": {"threshold", "chunk_size", "overlap", "rrf_k", "bm25", "vector_only"},
            "system": {
                "timezone", "language", "log_level", "upload_limit_mb", "suggest_tags",
                "mastery_threshold",
            },
        }
        return {
            "title": f"学习搭子设置（{zone}）",
            "exported_at": timezone.to_local(timezone.now_utc(), zone).isoformat(),
            **self.active.model_dump(include=fields),
        }

    async def test(self, name, patch):
        if name not in SERVICES:
            raise InvalidSettings("服务类型无效")
        start = self.active
        item = patch_item(getattr(start, name), patch)
        if isinstance(item, Model) and not item.model:
            raise InvalidSettings("请先填写 Base URL 和模型名称")
        if not item.api_key:
            raise InvalidSettings("请先填写 API Key")
        result = await probe(name, item, self.transport)
        result["last_test_at"] = timezone.timestamp()
        async with self.lock:
            if getattr(start, name) != getattr(self.active, name):
                raise InvalidSettings("配置已更新，请重新测试")
            self.probes[name] = (item, result)
            checked = item.model_copy(update=result)
            if (
                isinstance(item, Embedding)
                and checked.fingerprint() != start.embedding.fingerprint()
            ):
                result = {
                    **result,
                    "rebuild_required": [row["name"] for row in await kb.read(self.db.conn)],
                }
            # A preview never changes a saved credential or switches a live index.
            if item == getattr(start, name) and not result.get("rebuild_required"):
                await self._save({name: {}})
        return result

    async def save(self, patch):
        async with self.lock:
            await self._save(patch)
            return await self.public()

    async def _save(self, patch):
        confirm = patch.get("confirm_rebuild", False)
        if type(confirm) is not bool or set(patch) - set(Snapshot.model_fields) - {
            "confirm_rebuild"
        }:
            raise InvalidSettings("请检查配置字段")
        updates = {}
        for name, values in patch.items():
            if name == "confirm_rebuild":
                continue
            item = patch_item(getattr(self.active, name), values)
            if name in self.probes and item == self.probes[name][0]:
                item = item.model_copy(update=self.probes[name][1])
            updates[name] = item
        new = self.active.model_copy(update=updates)
        pinned = self.pinned.copy()
        changed = new.embedding.fingerprint() != self.active.embedding.fingerprint()
        if changed:
            rows = await kb.read(self.db.conn)
            libraries = [row["id"] for row in rows]
            if libraries and not confirm:
                raise ConfirmationRequired(
                    [row["name"] for row in rows], sum(row["doc_count"] for row in rows)
                )
            if libraries and not new.embedding.dimension:
                raise InvalidSettings("请先测试向量模型并确认向量维度")
            for uid in libraries:
                original = pinned.get(uid, self.active.embedding)
                if original.fingerprint() == new.embedding.fingerprint():
                    pinned.pop(uid, None)
                else:
                    pinned[uid] = original

        data = new.model_dump()
        for name in SERVICES:
            data[name] = self.encode(getattr(new, name))
        stamp = timezone.timestamp()

        async def persist(conn):
            await conn.execute(
                "INSERT OR REPLACE INTO setting VALUES ('settings',?,?)", (json.dumps(data), stamp)
            )
            if changed:
                for uid in libraries:
                    await conn.execute("UPDATE kb SET updated_at=? WHERE id=?", (stamp, uid))
                    if uid in pinned:
                        await conn.execute(
                            "INSERT OR REPLACE INTO pending_embedding VALUES (?,?,?)",
                            (uid, json.dumps(self.encode(pinned[uid])), stamp),
                        )
                    else:
                        await conn.execute("DELETE FROM pending_embedding WHERE kb_id=?", (uid,))

        await self.db.write(persist)
        self.active, self.pinned = new, pinned
        self.logger.setLevel(new.system.log_level)
        for name in updates:
            self.probes.pop(name, None)
