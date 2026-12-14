"""
tbot.yahoo_finance – Fetch OHLCV data from Yahoo Finance and store in SQLite.

Uses the ``yfinance`` library to download historical price bars and persists
them via :class:`tbot.db.Database`.  All timestamps are converted to IST
(Asia/Kolkata) before storage.
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timezone

import pandas as pd
import pytz
import yfinance as yf

from tbot.config import IST_TZ
from tbot.db import Database

logger = logging.getLogger(__name__)

# ── Intraday lookback limits (Yahoo Finance restrictions) ────────────────────
# Maps interval codes to the maximum number of calendar days Yahoo allows.
_INTRADAY_MAX_DAYS: dict[str, int] = {
    "1m": 7,
    "2m": 60,
    "5m": 60,
    "15m": 60,
    "30m": 60,
    "60m": 730,
    "1h": 730,
    "90m": 60,
}

_IST = pytz.timezone(IST_TZ)


# ── Helpers ──────────────────────────────────────────────────────────────────

def _validate_lookback(interval: str, period: str | None, start: str | None) -> None:
    """Warn if the requested range may exceed Yahoo's intraday lookback limit.

    Raises
    ------
    ValueError
        If the *start* date clearly exceeds the interval's max lookback.
    """
    max_days = _INTRADAY_MAX_DAYS.get(interval)
    if max_days is None:
        return  # daily / weekly / monthly – no practical limit

    if start is not None:
        start_dt = datetime.fromisoformat(start)
        if start_dt.tzinfo is None:
            start_dt = start_dt.replace(tzinfo=timezone.utc)
        delta = datetime.now(timezone.utc) - start_dt
        if delta.days > max_days:
            raise ValueError(
                f"Yahoo Finance limits {interval} data to the last "
                f"{max_days} days, but the requested start date is "
                f"{delta.days} days ago."
            )

    # Rough period-string check (e.g. "3mo" → ~90 days)
    if period is not None and start is None:
        _PERIOD_APPROX_DAYS = {
            "1d": 1, "5d": 5, "1mo": 30, "3mo": 90,
            "6mo": 180, "1y": 365, "2y": 730, "5y": 1825,
            "10y": 3650, "max": 99999, "ytd": 365,
        }
        approx = _PERIOD_APPROX_DAYS.get(period, 0)
        if approx > max_days:
            raise ValueError(
                f"Yahoo Finance limits {interval} data to the last "
                f"{max_days} days, but period '{period}' implies ~{approx} days."
            )


def _rows_from_df(df, symbol: str, interval: str) -> list[dict]:
    """Convert a yfinance DataFrame into a list of row dicts for upsert."""
    if df is None or df.empty:
        return []

    rows: list[dict] = []
    for ts, row in df.iterrows():
        # ts is typically a pandas Timestamp (tz-aware or naive)
        if hasattr(ts, "tz") and ts.tz is not None:
            ist_dt = ts.astimezone(_IST)
        else:
            # Treat naive timestamps as UTC, then convert
            ist_dt = ts.tz_localize("UTC").astimezone(_IST)

        iso_str = ist_dt.isoformat()

        close_val = float(row["Close"])
        if math.isnan(close_val):
            continue

        vol_raw = row["Volume"]
        vol_val = int(vol_raw) if pd.notna(vol_raw) else 0

        rows.append({
            "symbol": symbol,
            "interval": interval,
            "timestamp": iso_str,
            "open": float(row["Open"]) if pd.notna(row["Open"]) else close_val,
            "high": float(row["High"]) if pd.notna(row["High"]) else close_val,
            "low": float(row["Low"]) if pd.notna(row["Low"]) else close_val,
            "close": close_val,
            "volume": vol_val,
        })
    return rows


# ── Public API ───────────────────────────────────────────────────────────────

def fetch_ohlcv(
    db: Database,
    symbol: str,
    period: str = "1mo",
    interval: str = "1d",
    start: str | None = None,
    end: str | None = None,
) -> dict:
    """Fetch OHLCV bars from Yahoo Finance and persist them.

    Parameters
    ----------
    db : Database
        Database instance for storage.
    symbol : str
        Yahoo Finance ticker (e.g. ``"RELIANCE.NS"``, ``"^NSEI"``).
    period : str
        Look-back period when *start*/*end* are not given.
        One of ``"1d"``, ``"5d"``, ``"1mo"``, ``"3mo"``, ``"6mo"``,
        ``"1y"``, ``"2y"``, ``"5y"``, ``"10y"``, ``"max"``, ``"ytd"``.
    interval : str
        Bar interval (``"1m"``, ``"5m"``, ``"15m"``, ``"30m"``, ``"1h"``,
        ``"1d"``, ``"1wk"``, ``"1mo"``).
    start : str | None
        ISO-8601 start date (e.g. ``"2024-01-01"``).  Overrides *period*.
    end : str | None
        ISO-8601 end date.  Defaults to today.

    Returns
    -------
    dict
        Summary with keys ``symbol``, ``interval``, ``bars_fetched``,
        ``date_range``, and ``latest_close``.

    Raises
    ------
    ValueError
        If the requested lookback exceeds Yahoo's intraday limits.
    RuntimeError
        If yfinance returns no data at all.
    """
    _validate_lookback(interval, period if start is None else None, start)

    logger.info(
        "Fetching OHLCV: symbol=%s interval=%s period=%s start=%s end=%s",
        symbol, interval, period, start, end,
    )

    ticker = yf.Ticker(symbol)

    if start is not None:
        df = ticker.history(start=start, end=end, interval=interval, auto_adjust=True)
    else:
        df = ticker.history(period=period, interval=interval, auto_adjust=True)

    if df is None or df.empty:
        raise RuntimeError(
            f"No OHLCV data returned by Yahoo Finance for {symbol} "
            f"(period={period}, interval={interval}, start={start}, end={end})."
        )

    # Flatten multi-level columns if yfinance returns them
    if hasattr(df.columns, "nlevels") and df.columns.nlevels > 1:
        df.columns = df.columns.droplevel(1)

    rows = _rows_from_df(df, symbol, interval)

    if rows:
        db.upsert_ohlcv(rows)
        logger.info("Stored %d bars for %s (%s)", len(rows), symbol, interval)

    latest_close = rows[-1]["close"] if rows else 0.0
    date_start = rows[0]["timestamp"] if rows else ""
    date_end = rows[-1]["timestamp"] if rows else ""

    return {
        "symbol": symbol,
        "interval": interval,
        "bars_fetched": len(rows),
        "date_range": {"start": date_start, "end": date_end},
        "latest_close": latest_close,
    }


def _summarize_rows(symbol: str, interval: str, rows: list[dict]) -> dict:
    """Build a compact OHLCV fetch summary dict from normalized rows."""
    return {
        "symbol": symbol,
        "interval": interval,
        "bars_fetched": len(rows),
        "date_range": {
            "start": rows[0]["timestamp"] if rows else "",
            "end": rows[-1]["timestamp"] if rows else "",
        },
        "latest_close": rows[-1]["close"] if rows else 0.0,
    }


def fetch_multiple_ohlcv(
    db: Database,
    symbols: list[str],
    period: str = "1mo",
    interval: str = "1d",
) -> list[dict]:
    """Fetch OHLCV bars for multiple symbols concurrently via batch download.

    Uses ``yfinance.download(..., threads=True)`` to retrieve all tickers in
    parallel and persists all bars in a single bulk SQLite upsert. Falls back
    gracefully per symbol if an individual ticker fails or is missing.
    """
    if not symbols:
        return []

    _validate_lookback(interval, period, None)
    unique_syms = list(dict.fromkeys(symbols))

    try:
        df_all = yf.download(
            tickers=unique_syms,
            period=period,
            interval=interval,
            auto_adjust=True,
            group_by="ticker",
            threads=True,
            progress=False,
        )
    except Exception as exc:
        logger.warning("Batch yf.download failed (%s); falling back to per-symbol fetch", exc)
        df_all = None

    results_by_sym: dict[str, dict] = {}
    all_rows: list[dict] = []

    if df_all is not None and not df_all.empty:
        is_multi = hasattr(df_all.columns, "nlevels") and df_all.columns.nlevels > 1
        top_tickers = set(df_all.columns.get_level_values(0)) if is_multi else set()

        for sym in unique_syms:
            try:
                if is_multi:
                    if sym not in top_tickers:
                        raise RuntimeError(f"No OHLCV data returned for {sym}")
                    sub_df = df_all[sym].dropna(subset=["Close"])
                else:
                    sub_df = df_all.dropna(subset=["Close"])

                if sub_df.empty:
                    raise RuntimeError(
                        f"No OHLCV data returned by Yahoo Finance for {sym} (period={period}, interval={interval})."
                    )

                rows = _rows_from_df(sub_df, sym, interval)
                if not rows:
                    raise RuntimeError(f"No valid OHLCV bars parsed for {sym}.")
                all_rows.extend(rows)
                results_by_sym[sym] = _summarize_rows(sym, interval, rows)
            except Exception as exc:
                logger.warning("Failed to fetch OHLCV for %s: %s", sym, exc)
                results_by_sym[sym] = {"symbol": sym, "error": str(exc)}
    else:
        for sym in unique_syms:
            try:
                results_by_sym[sym] = fetch_ohlcv(db, sym, period=period, interval=interval)
            except Exception as exc:
                logger.warning("Failed to fetch OHLCV for %s: %s", sym, exc)
                results_by_sym[sym] = {"symbol": sym, "error": str(exc)}

    if all_rows:
        db.upsert_ohlcv(all_rows)
        logger.info("Batch stored %d OHLCV bars across %d symbols", len(all_rows), len(results_by_sym))

    return [results_by_sym[s] for s in symbols]


def get_stored_ohlcv(
    db: Database,
    symbol: str,
    interval: str = "1d",
    limit: int = 100,
) -> list[dict]:
    """Retrieve previously stored OHLCV bars from the database.

    Parameters
    ----------
    db : Database
        Database instance.
    symbol : str
        Yahoo Finance ticker.
    interval : str
        Bar interval to filter on.
    limit : int
        Maximum number of rows (most recent first).

    Returns
    -------
    list[dict]
        Bar dicts ordered by timestamp descending.
    """
    sql = """
        SELECT symbol, interval, timestamp, open, high, low, close, volume
        FROM ohlcv_bars
        WHERE symbol = ? AND interval = ?
        ORDER BY timestamp DESC
        LIMIT ?
    """
    return db.execute(sql, (symbol, interval, limit))


def get_latest_quote(db: Database, symbol: str) -> dict | None:
    """Fetch the latest 1-day bar for *symbol* and return change metrics.

    Fetches fresh data from Yahoo Finance (``period="1d"``,
    ``interval="1d"``), stores it, then returns a dict with close price,
    absolute change, percentage change, volume, and timestamp.

    Parameters
    ----------
    db : Database
        Database instance.
    symbol : str
        Yahoo Finance ticker.

    Returns
    -------
    dict | None
        Quote dict or ``None`` if data is unavailable.
    """
    try:
        ticker = yf.Ticker(symbol)
        df = ticker.history(period="2d", interval="1d", auto_adjust=True)

        if df is None or df.empty:
            logger.warning("No quote data returned for %s", symbol)
            return None

        # Flatten multi-level columns if present
        if hasattr(df.columns, "nlevels") and df.columns.nlevels > 1:
            df.columns = df.columns.droplevel(1)

        rows = _rows_from_df(df, symbol, "1d")

        if rows:
            db.upsert_ohlcv(rows)

        if not rows:
            return None

        latest = rows[-1]
        close = latest["close"]

        # Compute change vs previous bar (if available)
        if len(rows) >= 2:
            prev_close = rows[-2]["close"]
        else:
            # Fall back to stored previous bar
            prev_rows = get_stored_ohlcv(db, symbol, interval="1d", limit=2)
            # prev_rows is DESC, so the second entry (index 1) is the previous day
            if len(prev_rows) >= 2:
                prev_close = prev_rows[1]["close"]
            else:
                prev_close = close  # no prior data → 0 change

        change = close - prev_close
        change_pct = (change / prev_close * 100) if prev_close else 0.0

        return {
            "symbol": symbol,
            "close": close,
            "change": round(change, 2),
            "change_pct": round(change_pct, 2),
            "volume": latest["volume"],
            "timestamp": latest["timestamp"],
        }

    except Exception as exc:
        logger.warning("Failed to get latest quote for %s: %s", symbol, exc)
        return None
