"""
tbot.db – SQLite persistence layer with WAL mode, schema management,
and a safe read-only SQL query interface.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from tbot.config import DB_PATH

logger = logging.getLogger(__name__)

# ── Schema DDL ───────────────────────────────────────────────────────────────

_SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

-- Upstox NSE instrument master
CREATE TABLE IF NOT EXISTS instruments (
    instrument_key  TEXT PRIMARY KEY,
    exchange        TEXT,
    segment         TEXT,
    tradingsymbol   TEXT,
    name            TEXT,
    isin            TEXT,
    instrument_type TEXT,
    lot_size        INTEGER,
    tick_size        REAL,
    expiry          TEXT,
    strike_price    REAL,
    option_type     TEXT,
    raw_json        TEXT,
    updated_at      TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_instruments_symbol ON instruments(tradingsymbol);
CREATE INDEX IF NOT EXISTS idx_instruments_isin ON instruments(isin);
CREATE INDEX IF NOT EXISTS idx_instruments_segment ON instruments(segment);
CREATE INDEX IF NOT EXISTS idx_instruments_name ON instruments(name);

-- OHLCV bars from Yahoo Finance
CREATE TABLE IF NOT EXISTS ohlcv_bars (
    symbol      TEXT NOT NULL,
    interval    TEXT NOT NULL,
    timestamp   TEXT NOT NULL,
    open        REAL,
    high        REAL,
    low         REAL,
    close       REAL,
    volume      INTEGER,
    fetched_at  TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (symbol, interval, timestamp)
);
CREATE INDEX IF NOT EXISTS idx_ohlcv_symbol ON ohlcv_bars(symbol);
CREATE INDEX IF NOT EXISTS idx_ohlcv_ts ON ohlcv_bars(timestamp);

-- RSS feed registry (populated from config at init)
CREATE TABLE IF NOT EXISTS rss_feeds (
    feed_id             TEXT PRIMARY KEY,
    name                TEXT,
    tier                INTEGER,
    feed_type           TEXT,
    url_template        TEXT,
    poll_interval_min   INTEGER DEFAULT 60,
    last_etag           TEXT,
    last_modified       TEXT,
    last_polled_at      TEXT,
    tags_json           TEXT
);

-- News items from RSS
CREATE TABLE IF NOT EXISTS news_items (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    feed_id         TEXT NOT NULL,
    guid            TEXT,
    title           TEXT,
    summary         TEXT,
    link            TEXT,
    published_at    TEXT,
    fetched_at      TEXT DEFAULT (datetime('now')),
    matched_symbols TEXT,
    UNIQUE(feed_id, guid)
);
CREATE INDEX IF NOT EXISTS idx_news_feed ON news_items(feed_id);
CREATE INDEX IF NOT EXISTS idx_news_published ON news_items(published_at);
CREATE INDEX IF NOT EXISTS idx_news_symbols ON news_items(matched_symbols);

-- Indicator snapshots
CREATE TABLE IF NOT EXISTS indicator_snapshots (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol                  TEXT NOT NULL,
    timeframe               TEXT,
    formula_outputs_json    TEXT,
    created_at              TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_snap_symbol ON indicator_snapshots(symbol);

-- Verdicts
CREATE TABLE IF NOT EXISTS verdicts (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol                  TEXT NOT NULL,
    timeframe               TEXT,
    verdict                 TEXT CHECK(verdict IN ('BUY', 'HOLD', 'SELL')),
    confidence              REAL,
    reasoning               TEXT,
    formula_outputs_json    TEXT,
    news_citations_json     TEXT,
    position_context        TEXT,
    created_at              TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_verdict_symbol ON verdicts(symbol);
CREATE INDEX IF NOT EXISTS idx_verdict_ts ON verdicts(created_at);

-- Verdict post-hoc outcome evaluations
CREATE TABLE IF NOT EXISTS verdict_evaluations (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    verdict_id          INTEGER NOT NULL UNIQUE REFERENCES verdicts(id) ON DELETE CASCADE,
    symbol              TEXT NOT NULL,
    verdict             TEXT NOT NULL CHECK(verdict IN ('BUY', 'HOLD', 'SELL')),
    confidence          REAL,
    position_context    TEXT,
    ref_date            TEXT,
    entry_price         REAL,
    t1_date             TEXT,
    t1_close            REAL,
    t1_return_pct       REAL,
    t1_excess_pct       REAL,
    latest_date         TEXT,
    latest_close        REAL,
    latest_return_pct   REAL,
    latest_excess_pct   REAL,
    max_gain_pct        REAL,
    max_drawdown_pct    REAL,
    stop_2atr           REAL,
    stop_hit            INTEGER DEFAULT 0,
    outcome_status      TEXT NOT NULL CHECK(outcome_status IN ('CORRECT', 'PARTIAL', 'WRONG', 'PENDING')),
    honest_score        REAL,
    brier_error         REAL,
    is_duplicate_run    INTEGER DEFAULT 0,
    diagnosis           TEXT,
    evaluated_at        TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_eval_symbol ON verdict_evaluations(symbol);
CREATE INDEX IF NOT EXISTS idx_eval_status ON verdict_evaluations(outcome_status);

-- Self-tuning & calibration audit runs
CREATE TABLE IF NOT EXISTS self_tuning_runs (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    run_label               TEXT NOT NULL,
    graded_total            INTEGER,
    unique_graded           INTEGER,
    buy_win_rate_pct        REAL,
    buy_mean_score          REAL,
    buy_mean_excess_pct     REAL,
    buy_brier               REAL,
    hold_accuracy_pct       REAL,
    hold_mean_score         REAL,
    hold_brier              REAL,
    overall_score           REAL,
    tuned_params_json       TEXT,
    lessons_json            TEXT,
    created_at              TEXT DEFAULT (datetime('now'))
);
"""

# ── Disallowed SQL tokens for read-only queries ──────────────────────────────
_MUTATING_KEYWORDS = {
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE",
    "REPLACE", "ATTACH", "DETACH", "REINDEX", "VACUUM", "PRAGMA",
}
MAX_READONLY_ROWS = 500


class Database:
    """Thread-safe SQLite wrapper (one connection per call via context manager)."""

    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or DB_PATH
        self._ensure_schema()
        self._seed_feeds()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    @contextmanager
    def connection(self):
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _ensure_schema(self):
        with self.connection() as conn:
            conn.executescript(_SCHEMA_SQL)
        logger.info("Database schema ensured at %s", self.db_path)

    def _seed_feeds(self):
        """Insert/update feed registry from config into rss_feeds table."""
        from tbot.config import FEED_REGISTRY
        with self.connection() as conn:
            for f in FEED_REGISTRY:
                conn.execute(
                    """INSERT INTO rss_feeds (feed_id, name, tier, feed_type, url_template, poll_interval_min, tags_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(feed_id) DO UPDATE SET
                           name=excluded.name, tier=excluded.tier, feed_type=excluded.feed_type,
                           url_template=excluded.url_template, poll_interval_min=excluded.poll_interval_min,
                           tags_json=excluded.tags_json""",
                    (f.feed_id, f.name, f.tier, f.feed_type, f.url_template,
                     f.poll_interval_min, json.dumps(f.tags)),
                )

    # ── Generic helpers ──────────────────────────────────────────────────

    def execute(self, sql: str, params: tuple = ()) -> list[dict]:
        with self.connection() as conn:
            cur = conn.execute(sql, params)
            if cur.description:
                return [dict(row) for row in cur.fetchall()]
            return []

    def execute_many(self, sql: str, params_list: list[tuple]):
        with self.connection() as conn:
            conn.executemany(sql, params_list)

    def upsert_instruments(self, records: list[dict]):
        """Bulk upsert instrument records."""
        sql = """
            INSERT INTO instruments
                (instrument_key, exchange, segment, tradingsymbol, name, isin,
                 instrument_type, lot_size, tick_size, expiry, strike_price,
                 option_type, raw_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(instrument_key) DO UPDATE SET
                exchange=excluded.exchange, segment=excluded.segment,
                tradingsymbol=excluded.tradingsymbol, name=excluded.name,
                isin=excluded.isin, instrument_type=excluded.instrument_type,
                lot_size=excluded.lot_size, tick_size=excluded.tick_size,
                expiry=excluded.expiry, strike_price=excluded.strike_price,
                option_type=excluded.option_type, raw_json=excluded.raw_json,
                updated_at=excluded.updated_at
        """
        params = [
            (
                r.get("instrument_key", ""),
                r.get("exchange", ""),
                r.get("segment", ""),
                r.get("trading_symbol") or r.get("tradingsymbol", ""),
                r.get("name", ""),
                r.get("isin", ""),
                r.get("instrument_type", ""),
                r.get("lot_size"),
                r.get("tick_size"),
                str(r["expiry"]) if r.get("expiry") is not None else "",
                r.get("strike_price"),
                r.get("option_type", ""),
                json.dumps(r),
            )
            for r in records
        ]
        with self.connection() as conn:
            conn.executemany(sql, params)
        logger.info("Upserted %d instrument records", len(records))

    def upsert_ohlcv(self, rows: list[dict]):
        """Bulk upsert OHLCV bar records."""
        sql = """
            INSERT INTO ohlcv_bars (symbol, interval, timestamp, open, high, low, close, volume, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(symbol, interval, timestamp) DO UPDATE SET
                open=excluded.open, high=excluded.high, low=excluded.low,
                close=excluded.close, volume=excluded.volume, fetched_at=excluded.fetched_at
        """
        params = [
            (r["symbol"], r["interval"], r["timestamp"],
             r["open"], r["high"], r["low"], r["close"], r["volume"])
            for r in rows
        ]
        with self.connection() as conn:
            conn.executemany(sql, params)
        logger.info("Upserted %d OHLCV bars", len(rows))

    def upsert_news(self, items: list[dict]):
        """Bulk upsert news items with deduplication on (feed_id, guid)."""
        sql = """
            INSERT INTO news_items (feed_id, guid, title, summary, link, published_at, matched_symbols)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(feed_id, guid) DO UPDATE SET
                title=excluded.title, summary=excluded.summary,
                link=excluded.link, published_at=excluded.published_at,
                matched_symbols=excluded.matched_symbols
        """
        params = [
            (i["feed_id"], i["guid"], i["title"], i.get("summary", ""),
             i["link"], i.get("published_at", ""), i.get("matched_symbols", ""))
            for i in items
        ]
        with self.connection() as conn:
            conn.executemany(sql, params)
        logger.info("Upserted %d news items", len(items))

    def save_indicator_snapshot(self, symbol: str, timeframe: str,
                               outputs: dict) -> int:
        with self.connection() as conn:
            cur = conn.execute(
                """INSERT INTO indicator_snapshots (symbol, timeframe, formula_outputs_json)
                   VALUES (?, ?, ?)""",
                (symbol, timeframe, json.dumps(outputs)),
            )
            return cur.lastrowid  # type: ignore[return-value]

    def save_verdict(self, symbol: str, timeframe: str, verdict: str,
                     confidence: float, reasoning: str,
                     formula_outputs: dict, news_citations: list,
                     position_context: str = "") -> int:
        with self.connection() as conn:
            cur = conn.execute(
                """INSERT INTO verdicts
                   (symbol, timeframe, verdict, confidence, reasoning,
                    formula_outputs_json, news_citations_json, position_context)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (symbol, timeframe, verdict, confidence, reasoning,
                 json.dumps(formula_outputs), json.dumps(news_citations),
                 position_context),
            )
            return cur.lastrowid  # type: ignore[return-value]

    def save_verdicts_batch(self, verdicts: list[dict]) -> list[int]:
        """Persist multiple verdicts in a single SQLite transaction."""
        sql = """
            INSERT INTO verdicts
               (symbol, timeframe, verdict, confidence, reasoning,
                formula_outputs_json, news_citations_json, position_context)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        row_ids: list[int] = []
        with self.connection() as conn:
            for v in verdicts:
                cur = conn.execute(
                    sql,
                    (
                        v["symbol"],
                        v["timeframe"],
                        v["verdict"],
                        v["confidence"],
                        v["reasoning"],
                        json.dumps(v["formula_outputs"]),
                        json.dumps(v["news_citations"]),
                        v.get("position_context", ""),
                    ),
                )
                row_ids.append(cur.lastrowid)  # type: ignore[arg-type]
        return row_ids

    def upsert_verdict_evaluations(self, rows: list[dict]) -> int:
        """Insert or update post-hoc verdict outcome evaluations."""
        sql = """
            INSERT INTO verdict_evaluations (
                verdict_id, symbol, verdict, confidence, position_context,
                ref_date, entry_price, t1_date, t1_close, t1_return_pct, t1_excess_pct,
                latest_date, latest_close, latest_return_pct, latest_excess_pct,
                max_gain_pct, max_drawdown_pct, stop_2atr, stop_hit,
                outcome_status, honest_score, brier_error, is_duplicate_run, diagnosis,
                evaluated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(verdict_id) DO UPDATE SET
                symbol=excluded.symbol, verdict=excluded.verdict, confidence=excluded.confidence,
                position_context=excluded.position_context, ref_date=excluded.ref_date,
                entry_price=excluded.entry_price, t1_date=excluded.t1_date, t1_close=excluded.t1_close,
                t1_return_pct=excluded.t1_return_pct, t1_excess_pct=excluded.t1_excess_pct,
                latest_date=excluded.latest_date, latest_close=excluded.latest_close,
                latest_return_pct=excluded.latest_return_pct, latest_excess_pct=excluded.latest_excess_pct,
                max_gain_pct=excluded.max_gain_pct, max_drawdown_pct=excluded.max_drawdown_pct,
                stop_2atr=excluded.stop_2atr, stop_hit=excluded.stop_hit,
                outcome_status=excluded.outcome_status, honest_score=excluded.honest_score,
                brier_error=excluded.brier_error, is_duplicate_run=excluded.is_duplicate_run,
                diagnosis=excluded.diagnosis, evaluated_at=datetime('now')
        """
        params = [
            (
                r["verdict_id"], r["symbol"], r["verdict"], r.get("confidence"), r.get("position_context", ""),
                r.get("ref_date"), r.get("entry_price"), r.get("t1_date"), r.get("t1_close"),
                r.get("t1_return_pct"), r.get("t1_excess_pct"), r.get("latest_date"), r.get("latest_close"),
                r.get("latest_return_pct"), r.get("latest_excess_pct"), r.get("max_gain_pct"), r.get("max_drawdown_pct"),
                r.get("stop_2atr"), int(bool(r.get("stop_hit", False))),
                r["outcome_status"], r.get("honest_score"), r.get("brier_error"),
                int(bool(r.get("is_duplicate_run", False))), r.get("diagnosis", ""),
            )
            for r in rows
        ]
        with self.connection() as conn:
            conn.executemany(sql, params)
        return len(params)

    def save_self_tuning_run(self, run: dict) -> int:
        """Persist an aggregate self-tuning audit and parameter calibration record."""
        sql = """
            INSERT INTO self_tuning_runs (
                run_label, graded_total, unique_graded,
                buy_win_rate_pct, buy_mean_score, buy_mean_excess_pct, buy_brier,
                hold_accuracy_pct, hold_mean_score, hold_brier, overall_score,
                tuned_params_json, lessons_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        with self.connection() as conn:
            cur = conn.execute(
                sql,
                (
                    run["run_label"], run["graded_total"], run["unique_graded"],
                    run["buy_win_rate_pct"], run["buy_mean_score"], run["buy_mean_excess_pct"], run["buy_brier"],
                    run["hold_accuracy_pct"], run["hold_mean_score"], run["hold_brier"], run["overall_score"],
                    json.dumps(run["tuned_params"]), json.dumps(run["lessons"]),
                ),
            )
            return cur.lastrowid  # type: ignore[return-value]

    # ── Safe read-only SQL ───────────────────────────────────────────────

    def run_readonly_sql(self, sql: str, limit: int = MAX_READONLY_ROWS) -> list[dict]:
        """Execute a SELECT / WITH query with row cap. Rejects mutations."""
        cleaned = sql.strip().rstrip(";").strip()
        if not cleaned:
            raise ValueError("Empty query")

        # Strip single-quoted string literals and SQL comments before token inspection
        no_strings = re.sub(r"'(?:''|[^'])*'", "''", cleaned)
        no_comments = re.sub(r"--[^\n]*|/\*.*?\*/", " ", no_strings, flags=re.DOTALL)
        if ";" in no_comments:
            raise ValueError("Multiple SQL statements are not allowed")

        words = re.findall(r"\b[A-Z_]+\b", no_comments.upper())
        if not words or words[0] not in ("SELECT", "WITH", "EXPLAIN"):
            first = words[0] if words else ""
            raise ValueError(
                f"Only SELECT / WITH / EXPLAIN queries allowed; got '{first}'"
            )
        for kw in _MUTATING_KEYWORDS:
            if kw in words:
                raise ValueError(f"Disallowed keyword: {kw}")

        # Enforce row limit
        if "LIMIT" not in words:
            cleaned = f"{cleaned} LIMIT {limit}"
        with self.connection() as conn:
            conn.execute("PRAGMA query_only = ON;")
            try:
                cur = conn.execute(cleaned)
                rows = cur.fetchmany(limit)
                return [dict(r) for r in rows]
            finally:
                conn.execute("PRAGMA query_only = OFF;")
