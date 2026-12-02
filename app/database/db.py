"""Async SQLite access.

A single aiosqlite connection is shared by the whole application. Every operation runs
under one asyncio lock, so concurrent download jobs and handlers never interleave
statements inside each other's transactions. Statements are tiny, so contention is
negligible for a single-owner bot.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import aiosqlite

from app.database.schema import MIGRATIONS

log = logging.getLogger(__name__)
Params = Sequence[Any] | dict[str, Any]


class Tx:
    """Operations bound to an open transaction (no locking — the caller holds it)."""

    def __init__(self, conn: aiosqlite.Connection) -> None:
        self._conn = conn

    async def fetchone(self, sql: str, params: Params = ()) -> sqlite3.Row | None:
        async with self._conn.execute(sql, params) as cur:
            return await cur.fetchone()

    async def fetchall(self, sql: str, params: Params = ()) -> list[sqlite3.Row]:
        async with self._conn.execute(sql, params) as cur:
            return list(await cur.fetchall())

    async def execute(self, sql: str, params: Params = ()) -> aiosqlite.Cursor:
        cur = await self._conn.execute(sql, params)
        await cur.close()
        return cur


class Database:
    def __init__(self, conn: aiosqlite.Connection, path: Path | str) -> None:
        self._conn = conn
        self._lock = asyncio.Lock()
        self.path = path

    @classmethod
    async def open(cls, path: Path | str) -> Database:
        conn = await aiosqlite.connect(str(path), isolation_level=None)
        conn.row_factory = sqlite3.Row
        await conn.execute("PRAGMA foreign_keys = ON")
        await conn.execute("PRAGMA busy_timeout = 5000")
        if str(path) != ":memory:":
            await conn.execute("PRAGMA journal_mode = WAL")
            await conn.execute("PRAGMA synchronous = NORMAL")
        db = cls(conn, path)
        await db.migrate()
        return db

    async def close(self) -> None:
        async with self._lock:
            await self._conn.close()

    async def migrate(self) -> int:
        async with self._lock:
            async with self._conn.execute("PRAGMA user_version") as cur:
                row = await cur.fetchone()
            current = int(row[0]) if row else 0
            if current > len(MIGRATIONS):
                raise RuntimeError(
                    f"Database schema version {current} is newer than this RepostKit build "
                    f"supports ({len(MIGRATIONS)}). Update RepostKit."
                )
            for version in range(current + 1, len(MIGRATIONS) + 1):
                log.info("Applying database migration %d", version)
                script = MIGRATIONS[version - 1]
                await self._conn.executescript(
                    f"BEGIN;\n{script}\nPRAGMA user_version = {version};\nCOMMIT;"
                )
            return len(MIGRATIONS)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Tx]:
        async with self._lock:
            await self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield Tx(self._conn)
            except BaseException:
                await self._conn.execute("ROLLBACK")
                raise
            else:
                await self._conn.execute("COMMIT")

    async def fetchone(self, sql: str, params: Params = ()) -> sqlite3.Row | None:
        async with self._lock:
            return await Tx(self._conn).fetchone(sql, params)

    async def fetchall(self, sql: str, params: Params = ()) -> list[sqlite3.Row]:
        async with self._lock:
            return await Tx(self._conn).fetchall(sql, params)

    async def execute(self, sql: str, params: Params = ()) -> aiosqlite.Cursor:
        """Run a single write statement in autocommit mode."""
        async with self._lock:
            return await Tx(self._conn).execute(sql, params)

    async def scalar(self, sql: str, params: Params = ()) -> Any:
        row = await self.fetchone(sql, params)
        return row[0] if row else None

    async def change_counter(self) -> int:
        """Rows changed through this (the only) connection since it opened.

        A cheap global revision number: the Mini App polls it to know when to refresh.
        """
        return int(await self.scalar("SELECT total_changes()") or 0)

    async def quick_check(self) -> str:
        return str(await self.scalar("PRAGMA quick_check"))
