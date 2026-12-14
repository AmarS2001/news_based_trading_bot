"""
tbot.server – MCP server (MCPServer) exposing all tbot tools, prompts, and resources.

Logging goes strictly to stderr to preserve MCP STDIO JSON-RPC framing.
"""
from __future__ import annotations

import json
import logging
import sys
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from tbot import __version__
from tbot.config import (
    ACCOUNT_EQUITY,
    IST_TZ,
    LOG_LEVEL,
    MAX_CIRCUIT_LOCK_DAYS_20D,
    MIN_AVG_DAILY_TURNOVER_CR,
    MIN_LIQUID_PRICE_INR,
    MIN_MEDIAN_DAILY_TURNOVER_CR,
    MIN_MEDIAN_DAILY_VOLUME,
    NIFTY_50_SYMBOLS,
    NIFTY_MIDCAP_150_SYMBOLS,
    NIFTY_NEXT_50_SYMBOLS,
    NIFTY_SMALLCAP_250_SYMBOLS,
    RISK_FREE_RATE,
    TRADING_DAYS_PER_YEAR,
)
from tbot.db import Database
from tbot.indicators import sanitize_json

# ── Logging to stderr only ───────────────────────────────────────────────────
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("tbot.server")

# ── Database singleton ───────────────────────────────────────────────────────
db = Database()


def _json_dumps(data: Any) -> str:
    """Serialize *data* as strict RFC 8259 JSON (NaN/Inf -> null)."""
    return json.dumps(sanitize_json(data), indent=2, default=str, allow_nan=False)


# ── MCPServer instance ───────────────────────────────────────────────────────
mcp = MCPServer(
    "tbot",
    version=__version__,
    description=(
        "Indian Equity (NSE) Trading Research & Suggestion MCP Server. "
        "Provides tools for NSE instrument lookup, Yahoo Finance OHLCV data, "
        "Indian market RSS news feeds, quantitative technical indicators, "
        "and BUY/HOLD/SELL verdict persistence — all backed by SQLite."
    ),
)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 1 — NSE INSTRUMENT TOOLS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@mcp.tool()
async def sync_nse_instruments() -> str:
    """Download and cache the Upstox NSE instrument master dump (~50k instruments).

    Downloads https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz,
    decompresses, parses JSON, and upserts all records into the local SQLite instruments
    table. Run this once at startup or periodically to keep the instrument list fresh.

    Returns a JSON summary with counts by segment (NSE_EQ, NSE_FO, etc.).
    """
    from tbot.instruments import sync_nse_instruments as _sync
    result = await _sync(db)
    return json.dumps(result, indent=2)


@mcp.tool()
def search_instruments(
    query: Annotated[str, Field(description="Search term: NSE symbol, company name, or ISIN")],
    segment: Annotated[str | None, Field(description="Filter by segment, e.g. 'NSE_EQ'. Defaults to NSE_EQ.")] = "NSE_EQ",
    limit: Annotated[int, Field(description="Max results to return", ge=1, le=100)] = 20,
) -> str:
    """Search NSE instruments by symbol, company name, or ISIN.

    Returns matching instruments with their Upstox instrument_key, tradingsymbol,
    name, ISIN, and computed Yahoo Finance ticker (<symbol>.NS for NSE_EQ).
    Requires sync_nse_instruments to have been run first.
    """
    from tbot.instruments import search_instruments as _search
    results = _search(db, query, segment=segment, limit=limit)
    return json.dumps(results, indent=2)


@mcp.tool()
def lookup_instrument(
    symbol: Annotated[str, Field(description="Exact NSE trading symbol, e.g. 'RELIANCE'")],
) -> str:
    """Look up a single NSE equity instrument by exact trading symbol.

    Returns the full instrument record including instrument_key, ISIN, lot_size,
    tick_size, and the Yahoo Finance ticker (<symbol>.NS).
    """
    from tbot.instruments import lookup_instrument as _lookup
    result = _lookup(db, symbol)
    if result is None:
        return json.dumps({"error": f"Instrument '{symbol}' not found in NSE_EQ segment. Run sync_nse_instruments first."})
    return json.dumps(result, indent=2)


@mcp.tool()
def get_watchlist(
    watchlist: Annotated[
        str,
        Field(
            description=(
                "One of: 'nifty50', 'niftynext50', 'nifty100', 'niftymidcap150', "
                "'niftylargemidcap250' ('nifty250'), 'niftysmallcap250' ('nextnifty250'), "
                "'nifty500', or 'all'"
            )
        ),
    ] = "nifty50",
) -> str:
    """Get a predefined watchlist of NSE symbols (Nifty 50, Next 50, Midcap 150, Smallcap 250 / Next Nifty 250, Nifty 500).

    Returns each symbol with its instrument_key, name, ISIN, instrument_type, and Yahoo Finance ticker.
    Symbols not found in the local DB are skipped (run sync_nse_instruments first).
    """
    from tbot.instruments import get_watchlist as _watchlist
    results = _watchlist(db, watchlist)
    return json.dumps(results, indent=2)


@mcp.tool()
def resolve_symbols_to_yahoo(
    symbols: Annotated[list[str], Field(description="List of NSE trading symbols, e.g. ['RELIANCE', 'HDFCBANK']")],
) -> str:
    """Map NSE trading symbols to Yahoo Finance tickers (<SYMBOL>.NS).

    Useful for preparing symbol lists before fetching OHLCV data.
    """
    from tbot.instruments import resolve_symbols_to_yahoo as _resolve
    return json.dumps(_resolve(db, symbols), indent=2)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 2 — YAHOO FINANCE OHLCV TOOLS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@mcp.tool()
def fetch_ohlcv(
    symbol: Annotated[str, Field(description="Yahoo Finance ticker, e.g. 'RELIANCE.NS' or '^NSEI'")],
    period: Annotated[str, Field(description="Lookback period: 1d, 5d, 1mo, 3mo, 6mo, 1y, 2y, 5y, max")] = "1mo",
    interval: Annotated[str, Field(description="Bar interval: 1m, 5m, 15m, 30m, 1h, 1d, 1wk, 1mo")] = "1d",
    start: Annotated[str | None, Field(description="Start date ISO-8601 (overrides period)")] = None,
    end: Annotated[str | None, Field(description="End date ISO-8601")] = None,
) -> str:
    """Fetch OHLCV (Open, High, Low, Close, Volume) data from Yahoo Finance and cache in SQLite.

    Supports flexible periods and intervals. Intraday intervals have lookback limits:
    1m=7d, 5m/15m/30m=60d, 1h=730d. Daily and weekly have no practical limit.

    Timestamps are normalized to IST (Asia/Kolkata) ISO-8601. Bars are deduplicated
    on (symbol, interval, timestamp) in the local DB.
    """
    from tbot.yahoo_finance import fetch_ohlcv as _fetch
    result = _fetch(db, symbol, period=period, interval=interval, start=start, end=end)
    return json.dumps(result, indent=2)


@mcp.tool()
def fetch_multiple_ohlcv(
    symbols: Annotated[list[str], Field(description="Yahoo Finance tickers, e.g. ['RELIANCE.NS', 'TCS.NS']")],
    period: Annotated[str, Field(description="Lookback period")] = "1mo",
    interval: Annotated[str, Field(description="Bar interval")] = "1d",
) -> str:
    """Fetch OHLCV data for multiple symbols at once.

    Returns a list of per-symbol summaries including bars_fetched, date_range, latest_close.
    Errors for individual symbols are captured without failing the batch.
    """
    from tbot.yahoo_finance import fetch_multiple_ohlcv as _fetch_multi
    results = _fetch_multi(db, symbols, period=period, interval=interval)
    return json.dumps(results, indent=2)


@mcp.tool()
def get_stored_ohlcv(
    symbol: Annotated[str, Field(description="Yahoo Finance ticker")],
    interval: Annotated[str, Field(description="Bar interval")] = "1d",
    limit: Annotated[int, Field(description="Max bars to return", ge=1, le=1000)] = 100,
) -> str:
    """Retrieve previously cached OHLCV bars from the local SQLite database.

    Returns bars ordered by timestamp descending. No network call is made.
    """
    from tbot.yahoo_finance import get_stored_ohlcv as _stored
    results = _stored(db, symbol, interval=interval, limit=limit)
    return json.dumps(results, indent=2)


@mcp.tool()
def get_latest_quote(
    symbol: Annotated[str, Field(description="Yahoo Finance ticker, e.g. 'RELIANCE.NS'")],
) -> str:
    """Fetch the latest daily quote for a symbol from Yahoo Finance.

    Returns latest OHLCV plus change and change_pct from previous close.
    """
    from tbot.yahoo_finance import get_latest_quote as _quote
    result = _quote(db, symbol)
    if result is None:
        return json.dumps({"error": f"Could not fetch latest quote for {symbol}"})
    return json.dumps(result, indent=2)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 3 — RSS NEWS TOOLS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@mcp.tool()
async def poll_rss_feeds(
    tiers: Annotated[list[int] | None, Field(description="Feed tiers to poll (1-4). Default: [1,2]")] = None,
    feed_ids: Annotated[list[str] | None, Field(description="Specific feed IDs to poll, e.g. ['IN-RSS-01']")] = None,
) -> str:
    """Poll and refresh Indian share market RSS feeds by tier or specific feed ID.

    Tier 1 = Regulators (SEBI, RBI, NSE, BSE)
    Tier 2 = High-priority financial portals (Moneycontrol, ET, Livemint)
    Tier 3 = Analysis & sentiment blogs
    Tier 4 = Macro / policy digests

    Uses conditional HTTP (ETag/If-Modified-Since) to avoid unnecessary re-downloads.
    Parsed items are deduplicated by GUID and stored in SQLite with IST timestamps.
    """
    from tbot.rss_feeds import poll_rss_feeds as _poll
    result = await _poll(db, tiers=tiers, feed_ids=feed_ids)
    return json.dumps(result, indent=2)


@mcp.tool()
async def fetch_ticker_news(
    symbols: Annotated[list[str], Field(description="NSE symbols, e.g. ['RELIANCE', 'HDFCBANK']")],
    query_keywords: Annotated[list[str] | None, Field(description="Additional search keywords")] = None,
    time_window: Annotated[str, Field(description="Recency filter: '1h', '1d', '7d'. Default '1d'")] = "1d",
    include_nse_filings: Annotated[bool, Field(description="Also query NSE corporate announcements (slower). Default False")] = False,
    max_items: Annotated[int, Field(description="Max news items to return (0 = unlimited)", ge=0, le=500)] = 50,
    summary_max_chars: Annotated[int, Field(description="Truncate plain-text summary to N chars (0 = unlimited)", ge=0, le=5000)] = 300,
) -> str:
    """Fetch recent news for specific stock tickers concurrently from dynamic + cached RSS sources.

    Queries Google News India (IN-RSS-05), Yahoo Finance (IN-RSS-06) concurrently,
    and searches locally cached news items from all static feeds.
    Set include_nse_filings=True to also pull NSE corporate announcements (IN-RSS-03).
    """
    from tbot.rss_feeds import fetch_ticker_news as _news
    results = await _news(
        db,
        symbols,
        query_keywords=query_keywords,
        time_window=time_window,
        include_nse_filings=include_nse_filings,
        max_items=max_items,
        summary_max_chars=summary_max_chars,
    )
    return json.dumps(results, indent=2, default=str)


@mcp.tool()
def get_fresh_market_news(
    since_hours: Annotated[int, Field(description="Lookback window in hours (e.g. 24, 48)", ge=1, le=720)] = 48,
    tiers: Annotated[list[int] | None, Field(description="Filter by feed tiers (1-4), e.g. [1, 2, 3]")] = None,
    symbols: Annotated[list[str] | None, Field(description="Optional NSE symbol filter")] = None,
    limit: Annotated[int, Field(description="Max deduplicated headlines to return", ge=1, le=200)] = 60,
    summary_max_chars: Annotated[int, Field(description="Plain-text summary length limit", ge=0, le=2000)] = 240,
    exclude_undated: Annotated[bool, Field(description="Exclude items with empty published_at")] = True,
) -> str:
    """Retrieve a clean, deduplicated digest of fresh market news from SQLite.

    Strips HTML bloat and avoids oversized payloads so recent catalysts can be
    scanned in a single inline tool call.
    """
    from tbot.rss_feeds import get_fresh_market_news as _fresh
    results = _fresh(
        db,
        since_hours=since_hours,
        tiers=tiers,
        symbols=symbols,
        limit=limit,
        summary_max_chars=summary_max_chars,
        exclude_undated=exclude_undated,
    )
    return json.dumps(results, indent=2, default=str)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 4 — QUANTITATIVE INDICATOR TOOLS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


def _load_benchmark_prices(
    benchmark_symbol: str | None,
    interval: str,
    lookback: int,
) -> list[float] | None:
    """Load (or fetch once) benchmark close prices in chronological order."""
    if not benchmark_symbol:
        return None
    from tbot.yahoo_finance import fetch_ohlcv as _fetch_ohlcv, get_stored_ohlcv as _stored

    bench_bars = _stored(db, benchmark_symbol, interval=interval, limit=lookback)
    if not bench_bars or len(bench_bars) < 10:
        try:
            _fetch_ohlcv(db, benchmark_symbol, period="6mo", interval=interval)
            bench_bars = _stored(db, benchmark_symbol, interval=interval, limit=lookback)
        except Exception as exc:
            logger.warning("Benchmark fetch failed for %s: %s", benchmark_symbol, exc)
            return None
    if bench_bars and len(bench_bars) >= 10:
        return [b["close"] for b in reversed(bench_bars)]
    return None


def _compute_single_symbol_indicators(
    symbol: str,
    *,
    interval: str,
    lookback: int,
    bench_prices: list[float] | None,
    risk_free_rate: float,
    save_snapshot: bool,
    include_series: bool,
    series_tail: int,
) -> dict[str, Any]:
    """Compute indicators for one symbol using pre-loaded benchmark prices."""
    from tbot.indicators import (
        compute_all_indicators,
        periods_per_year_for_interval,
        summarize_indicator_results,
    )
    from tbot.yahoo_finance import get_stored_ohlcv as _stored
    from tbot.verdicts import save_indicator_snapshot as _save_snap

    bars = _stored(db, symbol, interval=interval, limit=lookback)
    if not bars or len(bars) < 10:
        return {"symbol": symbol, "error": f"Insufficient OHLCV data for {symbol}. Fetch data first with fetch_ohlcv."}

    bars = list(reversed(bars))
    prices = [b["close"] for b in bars]
    highs = [b["high"] for b in bars]
    lows = [b["low"] for b in bars]
    closes = [b["close"] for b in bars]
    volumes = [b["volume"] for b in bars]

    ppy = periods_per_year_for_interval(interval)
    raw_result = compute_all_indicators(
        prices=prices,
        high=highs,
        low=lows,
        close=closes,
        volumes=volumes,
        benchmark_prices=bench_prices,
        risk_free_rate=risk_free_rate,
        periods_per_year=ppy,
    )
    result = summarize_indicator_results(
        raw_result,
        include_series=include_series,
        series_tail=series_tail,
    )
    result["symbol"] = symbol
    result["interval"] = interval
    result["bars_used"] = len(bars)
    result["latest_close"] = prices[-1]
    result["date_range"] = {
        "start": bars[0].get("timestamp", ""),
        "end": bars[-1].get("timestamp", ""),
    }

    if save_snapshot:
        snap = _save_snap(db, symbol, f"{interval}/{lookback}", sanitize_json(result))
        result["snapshot_id"] = snap["snapshot_id"]

    return result


@mcp.tool()
def compute_indicators(
    symbol: Annotated[str, Field(description="Yahoo Finance ticker for which to compute indicators")],
    interval: Annotated[str, Field(description="OHLCV interval to use")] = "1d",
    lookback: Annotated[int, Field(description="Number of recent bars to use for computation", ge=10, le=1000)] = 100,
    benchmark_symbol: Annotated[str | None, Field(description="Benchmark ticker for beta calc, e.g. '^NSEI'")] = None,
    risk_free_rate: Annotated[float, Field(description="Annualized risk-free rate")] = RISK_FREE_RATE,
    save_snapshot: Annotated[bool, Field(description="Whether to save the results as an indicator_snapshot")] = True,
    include_series: Annotated[bool, Field(description="Include full bar-by-bar *_series arrays (large payload). Default False")] = False,
    series_tail: Annotated[int, Field(description="When include_series=False, optionally keep last N bar values per series", ge=0, le=50)] = 0,
) -> str:
    """Compute ALL quantitative technical indicators for a symbol from stored OHLCV data.

    Runs: RSI(14), MACD(12,26,9), Bollinger Bands(20,2), ATR(14), EMA(20), EMA(50),
    Momentum(10), RVOL(20), Liquidity Profile(20), Annualized Volatility, Sharpe Ratio, Sortino Ratio,
    Max Drawdown, Z-Score(20), and optionally Beta (vs benchmark).

    Uses the full *lookback* history internally. By default (include_series=False),
    returns only the compact scalar values + latest_close without bar-by-bar arrays.
    """
    bench_prices = _load_benchmark_prices(benchmark_symbol, interval, lookback)
    result = _compute_single_symbol_indicators(
        symbol,
        interval=interval,
        lookback=lookback,
        bench_prices=bench_prices,
        risk_free_rate=risk_free_rate,
        save_snapshot=save_snapshot,
        include_series=include_series,
        series_tail=series_tail,
    )
    return _json_dumps(result)


@mcp.tool()
def compute_indicators_batch(
    symbols: Annotated[list[str], Field(description="Yahoo Finance tickers, e.g. ['COFORGE.NS', 'PNB.NS']")],
    interval: Annotated[str, Field(description="OHLCV interval to use")] = "1d",
    lookback: Annotated[int, Field(description="Number of recent bars to use for computation", ge=10, le=1000)] = 126,
    benchmark_symbol: Annotated[str | None, Field(description="Benchmark ticker for beta calc, e.g. '^NSEI'")] = None,
    risk_free_rate: Annotated[float, Field(description="Annualized risk-free rate")] = RISK_FREE_RATE,
    save_snapshot: Annotated[bool, Field(description="Whether to save indicator_snapshots")] = True,
    include_series: Annotated[bool, Field(description="Include full bar-by-bar *_series arrays. Default False")] = False,
    series_tail: Annotated[int, Field(description="When include_series=False, keep last N values per series", ge=0, le=50)] = 0,
    auto_fetch: Annotated[bool, Field(description="If True, batch-fetch OHLCV for all symbols + benchmark before computing")] = False,
    period: Annotated[str, Field(description="Lookback period when auto_fetch=True")] = "6mo",
) -> str:
    """Compute quantitative indicators for multiple symbols in a single call.

    Reuses one benchmark load across all symbols and returns a compact list of
    scalar indicator summaries (unless include_series=True). Optionally
    batch-fetches OHLCV data first when auto_fetch=True.
    """
    if auto_fetch and symbols:
        from tbot.yahoo_finance import fetch_multiple_ohlcv as _fetch_multi
        fetch_list = list(symbols)
        if benchmark_symbol and benchmark_symbol not in fetch_list:
            fetch_list.append(benchmark_symbol)
        _fetch_multi(db, fetch_list, period=period, interval=interval)

    bench_prices = _load_benchmark_prices(benchmark_symbol, interval, lookback)
    results = [
        _compute_single_symbol_indicators(
            sym,
            interval=interval,
            lookback=lookback,
            bench_prices=bench_prices,
            risk_free_rate=risk_free_rate,
            save_snapshot=save_snapshot,
            include_series=include_series,
            series_tail=series_tail,
        )
        for sym in symbols
    ]
    return _json_dumps(results)


@mcp.tool()
def calc_returns(
    prices: Annotated[list[float], Field(description="Price series (chronological)")],
    return_type: Annotated[str, Field(description="'simple' or 'log'")] = "simple",
) -> str:
    """Compute simple or log returns from a price series.

    Simple: R_t = (P_t - P_{t-1}) / P_{t-1}
    Log:    r_t = ln(P_t / P_{t-1})
    """
    from tbot.indicators import simple_return, log_return
    if return_type == "log":
        return _json_dumps({"returns": log_return(prices), "type": "log"})
    return _json_dumps({"returns": simple_return(prices), "type": "simple"})


@mcp.tool()
def calc_z_score(
    series: Annotated[list[float], Field(description="Numeric series")],
    window: Annotated[int, Field(description="Lookback window for mean/std", ge=2)] = 20,
) -> str:
    """Compute Z-Score for mean-reversion / spread analysis.

    Z_t = (X_t - μ_N) / σ_N
    """
    from tbot.indicators import z_score
    return _json_dumps(z_score(series, window=window))


@mcp.tool()
def calc_beta(
    returns_y: Annotated[list[float], Field(description="Stock returns series")],
    returns_x: Annotated[list[float], Field(description="Benchmark returns series")],
) -> str:
    """Compute linear regression Beta of a stock vs a benchmark.

    β = Cov(R_y, R_x) / Var(R_x)
    Also returns alpha and R-squared.
    """
    from tbot.indicators import linear_regression_beta
    return _json_dumps(linear_regression_beta(returns_y, returns_x))


@mcp.tool()
def calc_ols_spread(
    prices_y: Annotated[list[float], Field(description="Stock price series (dependent)")],
    prices_x: Annotated[list[float], Field(description="Benchmark/pair price series (independent)")],
) -> str:
    """Compute OLS spread/residual for pairs trading or mean-reversion analysis.

    Fits P_y = α + β*P_x + ε. Returns spread series and Z-score of current spread.
    """
    from tbot.indicators import ols_spread
    return _json_dumps(ols_spread(prices_y, prices_x))


@mcp.tool()
def calc_half_life(
    spread: Annotated[list[float], Field(description="Spread or residual series")],
) -> str:
    """Estimate half-life of mean reversion for a spread series.

    τ½ = -ln(2)/λ, estimated via OLS: ΔX_t = λ*X_{t-1} + α + ε_t
    """
    from tbot.indicators import half_life_mean_reversion
    return _json_dumps(half_life_mean_reversion(spread))


@mcp.tool()
def calc_volatility(
    returns: Annotated[list[float], Field(description="Returns series")],
    periods_per_year: Annotated[int, Field(description="Annualization factor")] = TRADING_DAYS_PER_YEAR,
    method: Annotated[str, Field(description="'standard' or 'ewma'")] = "standard",
    ewma_lambda: Annotated[float, Field(description="EWMA decay factor")] = 0.94,
) -> str:
    """Compute annualized volatility (standard or EWMA).

    Standard: σ_annual = σ_period * √N
    EWMA: σ²_t = λ*σ²_{t-1} + (1-λ)*r²_t
    """
    from tbot.indicators import annualized_volatility, ewma_volatility
    if method == "ewma":
        series = ewma_volatility(returns, lam=ewma_lambda)
        return _json_dumps({"method": "ewma", "lambda": ewma_lambda, "current_ewma_vol": series[-1] if series else None, "ewma_series": series})
    vol = annualized_volatility(returns, periods_per_year=periods_per_year)
    return _json_dumps({"method": "standard", "annualized_volatility": vol, "periods_per_year": periods_per_year})


@mcp.tool()
def calc_atr(
    high: Annotated[list[float], Field(description="High prices")],
    low: Annotated[list[float], Field(description="Low prices")],
    close: Annotated[list[float], Field(description="Close prices")],
    period: Annotated[int, Field(description="ATR period", ge=1)] = 14,
) -> str:
    """Compute Average True Range (ATR).

    TR_t = max(H-L, |H-C_{t-1}|, |L-C_{t-1}|), ATR = SMA(TR, N)
    """
    from tbot.indicators import average_true_range
    return _json_dumps(average_true_range(high, low, close, period=period))


@mcp.tool()
def calc_sharpe_sortino(
    returns: Annotated[list[float], Field(description="Returns series")],
    risk_free_rate: Annotated[float, Field(description="Annualized risk-free rate")] = RISK_FREE_RATE,
    periods_per_year: Annotated[int, Field(description="Annualization factor")] = TRADING_DAYS_PER_YEAR,
) -> str:
    """Compute Sharpe and Sortino ratios.

    Sharpe = (R̄ - Rf) / σ * √N
    Sortino = (R̄ - Rf) / σ_downside * √N
    """
    from tbot.indicators import sharpe_ratio, sortino_ratio
    return _json_dumps({
        "sharpe": sharpe_ratio(returns, risk_free_rate=risk_free_rate, periods_per_year=periods_per_year),
        "sortino": sortino_ratio(returns, risk_free_rate=risk_free_rate, periods_per_year=periods_per_year),
        "risk_free_rate": risk_free_rate,
    })


@mcp.tool()
def calc_max_drawdown(
    prices: Annotated[list[float], Field(description="Price series (chronological)")],
) -> str:
    """Compute Maximum Drawdown.

    MDD = max_t((peak - trough) / peak)
    """
    from tbot.indicators import max_drawdown
    return _json_dumps(max_drawdown(prices))


@mcp.tool()
def calc_ema(
    prices: Annotated[list[float], Field(description="Price series (chronological)")],
    period: Annotated[int, Field(description="EMA span period", ge=1)] = 20,
) -> str:
    """Compute Exponential Moving Average (EMA).

    EMA_t = α*P_t + (1-α)*EMA_{t-1}, α = 2/(N+1)
    """
    from tbot.indicators import ema
    series = ema(prices, period=period)
    return _json_dumps({"period": period, "ema": series[-1] if series else None, "ema_series": series})


@mcp.tool()
def calc_momentum(
    prices: Annotated[list[float], Field(description="Price series (chronological)")],
    period: Annotated[int, Field(description="Lookback k periods", ge=1)] = 10,
) -> str:
    """Compute Price Momentum and Volatility-Scaled Momentum.

    Mom_{t,k} = P_t / P_{t-k} - 1, and VolScaled = r_{t-k:t} / σ_{t,k}
    """
    from tbot.indicators import momentum
    return _json_dumps(momentum(prices, period=period))


@mcp.tool()
def calc_rvol(
    volumes: Annotated[list[float], Field(description="Volume series (chronological)")],
    period: Annotated[int, Field(description="Baseline average window", ge=1)] = 20,
) -> str:
    """Compute Relative Volume (RVOL = current volume / N-bar average volume)."""
    from tbot.indicators import relative_volume
    return _json_dumps(relative_volume(volumes, period=period))


@mcp.tool()
def calc_liquidity(
    close: Annotated[list[float], Field(description="Close prices (chronological)")],
    high: Annotated[list[float], Field(description="High prices (chronological)")],
    low: Annotated[list[float], Field(description="Low prices (chronological)")],
    volumes: Annotated[list[float], Field(description="Volume series (chronological)")],
    period: Annotated[int, Field(description="Trailing lookback days", ge=5, le=252)] = 20,
    min_median_turnover_cr: Annotated[float, Field(description="Minimum median daily turnover in INR Crores", ge=0)] = MIN_MEDIAN_DAILY_TURNOVER_CR,
    min_avg_turnover_cr: Annotated[float, Field(description="Minimum average daily turnover in INR Crores", ge=0)] = MIN_AVG_DAILY_TURNOVER_CR,
    min_median_volume: Annotated[int, Field(description="Minimum median daily share volume", ge=0)] = MIN_MEDIAN_DAILY_VOLUME,
    min_price: Annotated[float, Field(description="Minimum share price in INR", ge=0)] = MIN_LIQUID_PRICE_INR,
    max_circuit_days: Annotated[int, Field(description="Maximum allowed zero-range (high == low) circuit-lock days", ge=0)] = MAX_CIRCUIT_LOCK_DAYS_20D,
) -> str:
    """Assess two-way market depth & liquidity ('good buyers and sellers') over trailing sessions."""
    from tbot.indicators import liquidity_profile
    return _json_dumps(
        liquidity_profile(
            close=close,
            high=high,
            low=low,
            volumes=volumes,
            period=period,
            min_median_turnover_cr=min_median_turnover_cr,
            min_avg_turnover_cr=min_avg_turnover_cr,
            min_median_volume=min_median_volume,
            min_price=min_price,
            max_circuit_days=max_circuit_days,
        )
    )


@mcp.tool()
def calc_rsi(
    prices: Annotated[list[float], Field(description="Price series (chronological)")],
    period: Annotated[int, Field(description="RSI period", ge=2)] = 14,
) -> str:
    """Compute Relative Strength Index (RSI).

    RSI = 100 - 100/(1+RS), RS = AvgGain/AvgLoss (Wilder's smoothing)
    """
    from tbot.indicators import rsi
    return _json_dumps(rsi(prices, period=period))


@mcp.tool()
def calc_macd(
    prices: Annotated[list[float], Field(description="Price series (chronological)")],
    fast: Annotated[int, Field(description="Fast EMA period")] = 12,
    slow: Annotated[int, Field(description="Slow EMA period")] = 26,
    signal: Annotated[int, Field(description="Signal EMA period")] = 9,
) -> str:
    """Compute MACD (Moving Average Convergence Divergence).

    MACD Line = EMA(fast) - EMA(slow), Signal Line = EMA(MACD, signal)
    """
    from tbot.indicators import macd
    return _json_dumps(macd(prices, fast=fast, slow=slow, signal=signal))


@mcp.tool()
def calc_bollinger(
    prices: Annotated[list[float], Field(description="Price series (chronological)")],
    period: Annotated[int, Field(description="SMA period")] = 20,
    num_std: Annotated[float, Field(description="Standard deviation multiplier")] = 2.0,
) -> str:
    """Compute Bollinger Bands.

    Upper = SMA(N) + k*σ, Lower = SMA(N) - k*σ, %B = (P - Lower)/(Upper - Lower)
    """
    from tbot.indicators import bollinger_bands
    return _json_dumps(bollinger_bands(prices, period=period, num_std=num_std))


@mcp.tool()
def calc_vwap(
    prices: Annotated[list[float], Field(description="Typical or close prices")],
    volumes: Annotated[list[float], Field(description="Volume for each bar")],
) -> str:
    """Compute Volume-Weighted Average Price (VWAP).

    VWAP = Σ(P_i * Q_i) / Σ(Q_i)
    """
    from tbot.indicators import vwap
    return _json_dumps(vwap(prices, volumes))


@mcp.tool()
def calc_kelly(
    win_prob: Annotated[float, Field(description="Probability of winning trade (0-1)", ge=0, le=1)],
    win_loss_ratio: Annotated[float, Field(description="Average win / average loss", gt=0)],
    fraction: Annotated[float, Field(description="Kelly fraction (0-1] for fractional Kelly", gt=0, le=1)] = 0.5,
) -> str:
    """Compute Kelly Criterion for optimal position sizing.

    f* = p - q/b, f_frac = c * f*
    """
    from tbot.indicators import kelly_criterion
    return _json_dumps(kelly_criterion(win_prob, win_loss_ratio, fraction=fraction))


@mcp.tool()
def calc_position_size(
    account_equity: Annotated[float, Field(description="Account equity in INR")] = ACCOUNT_EQUITY,
    target_vol: Annotated[float, Field(description="Target portfolio volatility (annualized)", gt=0)] = 0.15,
    asset_volatility: Annotated[float, Field(description="Asset annualized volatility", gt=0)] = 0.25,
    price: Annotated[float, Field(description="Current asset price", gt=0)] = 100.0,
) -> str:
    """Compute volatility-target position size.

    Shares = (Equity × σ_target) / (Asset Vol × Price)
    """
    from tbot.indicators import volatility_target_position_size
    return _json_dumps(volatility_target_position_size(account_equity, target_vol, asset_volatility, price))


@mcp.tool()
def allocate_portfolio(
    capital_inr: Annotated[float, Field(description="Total capital to allocate in INR (e.g. 20000)", gt=0)],
    candidates: Annotated[list[dict[str, Any]], Field(description="List of {symbol, price, annualized_volatility, score?}")],
    target_vol: Annotated[float, Field(description="Target portfolio volatility (annualized)", gt=0)] = 0.15,
    max_weight_pct: Annotated[float, Field(description="Max weight per stock (0-1], e.g. 0.35", gt=0, le=1.0)] = 0.35,
    min_cash_buffer_pct: Annotated[float, Field(description="Cash buffer fraction [0-1), e.g. 0.03", ge=0, lt=1.0)] = 0.03,
) -> str:
    """Compute an integer-share INR portfolio allocation across multiple candidates in one call.

    Sizes each stock via inverse-volatility weighting capped at max_weight_pct,
    reserves a cash buffer, and outputs exact share counts, notionals, and cash remaining.
    """
    from tbot.indicators import allocate_portfolio as _alloc
    return _json_dumps(
        _alloc(
            capital_inr=capital_inr,
            candidates=candidates,
            target_vol=target_vol,
            max_weight_pct=max_weight_pct,
            min_cash_buffer_pct=min_cash_buffer_pct,
        )
    )


@mcp.tool()
def calc_implementation_shortfall(
    arrival_price: Annotated[float, Field(description="Decision/arrival price")],
    fill_prices: Annotated[list[float], Field(description="Actual fill prices")],
    fill_quantities: Annotated[list[float], Field(description="Quantity at each fill")],
    total_intended_qty: Annotated[float, Field(description="Total intended order quantity")],
) -> str:
    """Compute Implementation Shortfall (execution quality).

    IS = Execution Cost + Opportunity Cost of unfilled/delayed shares.
    """
    from tbot.indicators import implementation_shortfall
    return _json_dumps(implementation_shortfall(arrival_price, fill_prices, fill_quantities, total_intended_qty))


@mcp.tool()
def calc_microprice(
    bid_price: Annotated[float, Field(description="Best bid price")],
    ask_price: Annotated[float, Field(description="Best ask price")],
    bid_qty: Annotated[float, Field(description="Bid quantity")],
    ask_qty: Annotated[float, Field(description="Ask quantity")],
) -> str:
    """Compute Microprice and Order Book Imbalance.

    Microprice = (Q_ask*P_bid + Q_bid*P_ask) / (Q_bid + Q_ask)
    OBI = (Q_bid - Q_ask) / (Q_bid + Q_ask)
    """
    from tbot.indicators import microprice, order_book_imbalance
    mp = microprice(bid_price, ask_price, bid_qty, ask_qty)
    obi = order_book_imbalance(bid_qty, ask_qty)
    return _json_dumps({**mp, **obi})


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 5 — VERDICT TOOLS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@mcp.tool()
def save_trading_verdict(
    symbol: Annotated[str, Field(description="NSE trading symbol (e.g. 'RELIANCE')")],
    timeframe: Annotated[str, Field(description="Analysis timeframe (e.g. '1d/100bars')")],
    verdict: Annotated[str, Field(description="BUY, HOLD, or SELL")],
    confidence: Annotated[float, Field(description="Confidence score 0.0-1.0", ge=0, le=1)],
    reasoning: Annotated[str, Field(description="Detailed reasoning for the verdict")],
    formula_outputs: Annotated[dict, Field(description="All indicator values used")],
    news_citations: Annotated[list[dict], Field(description="News items cited: [{feed_id, title, published_at, link}]")],
    position_context: Annotated[str, Field(description="Current position context: 'new_trade', 'holding_N_shares', etc.")] = "",
) -> str:
    """Persist a BUY/HOLD/SELL trading verdict with full evidence chain.

    Every verdict MUST include:
    1. Verdict & position context (new trade vs existing holding)
    2. News evidence with exact timestamps and source feed IDs
    3. Parameter & formula evidence (exact indicator values)
    4. Risk management notes and invalidation triggers

    DISCLAIMER: This tool stores research & decision-support analysis only.
    Not financial advice. Always do your own due diligence.
    """
    from tbot.verdicts import save_verdict
    result = save_verdict(
        db, symbol=symbol, timeframe=timeframe, verdict=verdict,
        confidence=confidence, reasoning=reasoning,
        formula_outputs=formula_outputs, news_citations=news_citations,
        position_context=position_context,
    )
    return json.dumps(result, indent=2)


@mcp.tool()
def save_trading_verdicts_batch(
    verdicts: Annotated[list[dict[str, Any]], Field(description="List of verdict objects with keys: symbol, timeframe, verdict, confidence, reasoning, formula_outputs, news_citations, position_context?")],
) -> str:
    """Persist multiple BUY/HOLD/SELL trading verdicts in a single SQLite transaction.

    Validates all verdicts atomically and returns their assigned verdict_ids.
    """
    from tbot.verdicts import save_verdicts_batch
    results = save_verdicts_batch(db, verdicts)
    return json.dumps(results, indent=2)


@mcp.tool()
def get_verdicts(
    symbol: Annotated[str | None, Field(description="Filter by symbol (optional)")] = None,
    limit: Annotated[int, Field(description="Max results", ge=1, le=100)] = 20,
) -> str:
    """Retrieve stored trading verdicts, optionally filtered by symbol.

    Returns verdicts with their full evidence chain (indicator values, news citations, reasoning).
    """
    from tbot.verdicts import get_verdicts as _get
    results = _get(db, symbol=symbol, limit=limit)
    return json.dumps(results, indent=2, default=str)


@mcp.tool()
def get_indicator_snapshots(
    symbol: Annotated[str | None, Field(description="Filter by symbol (optional)")] = None,
    limit: Annotated[int, Field(description="Max results", ge=1, le=100)] = 20,
) -> str:
    """Retrieve stored indicator computation snapshots."""
    from tbot.verdicts import get_indicator_snapshots as _get
    results = _get(db, symbol=symbol, limit=limit)
    return json.dumps(results, indent=2, default=str)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 6 — SQL QUERY TOOL
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@mcp.tool()
def run_readonly_sql(
    sql: Annotated[str, Field(description="SELECT or WITH SQL query to execute against the tbot database")],
    limit: Annotated[int, Field(description="Max rows to return", ge=1, le=500)] = 100,
) -> str:
    """Execute a read-only SQL query against the tbot SQLite database.

    Only SELECT and WITH (CTE) queries are allowed. INSERT/UPDATE/DELETE/DROP are blocked.
    A LIMIT clause is auto-appended if not present.

    Available tables:
    - instruments: NSE instrument master (instrument_key, tradingsymbol, name, isin, segment, ...)
    - ohlcv_bars: Yahoo Finance OHLCV data (symbol, interval, timestamp, open, high, low, close, volume)
    - rss_feeds: Feed registry (feed_id, name, tier, feed_type, last_polled_at, ...)
    - news_items: RSS news items (feed_id, guid, title, summary, link, published_at, matched_symbols)
    - indicator_snapshots: Computed indicator results (symbol, timeframe, formula_outputs_json)
    - verdicts: Trading verdicts (symbol, verdict, confidence, reasoning, formula_outputs_json, news_citations_json)
    """
    results = db.run_readonly_sql(sql, limit=limit)
    return json.dumps(results, indent=2, default=str)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 7 — MCP PROMPTS (Templates)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@mcp.prompt()
def trading_analysis(
    symbols: str = "RELIANCE,HDFCBANK,TCS",
    position_context: str = "new_trade",
    risk_level: str = "moderate",
) -> str:
    """Full trading analysis workflow for NSE stocks.

    Guides the LLM through: instrument resolution → OHLCV fetch → news scan →
    indicator computation → evidence-backed verdict generation.
    """
    symbol_list = [s.strip().upper() for s in symbols.split(",")]
    return f"""You are an Indian equity (NSE) research assistant. Analyze these stocks: {', '.join(symbol_list)}

POSITION CONTEXT: {position_context}
RISK LEVEL: {risk_level}

Follow this workflow step by step:

1. **Resolve Instruments**: Use `lookup_instrument` for each symbol to confirm it exists and get the Yahoo Finance ticker.

2. **Fetch OHLCV Data**: Use `fetch_ohlcv` for each symbol (period="3mo", interval="1d") and also fetch the Nifty 50 index (^NSEI) for beta calculation.

3. **Scan News**: Use `fetch_ticker_news` with the symbols and time_window="1d" to gather recent catalysts. Also run `poll_rss_feeds` for tiers [1, 2] to refresh high-priority feeds.

4. **Compute Indicators**: Use `compute_indicators` for each symbol with benchmark_symbol="^NSEI" to get RSI, MACD, Bollinger Bands, ATR, Sharpe, Sortino, Beta, etc.

5. **Generate Verdict**: For each symbol, synthesize the data and produce a verdict:

   **VERDICT FORMAT (REQUIRED):**
   - **Symbol**: <SYMBOL>
   - **Verdict**: BUY / HOLD / SELL
   - **Confidence**: 0.0-1.0
   - **Position Context**: {position_context}

   **News Evidence (with Exact Timestamps):**
   - Cite each relevant headline with source/feed ID, exact published date & IST time
   - Explain causal impact on the stock

   **Technical Evidence (Exact Values):**
   - Ticker, interval, lookback period used
   - Each indicator value: RSI=XX, MACD=(line, signal, hist), BB %B=XX, ATR=XX, Beta=XX, etc.
   - How these numbers support the verdict

   **Risk Management:**
   - Key support/resistance levels or stop-loss trigger
   - Suggested position sizing (use calc_position_size if equity/risk params provided)
   - Clear invalidation scenario

6. **Save Verdict**: Use `save_trading_verdict` to persist each verdict with full evidence.

⚠️ DISCLAIMER: This analysis is for research & decision-support purposes only. Not financial advice. Always perform your own due diligence before trading.
"""


@mcp.prompt()
def stock_screener(
    watchlist: str = "nifty50",
    criteria: str = "RSI < 30 or RSI > 70",
) -> str:
    """Screen stocks from a watchlist against technical criteria."""
    return f"""Screen the {watchlist} watchlist for stocks matching: {criteria}

Steps:
1. Use `get_watchlist` to get the {watchlist} symbols
2. Use `resolve_symbols_to_yahoo` to map them to Yahoo tickers
3. Use `fetch_multiple_ohlcv` to get recent data (period="1mo", interval="1d")
4. Use `compute_indicators` for each stock
5. Filter results against the criteria: {criteria}
6. Present a ranked table with Symbol, Close, RSI, MACD Signal, Beta, ATR, Verdict Suggestion

Output the results as a clean markdown table sorted by relevance to the criteria.
"""


@mcp.prompt()
def pairs_analysis(
    symbol_a: str = "HDFCBANK",
    symbol_b: str = "ICICIBANK",
) -> str:
    """Pairs trading analysis between two NSE stocks."""
    return f"""Perform a pairs trading analysis between {symbol_a} and {symbol_b}.

Steps:
1. Fetch 3-month daily OHLCV for both {symbol_a}.NS and {symbol_b}.NS
2. Compute the OLS spread using `calc_ols_spread`
3. Calculate the half-life of mean reversion using `calc_half_life`
4. Compute the Z-score of the current spread using `calc_z_score`
5. Compute beta of each stock vs ^NSEI
6. Fetch recent news for both stocks

Analysis Output:
- OLS regression: α, β, R²
- Current spread and Z-score
- Half-life (is it mean-reverting? τ½ < 50 bars?)
- Entry/exit signals based on Z-score thresholds (±2 entry, 0 exit)
- News catalysts that could disrupt the relationship
- Position sizing suggestion using Kelly criterion
"""


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 8 — MCP RESOURCES
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


@mcp.resource("tbot://schema")
def get_schema() -> str:
    """Return the tbot database schema for reference."""
    return """Available SQLite tables:
- instruments: instrument_key (PK), exchange, segment, tradingsymbol, name, isin, instrument_type, lot_size, tick_size, expiry, strike_price, option_type, raw_json, updated_at
- ohlcv_bars: symbol, interval, timestamp (PK: symbol+interval+timestamp), open, high, low, close, volume, fetched_at
- rss_feeds: feed_id (PK), name, tier, feed_type, url_template, poll_interval_min, last_etag, last_modified, last_polled_at, tags_json
- news_items: id (PK), feed_id, guid, title, summary, link, published_at, fetched_at, matched_symbols (UNIQUE: feed_id+guid)
- indicator_snapshots: id (PK), symbol, timeframe, formula_outputs_json, created_at
- verdicts: id (PK), symbol, timeframe, verdict, confidence, reasoning, formula_outputs_json, news_citations_json, position_context, created_at
- verdict_evaluations: id (PK), verdict_id (FK->verdicts.id), symbol, verdict, confidence, ref_date, entry_price, t1_return_pct, t1_excess_pct, latest_return_pct, latest_excess_pct, stop_hit, outcome_status, honest_score, brier_error, is_duplicate_run, diagnosis, evaluated_at
- self_tuning_runs: id (PK), run_label, graded_total, unique_graded, buy_win_rate_pct, buy_mean_score, buy_brier, hold_accuracy_pct, hold_mean_score, hold_brier, overall_score, tuned_params_json, lessons_json, created_at
"""


@mcp.resource("tbot://feeds")
def get_feeds_info() -> str:
    """Return the RSS feed registry information."""
    from tbot.config import FEED_REGISTRY
    lines = ["ID | Name | Tier | Type | URL"]
    lines.append("---|------|------|------|----")
    for f in FEED_REGISTRY:
        lines.append(f"{f.feed_id} | {f.name} | {f.tier} | {f.feed_type} | {f.url_template}")
    return "\n".join(lines)


@mcp.resource("tbot://watchlists")
def get_watchlists_info() -> str:
    """Return available watchlist symbols."""
    return json.dumps({
        "nifty50": NIFTY_50_SYMBOLS,
        "niftynext50": NIFTY_NEXT_50_SYMBOLS,
        "niftymidcap150": NIFTY_MIDCAP_150_SYMBOLS,
        "niftysmallcap250": NIFTY_SMALLCAP_250_SYMBOLS,
    }, indent=2)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# ENTRY POINT
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


def main():
    """Run the tbot MCP server over stdio."""
    logger.info("Starting tbot MCP server v%s", __version__)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
