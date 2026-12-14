#!/usr/bin/env python3
"""
End-to-end verification script for tbot MCP server.

Tests:
1. Database schema, WAL mode, and RSS feed registry seeding
2. Upstox NSE.json.gz download, decompression, upsert, and instrument lookup/watchlists
3. Static RSS polling (Tier 1 & Tier 2) + Dynamic ticker news (Google News / Yahoo / NSE)
4. Yahoo Finance multi-interval OHLCV fetch (15m, 1d, 1wk) + ^NSEI benchmark + intraday limit error
5. All 25+ quantitative formulas across all 5 categories + strict JSON sanitization
6. Read-only SQL validation (SELECT/WITH allowed, mutations blocked)
7. Indicator snapshot & trading verdict persistence + retrieval
8. MCPServer tool/prompt/resource registration & stdio safety (zero stdout pollution)

Usage:
    uv run python scripts/verify_e2e.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

# Ensure stdout stays clean when testing server import
from tbot.config import FEED_REGISTRY, NIFTY_50_SYMBOLS
from tbot.db import Database
from tbot.indicators import (
    annualized_volatility,
    average_true_range,
    bollinger_bands,
    compute_all_indicators,
    ema,
    ewma_volatility,
    half_life_mean_reversion,
    implementation_shortfall,
    kelly_criterion,
    linear_regression_beta,
    log_return,
    macd,
    max_drawdown,
    microprice,
    momentum,
    ols_spread,
    order_book_imbalance,
    periods_per_year_for_interval,
    relative_volume,
    rsi,
    sanitize_json,
    sharpe_ratio,
    simple_return,
    sortino_ratio,
    true_range,
    volatility_target_position_size,
    vwap,
    z_score,
)
from tbot.instruments import (
    get_watchlist,
    lookup_instrument,
    resolve_symbols_to_yahoo,
    search_instruments,
    sync_nse_instruments,
)
from tbot.rss_feeds import fetch_ticker_news, poll_rss_feeds
from tbot.verdicts import get_indicator_snapshots, get_verdicts, save_indicator_snapshot, save_verdict
from tbot.yahoo_finance import fetch_ohlcv, get_latest_quote, get_stored_ohlcv


def _banner(title: str) -> None:
    print(f"\n{'=' * 70}\n{title}\n{'=' * 70}")


async def main() -> int:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "verify_tbot.db")
        os.environ["TBOT_DB_PATH"] = db_path
        db = Database(db_path=db_path)

        # ── 1. Database & Seeded Feeds ───────────────────────────────────
        _banner("1. Database Schema, WAL Mode & Feed Registry")
        mode = db.execute("PRAGMA journal_mode;")[0]
        feeds = db.execute("SELECT COUNT(*) AS cnt FROM rss_feeds")[0]["cnt"]
        print(f"Journal mode: {mode}")
        print(f"Seeded RSS feeds: {feeds} (expected {len(FEED_REGISTRY)})")
        assert feeds == len(FEED_REGISTRY), f"Expected {len(FEED_REGISTRY)} feeds, got {feeds}"

        # ── 2. Upstox NSE Instrument Master ──────────────────────────────
        _banner("2. Upstox NSE.json.gz Sync & Instrument Resolution")
        sync_summary = await sync_nse_instruments(db)
        print("Sync summary:", json.dumps(sync_summary, indent=2))
        assert sync_summary["total_downloaded"] > 1000, "Unexpectedly low instrument count"
        assert sync_summary["segments"].get("NSE_EQ", 0) > 500, "Expected NSE_EQ instruments"

        rel = lookup_instrument(db, "RELIANCE")
        print("lookup_instrument('RELIANCE'):", json.dumps(rel, indent=2))
        assert rel is not None and rel["yahoo_ticker"] == "RELIANCE.NS"

        hits = search_instruments(db, "HDFCBANK", limit=5)
        print(f"search_instruments('HDFCBANK'): {len(hits)} hit(s)")
        assert any(h["tradingsymbol"] == "HDFCBANK" for h in hits)

        wl = get_watchlist(db, "nifty50")
        print(f"get_watchlist('nifty50'): {len(wl)}/{len(NIFTY_50_SYMBOLS)} resolved")
        assert len(wl) >= 45, "Expected most Nifty 50 symbols to resolve"

        y_map = resolve_symbols_to_yahoo(db, ["RELIANCE", "TCS", "INFY"])
        print("resolve_symbols_to_yahoo:", y_map)
        assert y_map == {"RELIANCE": "RELIANCE.NS", "TCS": "TCS.NS", "INFY": "INFY.NS"}

        # ── 3. RSS Polling (Static + Dynamic) ────────────────────────────
        _banner("3. RSS Feeds (Static Tier 1 & 2 + Dynamic Ticker News)")
        poll_res = await poll_rss_feeds(db, tiers=[1, 2], symbols=["RELIANCE", "TCS", "HDFCBANK", "INFY"])
        print("poll_rss_feeds(tiers=[1,2]):", json.dumps(poll_res, indent=2))
        assert poll_res["feeds_polled"] > 0

        # Second poll immediately to exercise conditional HTTP (ETag / 304) if supported
        poll_res2 = await poll_rss_feeds(db, feed_ids=["IN-RSS-07", "IN-RSS-08"])
        print("Second conditional poll (IN-RSS-07, IN-RSS-08):", json.dumps(poll_res2, indent=2))

        news = await fetch_ticker_news(db, ["RELIANCE", "HDFCBANK"], time_window="7d")
        print(f"fetch_ticker_news(['RELIANCE', 'HDFCBANK'], '7d'): {len(news)} items")
        for item in news[:3]:
            print(f"  - [{item['feed_id']}] {item['published_at']} | {item['title'][:80]}")
        assert len(news) > 0, "Expected at least 1 news item for RELIANCE/HDFCBANK"

        # ── 4. Yahoo Finance Multi-Interval OHLCV ────────────────────────
        _banner("4. Yahoo Finance Multi-Interval OHLCV Fetch")
        daily_rel = fetch_ohlcv(db, "RELIANCE.NS", period="3mo", interval="1d")
        daily_tcs = fetch_ohlcv(db, "TCS.NS", period="3mo", interval="1d")
        daily_idx = fetch_ohlcv(db, "^NSEI", period="3mo", interval="1d")
        intra_rel = fetch_ohlcv(db, "RELIANCE.NS", period="5d", interval="15m")
        weekly_rel = fetch_ohlcv(db, "RELIANCE.NS", period="6mo", interval="1wk")
        quote_rel = get_latest_quote(db, "RELIANCE.NS")

        print("RELIANCE.NS 1d (3mo):", daily_rel)
        print("^NSEI       1d (3mo):", daily_idx)
        print("RELIANCE.NS 15m (5d):", intra_rel)
        print("RELIANCE.NS 1wk (6mo):", weekly_rel)
        print("RELIANCE.NS quote:", quote_rel)

        assert daily_rel["bars_fetched"] >= 40
        assert daily_idx["bars_fetched"] >= 40
        assert intra_rel["bars_fetched"] >= 10
        assert weekly_rel["bars_fetched"] >= 15

        # Verify intraday limit guard
        limit_caught = False
        try:
            fetch_ohlcv(db, "RELIANCE.NS", period="1mo", interval="1m")
        except ValueError as exc:
            limit_caught = True
            print("Intraday limit guard verified:", exc)
        assert limit_caught, "Expected ValueError for 1m interval with 1mo period"

        # ── 5. Quantitative Formulas (All 5 Categories) ──────────────────
        _banner("5. Quantitative Formulas & Strict JSON Serialization")
        bars_rel = list(reversed(get_stored_ohlcv(db, "RELIANCE.NS", interval="1d", limit=100)))
        bars_tcs = list(reversed(get_stored_ohlcv(db, "TCS.NS", interval="1d", limit=100)))
        bars_idx = list(reversed(get_stored_ohlcv(db, "^NSEI", interval="1d", limit=100)))

        closes = [b["close"] for b in bars_rel]
        highs = [b["high"] for b in bars_rel]
        lows = [b["low"] for b in bars_rel]
        volumes = [float(b["volume"]) for b in bars_rel]
        bench_closes = [b["close"] for b in bars_idx]
        tcs_closes = [b["close"] for b in bars_tcs]

        rets = simple_return(closes)
        lrets = log_return(closes)
        bench_rets = simple_return(bench_closes)

        # Cat 1
        zs = z_score(closes, window=20)
        beta_res = linear_regression_beta(rets, bench_rets)
        spread_res = ols_spread(closes, tcs_closes)
        hl_res = half_life_mean_reversion(spread_res["spread"])

        # Cat 2
        ann_vol = annualized_volatility(rets, periods_per_year_for_interval("1d"))
        ewma_vol = ewma_volatility(rets)
        tr = true_range(highs, lows, closes)
        atr_res = average_true_range(highs, lows, closes)
        sr = sharpe_ratio(rets)
        so = sortino_ratio(rets)
        mdd = max_drawdown(closes)

        # Cat 3
        ema20 = ema(closes, 20)
        mom = momentum(closes, 10)
        rsi_res = rsi(closes, 14)
        macd_res = macd(closes)
        bb_res = bollinger_bands(closes)
        rvol_res = relative_volume(volumes)

        # Cat 4
        kelly_res = kelly_criterion(0.55, 1.5, fraction=0.5)
        pos_size = volatility_target_position_size(1_000_000, 0.15, ann_vol, closes[-1])
        vwap_res = vwap(closes, volumes)
        is_res = implementation_shortfall(closes[-1], [closes[-1] * 1.001], [50], 100)

        # Cat 5
        mp_res = microprice(1300.0, 1300.5, 500.0, 300.0)
        obi_res = order_book_imbalance(500.0, 300.0)

        all_ind = compute_all_indicators(
            prices=closes,
            high=highs,
            low=lows,
            close=closes,
            volumes=volumes,
            benchmark_prices=bench_closes,
        )

        # Strict JSON test (no NaN / Infinity allowed)
        strict_json = json.dumps(sanitize_json({
            "cat1": {"simple_ret_last": rets[-1], "log_ret_last": lrets[-1], "z": zs, "beta": beta_res, "spread_z": spread_res["spread_z_score"], "half_life": hl_res},
            "cat2": {"ann_vol": ann_vol, "ewma_vol_last": ewma_vol[-1], "tr_last": tr[-1], "atr": atr_res["atr"], "sharpe": sr, "sortino": so, "mdd": mdd},
            "cat3": {"ema20_last": ema20[-1], "mom": mom["momentum"], "vol_scaled_mom": mom["vol_scaled_momentum"], "rsi": rsi_res["rsi"], "macd": macd_res["macd_line"], "bb_pct_b": bb_res["%b"], "rvol": rvol_res["rvol"]},
            "cat4": {"kelly": kelly_res, "pos_size": pos_size, "vwap": vwap_res["vwap"], "is": is_res},
            "cat5": {"microprice": mp_res, "obi": obi_res},
        }), indent=2, allow_nan=False)
        print("Formula suite summary (strict JSON):\n", strict_json)
        assert "rsi" in all_ind and "beta" in all_ind

        # ── 6. SQLite Read-Only SQL & Mutation Guard ─────────────────────
        _banner("6. Read-Only SQL & Mutation Guard")
        sql_rows = db.run_readonly_sql(
            """
            WITH bar_counts AS (
                SELECT symbol, interval, COUNT(*) AS bars, MAX(close) AS max_close
                FROM ohlcv_bars
                GROUP BY symbol, interval
            )
            SELECT * FROM bar_counts ORDER BY bars DESC
            """
        )
        print("CTE SQL result:", json.dumps(sql_rows, indent=2))
        assert len(sql_rows) >= 4

        for bad_sql in [
            "DROP TABLE instruments",
            "INSERT INTO verdicts (symbol) VALUES ('X')",
            "SELECT 1; DELETE FROM ohlcv_bars",
        ]:
            rejected = False
            try:
                db.run_readonly_sql(bad_sql)
            except ValueError:
                rejected = True
            assert rejected, f"Mutation query was NOT rejected: {bad_sql}"
        print("All mutation SQL attempts rejected cleanly.")

        # ── 7. Snapshot & Verdict Persistence ────────────────────────────
        _banner("7. Indicator Snapshot & Verdict Persistence")
        snap_res = save_indicator_snapshot(db, "RELIANCE.NS", "1d/3mo", sanitize_json(all_ind))
        verdict_res = save_verdict(
            db,
            symbol="RELIANCE",
            timeframe="1d/3mo",
            verdict="HOLD",
            confidence=0.68,
            reasoning="E2E verification verdict backed by computed indicators and news timestamps.",
            formula_outputs=sanitize_json({
                "rsi": rsi_res["rsi"],
                "atr": atr_res["atr"],
                "beta": beta_res["beta"],
                "vwap": vwap_res["vwap"],
            }),
            news_citations=[
                {
                    "feed_id": news[0]["feed_id"],
                    "title": news[0]["title"],
                    "published_at": news[0]["published_at"],
                    "link": news[0]["link"],
                }
            ],
            position_context="new_trade",
        )
        print("Saved snapshot:", snap_res)
        print("Saved verdict:", verdict_res)
        assert len(get_indicator_snapshots(db, "RELIANCE.NS")) == 1
        assert len(get_verdicts(db, "RELIANCE")) == 1

        # ── 8. MCPServer Registration Check ──────────────────────────────
        _banner("8. MCPServer Tools, Prompts & Resources Check")
        from tbot.server import mcp

        tools = await mcp.list_tools()
        prompts = await mcp.list_prompts()
        resources = await mcp.list_resources()
        print(f"Registered MCP tools ({len(tools)}):", [t.name for t in tools])
        print(f"Registered MCP prompts ({len(prompts)}):", [p.name for p in prompts])
        print(f"Registered MCP resources ({len(resources)}):", [str(r.uri) for r in resources])
        assert len(tools) >= 28
        assert len(prompts) == 3
        assert len(resources) == 3

        # Invoke a tool through MCPServer directly
        tool_out = await mcp.call_tool("calc_rsi", {"prices": closes})
        print("mcp.call_tool('calc_rsi') succeeded, output len:", len(str(tool_out)))

    _banner("ALL E2E VERIFICATION CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
