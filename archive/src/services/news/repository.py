from __future__ import annotations

import json

from common.database import Database
from services.news.types import DedupedArticle, NewsFingerprint, WatchedSymbol

_SCHEMA = """
CREATE TABLE IF NOT EXISTS watched_symbols (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL UNIQUE,
    requested_by TEXT,
    channel_id TEXT,
    guild_id TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS news_articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    engine TEXT,
    published_at TEXT,
    thumbnail TEXT,
    url_hash TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    minhash TEXT NOT NULL,
    scraped_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(symbol, url_hash),
    FOREIGN KEY (symbol) REFERENCES watched_symbols(symbol) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_news_articles_symbol_scraped
    ON news_articles(symbol, scraped_at DESC);
CREATE INDEX IF NOT EXISTS idx_news_articles_content_hash
    ON news_articles(symbol, content_hash);
"""


class NewsRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def init_schema(self) -> None:
        conn = await self._db.connection()
        await conn.executescript(_SCHEMA)
        await conn.commit()

    async def upsert_watched_symbol(
        self,
        symbol: str,
        *,
        requested_by: str | None = None,
        channel_id: str | None = None,
        guild_id: str | None = None,
    ) -> WatchedSymbol:
        normalized = symbol.strip().upper()
        conn = await self._db.connection()
        await conn.execute(
            """
            INSERT INTO watched_symbols (
                symbol, requested_by, channel_id, guild_id, is_active
            )
            VALUES (?, ?, ?, ?, 1)
            ON CONFLICT(symbol) DO UPDATE SET
                requested_by = excluded.requested_by,
                channel_id = excluded.channel_id,
                guild_id = excluded.guild_id,
                is_active = 1
            """,
            (normalized, requested_by, channel_id, guild_id),
        )
        await conn.commit()
        cursor = await conn.execute(
            "SELECT * FROM watched_symbols WHERE symbol = ?",
            (normalized,),
        )
        row = await cursor.fetchone()
        if row is None:
            raise RuntimeError(f"Failed to load watched symbol: {normalized}")
        return self._row_to_watched(row)

    async def list_active_symbols(self) -> list[str]:
        conn = await self._db.connection()
        cursor = await conn.execute(
            "SELECT symbol FROM watched_symbols WHERE is_active = 1 ORDER BY symbol"
        )
        rows = await cursor.fetchall()
        return [str(row["symbol"]) for row in rows]

    async def load_fingerprints(
        self,
        symbol: str,
        *,
        lookback_days: int = 30,
    ) -> list[NewsFingerprint]:
        conn = await self._db.connection()
        cursor = await conn.execute(
            """
            SELECT url_hash, content_hash, minhash, title
            FROM news_articles
            WHERE symbol = ?
              AND scraped_at >= datetime('now', ?)
            ORDER BY scraped_at DESC
            """,
            (symbol.strip().upper(), f"-{lookback_days} days"),
        )
        rows = await cursor.fetchall()
        return [self._row_to_fingerprint(row) for row in rows]

    async def insert_articles(
        self,
        symbol: str,
        articles: list[DedupedArticle],
    ) -> int:
        if not articles:
            return 0

        normalized = symbol.strip().upper()
        conn = await self._db.connection()
        inserted = 0
        for item in articles:
            article = item.article
            fp = item.fingerprint
            cursor = await conn.execute(
                """
                INSERT OR IGNORE INTO news_articles (
                    symbol, title, url, content, engine, published_at, thumbnail,
                    url_hash, content_hash, minhash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    normalized,
                    article.title,
                    article.url,
                    article.content,
                    article.engine,
                    article.published_at,
                    article.thumbnail,
                    fp.url_hash,
                    fp.content_hash,
                    json.dumps(list(fp.minhash)),
                ),
            )
            inserted += cursor.rowcount
        await conn.commit()
        return inserted

    @staticmethod
    def _row_to_watched(row: object) -> WatchedSymbol:
        data = dict(row)  # type: ignore[arg-type]
        return WatchedSymbol(
            symbol=data["symbol"],
            requested_by=data.get("requested_by"),
            channel_id=data.get("channel_id"),
            guild_id=data.get("guild_id"),
            is_active=bool(data["is_active"]),
            created_at=data.get("created_at"),
        )

    @staticmethod
    def _row_to_fingerprint(row: object) -> NewsFingerprint:
        data = dict(row)  # type: ignore[arg-type]
        minhash_raw = json.loads(data["minhash"])
        return NewsFingerprint(
            url_hash=data["url_hash"],
            content_hash=data["content_hash"],
            minhash=tuple(int(value) for value in minhash_raw),
            normalized_title=data.get("title") or "",
        )
