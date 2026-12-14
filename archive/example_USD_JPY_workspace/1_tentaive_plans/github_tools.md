# GitHub Tools — USD/JPY Trading System
### Fetchers & Analyzers Reference

---

## Fetchers
*Tools that pull raw data — economic calendar events, news articles, macro data*

| Priority | Repo | Stars | Why We Need It | Specialities |
|---|---|---|---|---|
| 1 | `fcsapi/Forex-API-Python` | ~90 | **Start here** — clean Python API for 1-year historical backfill; no scraping fragility | 25 years of historical data; filterable by currency and date range; `get_economy_calendar(symbol='USD')` — structured output, paid but reliable |
| 2 | `fizahkhalid/forex_factory_calendar_news_scraper` | ~180 | Live scheduled news fetcher once historical is done; most complete forex-specific scraper | Filters by currency (USD/JPY) and impact tier; timezone conversion built in; pre-event alerts to Discord/Telegram/webhook; Docker support |
| 3 | `alex9smith/gdelt-doc-api` | ~350 | Unscheduled macro events — BOJ intervention warnings, geopolitical news, Fed speeches | Keyword + date range search; tone timeline score directly useful for macro_narrative; free and large coverage |
| 4 | `andrevlima/economic-calendar-api` | ~120 | Backup only — use if fcsapi is unavailable or too costly | Returns JSON with economy, impact, actual, forecast, previous; simple to self-host; fragile if investing.com changes layout |
| 5 | `zrxbeijing/NewsTrader` | ~210 | Secondary macro context fetcher via GDELT; useful for filling macro_context table | Wraps GDELT into simple query class; good for regime context and historical narrative |
| 6 | `FinancialNewsAPI/financial-news-api-python` | ~300 | Live phase only — real-time streaming; not needed until Phase 2 | 50M+ articles; real-time streaming API; defer until live trading setup |

---

## Analyzers
*Tools that process and score fetched news — sentiment, behavior modeling, market reaction prediction*

| Priority | Repo | Stars | Why We Need It | Specialities |
|---|---|---|---|---|
| 1 | `AI4Finance-Foundation/FinGPT` | ~20K | **Start here** — scores every news headline with financial-domain sentiment; feeds directly into surprise_direction and macro_narrative columns | LoRA fine-tuned on financial news + tweets; outperforms ChatGPT on financial sentiment benchmarks; runs on RTX 3050 (6GB) with quantization; has FinGPT-RAG variant for pipeline integration |
| 2 | `TauricResearch/TradingAgents` | ~82K | Best agent architecture reference for the full trading system; study the Sentiment Analyst agent design before building your own | LangGraph-based; supports GLM/DeepSeek/Qwen providers; structured-output agents; persistent decision log with reflections; LangGraph checkpoint resume — mirrors your planned stack |
| 3 | `nikmcfly/MiroFish-Offline` | ~400 | Local English MiroFish — simulate how a macro event (surprise BOJ hike) propagates through public sentiment before it hits price | Neo4j + Ollama stack; fully offline; English UI; use for scenario testing around Tier 1 events |
| 4 | `666ghj/MiroFish` | ~33K | Original MiroFish — more features but Chinese UI and requires cloud APIs; use only if offline fork is insufficient | Multi-agent swarm; simulates 1000s of agents; models sentiment hour-by-hour; better for stocks/crypto than FX |

---

## Price Data Fetchers (OHLCV)
*Tools that fetch raw candle data — Open, High, Low, Close, Volume for USD/JPY*

| Priority | Repo / Library | Stars | Free? | Why We Need It | Specialities |
|---|---|---|---|---|---|
| 1 | `ranaroussi/yfinance` | ~15K | ✅ Free | **Start here** — simplest way to get USD/JPY OHLCV historically; `USDJPY=X` ticker | Daily to 1min data; up to 60 days of 1min history; pandas DataFrame output; pip install, no API key needed |
| 2 | `zeta-zetra/forexpy` | ~180 | ✅ Free | Best multi-source forex fetcher — pulls 1min from Dukascopy, HistData, and MetaTrader5 in one CLI | Supports tick, 1m, 5m, 15m, 1h, 4h, D1; output to CSV; uses 1min as base and resamples — matches your architecture exactly |
| 3 | `dukascopy_python` (PyPI) | ~400 | ✅ Free | Dukascopy has free tick + OHLCV data going back 20+ years — best source for the 1-year historical backfill | `INSTRUMENT_FX_MAJORS_USD_JPY` instrument available; returns clean OHLCV DataFrame; no account needed; tick data can be resampled to any timeframe |
| 4 | `ejtraderLabs/historical-data` | ~220 | ✅ Free | Simplest option — pre-built CSVs for USDJPY on GitHub, just read directly via URL | USDJPY available; m15, m30, h1, h4, d1 timeframes; direct pandas `read_csv` from raw GitHub URL — zero setup |
| 5 | OANDA API (`oandapyV20`) | ~600 | ✅ Free (demo) | Best for live phase — real institutional forex data feed with 1min granularity | Free demo account; `get_history` with granularity from S5 to M; bid/ask/mid candles; same API used for live execution later |
| 6 | `MetaTrader5` (Python package) | ~900 | ✅ Free | MT5 desktop app provides 1min OHLCV for USD/JPY with long history via broker connection | `copy_rates_range("USDJPY", mt5.TIMEFRAME_M1, start, end)` — returns numpy array; requires MT5 terminal running on Windows |

---

## How They Connect to Your Tables

| Tool | Feeds Into Table | What It Populates |
|---|---|---|
| `yfinance` | `price_data_1min` | Quick historical fetch; limited to 60 days of 1min — use for recent data only |
| `dukascopy_python` | `price_data_1min` | Full 1-year 1min OHLCV backfill — primary source |
| `forexpy` | `price_data_1min` | Multi-source fallback; CLI-based; good for filling gaps |
| `ejtraderLabs/historical-data` | `price_data_1min` | Pre-built CSV for quick bootstrap; coarser timeframes only |
| OANDA API | `price_data_1min` | Live candle feed — Phase 2 |
| MetaTrader5 | `price_data_1min` | Broker-quality 1min data; requires MT5 on Windows |
| `forex_factory_calendar_news_scraper` | `news_events` | date, time_jst, event_name, currency, tier, forecast, actual, previous |
| `fcsapi/Forex-API-Python` | `news_events` | Same columns — used for historical 1-year backfill |
| `andrevlima/economic-calendar-api` | `news_events` | Backup source for same columns |
| `alex9smith/gdelt-doc-api` | `news_events`, `macro_context` | macro_narrative, notes, unscheduled events |
| `zrxbeijing/NewsTrader` | `macro_context` | regime_notes, broader macro context |
| `FinancialNewsAPI` | `news_events` | Real-time event stream — live phase only |
| `FinGPT` | `news_events` | surprise_direction scoring, macro_narrative tagging |
| `TradingAgents` | `news_behavior_model`, `strategy_kb` | Sentiment analyst output; agent architecture reference |
| `MiroFish` / `MiroFish-Offline` | `macro_context` | Simulated public reaction to macro events; feeds macro_narrative and vix_level context |

---

## Quick Decision Guide

```
Need 1min OHLCV for 1-year historical backfill?
  → dukascopy_python              (best — 20+ years, free, clean)
  → forexpy                       (multi-source fallback)

Need quick recent data (last 60 days)?
  → yfinance                      (2 lines of code, no API key)

Need pre-built CSV with zero setup?
  → ejtraderLabs/historical-data  (direct pandas read_csv from GitHub)

Need live candle feed for Phase 2?
  → OANDA API                     (free demo account, institutional quality)
  → MetaTrader5                   (if broker connection available on Windows)

Need scheduled events (BOJ, Fed, CPI, NFP)?
  → forex_factory_calendar_news_scraper  (live)
  → fcsapi                               (historical backfill)

Need unscheduled events (BOJ intervention, geopolitical)?
  → gdelt-doc-api

Need to score news sentiment per headline?
  → FinGPT

Need to understand how a macro event propagates through public sentiment?
  → MiroFish-Offline (local, English)

Need agent architecture reference for the full system?
  → TradingAgents
```

---

## Notes

- **yfinance 1min limit** — only 60 days of 1min history available; use Dukascopy for the full 1-year backfill, yfinance for recent top-up
- **Dukascopy data quality** — institutional-grade tick data, free, no account needed; best source for the historical backfill; `dukascopy_python` pip package is the cleanest wrapper
- **MetaTrader5 requirement** — needs MT5 terminal running on Windows and a broker connection; powerful but adds dependency; better suited for live phase
- **OANDA demo account** — free, takes 5 minutes to set up; same API used for live execution later so worth setting up early
- **Forex Factory scraping** — FF's terms of service technically prohibit scraping; use ethically for research/personal use only; for production consider RapidAPI HorizonFX Economic Calendar as a legal alternative
- **FinGPT on local hardware** — runs on RTX 3050 (6GB) with Q4 quantization; also runs on DGX Spark GB10 for faster inference
- **MiroFish use case for FX** — primarily useful for understanding retail sentiment around major macro events (e.g. how will public react to a surprise BOJ hike?); not a primary signal for USD/JPY but useful context
- **TradingAgents** — research tool, not live trading; use as architecture and agent design reference

---
