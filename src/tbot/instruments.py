"""
tbot.instruments – Download, parse, and search the Upstox NSE instrument master.

Provides helpers to:
  • sync the full instrument dump into the local SQLite DB,
  • search / look up instruments by symbol, name, or ISIN,
  • resolve watchlist names (nifty50 / niftynext50 / niftymidcap150 / niftysmallcap250 / nifty500) to instrument rows,
  • map NSE trading symbols to Yahoo Finance tickers.
"""
from __future__ import annotations

import gzip
import json
import logging
from collections import Counter
from typing import Any

import httpx

from tbot.config import (
    HTTP_TIMEOUT,
    NIFTY_50_SYMBOLS,
    NIFTY_MIDCAP_150_SYMBOLS,
    NIFTY_NEXT_50_SYMBOLS,
    NIFTY_SMALLCAP_250_SYMBOLS,
    UPSTOX_NSE_URL,
    USER_AGENT,
)
from tbot.db import Database

logger = logging.getLogger(__name__)

_BATCH_SIZE = 5_000


# ── 1. Sync ──────────────────────────────────────────────────────────────────

async def sync_nse_instruments(db: Database) -> dict:
    """Download the Upstox NSE instrument master and upsert into the DB.

    The file at :data:`UPSTOX_NSE_URL` is a gzipped JSON array of instrument
    objects.  Records are upserted in batches of 5 000 via
    :meth:`Database.upsert_instruments`.

    Returns
    -------
    dict
        ``{"total_downloaded": N, "upserted": N, "segments": {"NSE_EQ": N, …}}``
    """
    logger.info("Downloading NSE instrument master from %s", UPSTOX_NSE_URL)

    async with httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT},
        timeout=HTTP_TIMEOUT,
        follow_redirects=True,
    ) as client:
        resp = await client.get(UPSTOX_NSE_URL)
        resp.raise_for_status()

    raw_bytes: bytes = resp.content
    logger.info("Downloaded %d bytes (compressed)", len(raw_bytes))

    # Decompress and parse
    decompressed = gzip.decompress(raw_bytes)
    instruments: list[dict[str, Any]] = json.loads(decompressed)
    total = len(instruments)
    logger.info("Parsed %d instruments from JSON", total)

    # Count by segment for the summary
    segment_counts: Counter[str] = Counter()
    for rec in instruments:
        segment_counts[rec.get("segment", "UNKNOWN")] += 1

    # Upsert in batches
    upserted = 0
    for start in range(0, total, _BATCH_SIZE):
        batch = instruments[start : start + _BATCH_SIZE]
        db.upsert_instruments(batch)
        upserted += len(batch)
        logger.debug(
            "Upserted batch %d–%d (%d/%d)",
            start,
            start + len(batch) - 1,
            upserted,
            total,
        )

    summary = {
        "total_downloaded": total,
        "upserted": upserted,
        "segments": dict(segment_counts),
    }
    logger.info("Instrument sync complete: %s", summary)
    return summary


# ── 2. Search ────────────────────────────────────────────────────────────────

def search_instruments(
    db: Database,
    query: str,
    segment: str | None = "NSE_EQ",
    limit: int = 20,
) -> list[dict]:
    """Fuzzy-search instruments by tradingsymbol, name, or ISIN.

    Parameters
    ----------
    db:
        Database handle.
    query:
        Free-text search string (matched with SQL ``LIKE '%query%'``).
    segment:
        If provided, restrict results to this segment (e.g. ``"NSE_EQ"``).
        Pass ``None`` to search across all segments.
    limit:
        Maximum number of results to return.

    Returns
    -------
    list[dict]
        Each dict contains ``instrument_key``, ``tradingsymbol``, ``name``,
        ``isin``, ``segment``, ``instrument_type``, ``lot_size``,
        ``tick_size``, and a computed ``yahoo_ticker`` field for
        ``NSE_EQ`` instruments.
    """
    like_pattern = f"%{query}%"

    if segment is not None:
        sql = """
            SELECT instrument_key, tradingsymbol, name, isin,
                   segment, instrument_type, lot_size, tick_size
            FROM instruments
            WHERE (tradingsymbol LIKE ? OR name LIKE ? OR isin LIKE ?)
              AND segment = ?
            ORDER BY tradingsymbol
            LIMIT ?
        """
        params: tuple = (like_pattern, like_pattern, like_pattern, segment, limit)
    else:
        sql = """
            SELECT instrument_key, tradingsymbol, name, isin,
                   segment, instrument_type, lot_size, tick_size
            FROM instruments
            WHERE tradingsymbol LIKE ? OR name LIKE ? OR isin LIKE ?
            ORDER BY tradingsymbol
            LIMIT ?
        """
        params = (like_pattern, like_pattern, like_pattern, limit)

    rows = db.execute(sql, params)

    # Attach yahoo_ticker for equity instruments
    for row in rows:
        if row.get("segment") == "NSE_EQ":
            row["yahoo_ticker"] = row["tradingsymbol"] + ".NS"
        else:
            row["yahoo_ticker"] = None

    logger.debug("search_instruments(query=%r, segment=%r) → %d hits", query, segment, len(rows))
    return rows


# ── 3. Lookup ────────────────────────────────────────────────────────────────

def lookup_instrument(db: Database, symbol: str) -> dict | None:
    """Look up a single NSE_EQ instrument by exact trading symbol (case-insensitive).

    Parameters
    ----------
    db:
        Database handle.
    symbol:
        NSE trading symbol, e.g. ``"RELIANCE"``.

    Returns
    -------
    dict | None
        Instrument dict with all stored fields plus ``yahoo_ticker``,
        or ``None`` if not found.
    """
    sql = """
        SELECT instrument_key, tradingsymbol, name, isin,
               segment, instrument_type, lot_size, tick_size,
               exchange, expiry, strike_price, option_type
        FROM instruments
        WHERE UPPER(tradingsymbol) = UPPER(?)
          AND segment = 'NSE_EQ'
        LIMIT 1
    """
    rows = db.execute(sql, (symbol,))
    if not rows:
        logger.debug("lookup_instrument(%r) → not found", symbol)
        return None

    row = rows[0]
    row["yahoo_ticker"] = row["tradingsymbol"] + ".NS"
    logger.debug("lookup_instrument(%r) → %s", symbol, row["instrument_key"])
    return row


# ── 4. Watchlist ─────────────────────────────────────────────────────────────

def _lookup_symbols_batch(db: Database, symbols: list[str]) -> dict[str, dict]:
    """Fetch multiple NSE_EQ instruments in a single SQLite query keyed by UPPER(tradingsymbol)."""
    cleaned = [s.strip().upper() for s in symbols if s and s.strip()]
    if not cleaned:
        return {}
    unique_syms = list(dict.fromkeys(cleaned))
    placeholders = ",".join("?" for _ in unique_syms)
    sql = f"""
        SELECT instrument_key, tradingsymbol, name, isin,
               segment, instrument_type, lot_size, tick_size,
               exchange, expiry, strike_price, option_type
        FROM instruments
        WHERE segment = 'NSE_EQ'
          AND UPPER(tradingsymbol) IN ({placeholders})
    """
    rows = db.execute(sql, tuple(unique_syms))
    by_sym: dict[str, dict] = {}
    for row in rows:
        row["yahoo_ticker"] = row["tradingsymbol"] + ".NS"
        by_sym.setdefault(row["tradingsymbol"].upper(), row)
    return by_sym


def get_watchlist(db: Database, watchlist: str = "nifty50") -> list[dict]:
    """Return instrument details for a predefined watchlist.

    Parameters
    ----------
    db:
        Database handle.
    watchlist:
        One of ``"nifty50"``, ``"niftynext50"``, ``"nifty100"``,
        ``"niftymidcap150"``, ``"niftylargemidcap250"`` (alias ``"nifty250"``),
        ``"niftysmallcap250"`` (alias ``"nextnifty250"``), ``"nifty500"``,
        or ``"all"`` (combines Nifty 500: Nifty 50 + Next 50 + Midcap 150 +
        Smallcap 250).

    Returns
    -------
    list[dict]
        Each dict has ``instrument_key``, ``tradingsymbol``, ``name``,
        ``isin``, ``instrument_type``, and ``yahoo_ticker``.  Symbols not yet
        synced into the DB are silently skipped.
    """
    wl = watchlist.lower().strip()
    if wl == "nifty50":
        raw_symbols = NIFTY_50_SYMBOLS
    elif wl == "niftynext50":
        raw_symbols = NIFTY_NEXT_50_SYMBOLS
    elif wl == "nifty100":
        raw_symbols = NIFTY_50_SYMBOLS + NIFTY_NEXT_50_SYMBOLS
    elif wl == "niftymidcap150":
        raw_symbols = NIFTY_MIDCAP_150_SYMBOLS
    elif wl in ("niftylargemidcap250", "nifty250"):
        raw_symbols = NIFTY_50_SYMBOLS + NIFTY_NEXT_50_SYMBOLS + NIFTY_MIDCAP_150_SYMBOLS
    elif wl in ("niftysmallcap250", "nextnifty250"):
        raw_symbols = NIFTY_SMALLCAP_250_SYMBOLS
    elif wl in ("nifty500", "all"):
        raw_symbols = (
            NIFTY_50_SYMBOLS
            + NIFTY_NEXT_50_SYMBOLS
            + NIFTY_MIDCAP_150_SYMBOLS
            + NIFTY_SMALLCAP_250_SYMBOLS
        )
    else:
        logger.warning("Unknown watchlist %r – defaulting to nifty50", watchlist)
        raw_symbols = NIFTY_50_SYMBOLS

    symbols = list(dict.fromkeys(raw_symbols))
    by_sym = _lookup_symbols_batch(db, symbols)
    results: list[dict] = []
    for sym in symbols:
        row = by_sym.get(sym.upper())
        if row is not None:
            results.append({
                "instrument_key": row["instrument_key"],
                "tradingsymbol": row["tradingsymbol"],
                "name": row["name"],
                "isin": row["isin"],
                "instrument_type": row["instrument_type"],
                "yahoo_ticker": row["yahoo_ticker"],
            })
        else:
            logger.debug("Watchlist symbol %r not found in DB – skipping", sym)

    logger.info("get_watchlist(%r) → %d / %d symbols resolved", watchlist, len(results), len(symbols))
    return results


# ── 5. Symbol → Yahoo ticker mapping ────────────────────────────────────────

def resolve_symbols_to_yahoo(
    db: Database,
    symbols: list[str],
) -> dict[str, str]:
    """Map a list of NSE trading symbols to Yahoo Finance tickers.

    Each symbol is looked up in the ``instruments`` table (``NSE_EQ``
    segment).  Symbols not found in the DB are silently omitted from the
    result.

    Parameters
    ----------
    db:
        Database handle.
    symbols:
        NSE trading symbols, e.g. ``["RELIANCE", "HDFCBANK"]``.

    Returns
    -------
    dict[str, str]
        Mapping like ``{"RELIANCE": "RELIANCE.NS", "HDFCBANK": "HDFCBANK.NS"}``.
    """
    by_sym = _lookup_symbols_batch(db, symbols)
    mapping: dict[str, str] = {}
    for sym in symbols:
        row = by_sym.get(sym.strip().upper())
        if row is not None:
            mapping[row["tradingsymbol"]] = row["yahoo_ticker"]
        else:
            logger.debug("resolve_symbols_to_yahoo: %r not in DB – skipped", sym)

    logger.info(
        "Resolved %d / %d symbols to Yahoo tickers",
        len(mapping),
        len(symbols),
    )
    return mapping
