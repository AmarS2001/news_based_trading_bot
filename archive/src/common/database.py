from __future__ import annotations

from pathlib import Path

import aiosqlite


class Database:
    """Shared SQLite connection for the app.

    Create one instance in index.py and inject it into services that need it.
    This class keeps a single connection open for the lifetime of that instance.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._connection: aiosqlite.Connection | None = None

    @property
    def path(self) -> Path:
        return self._path

    @property
    def is_connected(self) -> bool:
        return self._connection is not None

    async def connect(self) -> aiosqlite.Connection:
        if self._connection is not None:
            return self._connection

        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = await aiosqlite.connect(self._path)
        self._connection.row_factory = aiosqlite.Row
        await self._connection.execute("PRAGMA journal_mode=WAL")
        await self._connection.execute("PRAGMA foreign_keys=ON")
        await self._connection.commit()
        return self._connection

    async def connection(self) -> aiosqlite.Connection:
        if self._connection is None:
            return await self.connect()
        return self._connection

    async def close(self) -> None:
        if self._connection is None:
            return

        await self._connection.close()
        self._connection = None

    async def stop(self) -> None:
        await self.close()
