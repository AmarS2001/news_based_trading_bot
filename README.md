# tbot — Indian Equity (NSE) Quantitative Research & Verdict MCP Server

An MCP (Model Context Protocol) server and agentic research workflow built with the official Python `mcp` SDK (`MCPServer`) for **Indian equity & ETF (NSE) quantitative screening, portfolio sizing, evidence-backed verdict persistence, and post-hoc self-tuning**.

> **Disclaimer:** `tbot` is strictly for **research and decision-support only**. It does not provide financial advice or execute live orders.

---

## How `tbot` Works

`tbot` combines deterministic quantitative math, Indian financial news/corporate-filing ingestion, SQLite persistence, and an empirical self-correction loop:

1. **NSE Instrument Master & Watchlists (`instruments.py`, `config.py`):**
   - Downloads and caches the Upstox NSE instrument dump (`NSE.json.gz`, ~50k instruments) into SQLite.
   - Maps NSE trading symbols & ISINs to Yahoo Finance tickers (`<SYMBOL>.NS`) and exposes curated watchlists covering **Nifty 500** (`nifty50`, `niftynext50`, `niftymidcap150`, `niftysmallcap250` / `nextnifty250`, `nifty500`, `all`).
2. **Multi-Tier News & NSE Corporate Filings (`rss_feeds.py`):**
   - Polls **22 Indian market RSS sources** across 4 tiers (Regulators SEBI/RBI/NSE/BSE, financial wires Moneycontrol/ET/Livemint, analysis blogs, and macro/policy digests) with conditional HTTP (`ETag` / `If-Modified-Since`) and IST timestamp normalization.
   - Dynamically queries ticker-specific news via Google News India (`IN-RSS-05`), Yahoo Finance (`IN-RSS-06`), and live NSE Corporate Announcements (`IN-RSS-03`) to catch stake sales, order wins, FDA inspections, and regulatory actions.
3. **OHLCV Caching & Data Hygiene (`yahoo_finance.py`, `db.py`):**
   - Batch-fetches multi-interval OHLCV bars (`1m` to `1mo`) normalized to `Asia/Kolkata` (IST).
   - Enforces calendar-date deduplication (`MAX(volume)` per date) to prevent duplicate Yahoo timestamps or partial pre-open bars from corrupting indicators, plus a `>35%` 1-day jump/drop corporate-action spike guard.
4. **Quantitative Indicators, Liquidity Gate & Portfolio Allocation (`indicators.py`):**
   - Computes **RSI(14)**, **MACD(12,26,9)**, **Bollinger Bands(20,2)**, **ATR(14)**, **EMA(20/50)**, **10d Momentum**, **RVOL(20)**, **Annualized Volatility** (Standard & EWMA), **Sharpe**, **Sortino**, **Max Drawdown**, **Z-Score**, **Beta/OLS Spread/Half-Life**, **Microprice/OBI**, and **20-day Liquidity Profile** (`is_liquid` gate checking median turnover, volume, zero-volume days, and circuit locks).
   - Allocates integer-share INR portfolios via `allocate_portfolio` (inverse-volatility weighting, per-name weight caps, and cash buffer reservation).
5. **Evidence-Backed Verdicts & Post-Hoc Self-Tuning (`verdicts.py`, `.agents/skills/`):**
   - Persists `BUY` / `HOLD` / `SELL` verdicts with exact indicator snapshots and verbatim news/filing citations in SQLite (`verdicts` table).
   - Audits realized `T+1` and cumulative excess returns vs `^NSEI` using `.agents/skills/tbot-self-tune/scripts/evaluate_verdicts.py`, writing honest accuracy & Brier calibration scores into `verdict_evaluations` and `self_tuning_runs`, and capturing empirical rules in `learnings.md`.

---

## Architecture Diagram

```mermaid
flowchart TB
    subgraph EXT["External Market & Portfolio Sources"]
        UPSTOX["Upstox NSE Master (NSE.json.gz)"]
        YF["Yahoo Finance OHLCV & Quotes (IST)"]
        RSS["22 Tier 1-4 RSS Feeds & NSE Filings"]
        GROWW["Groww Reports (Holdings, MF, PnL)"]
    end

    subgraph MCP["tbot MCPServer (STDIO - 41 Tools, 3 Prompts, 3 Resources)"]
        SERVER["server.py (JSON-RPC / stderr Logs)"]
        INST["instruments.py (Nifty 500 Watchlists & ISIN Map)"]
        OHLCV["yahoo_finance.py (Multi-Interval Bar Fetcher)"]
        NEWS["rss_feeds.py (ETag Poll & Ticker Filings)"]
        QUANT["indicators.py (Data Hygiene, Liquidity Gate, Quant & Sizing)"]
        VERD["verdicts.py (Snapshots & Atomic Verdict Batch)"]
        SERVER --> INST
        SERVER --> OHLCV
        SERVER --> NEWS
        SERVER --> QUANT
        SERVER --> VERD
    end

    subgraph DB["SQLite WAL Store (tbot.db)"]
        T_INST[("instruments")]
        T_BARS[("ohlcv_bars")]
        T_NEWS[("news_items & rss_feeds")]
        T_SNAP[("indicator_snapshots & verdicts")]
        T_TUNE[("verdict_evaluations & self_tuning_runs")]
    end

    subgraph AGENT["Agent Workflows & Self-Tuning Loop"]
        VERDICT_SKILL["/verdict SOP (verdict/SKILL.md)"]
        GROWW_SCRIPT["read_groww_reports.py"]
        EVAL_SKILL["/tbot-self-tune SOP & evaluate_verdicts.py"]
        MANUAL["learnings.md (Calibrated Rules & Microstructure)"]
    end

    UPSTOX --> INST --> T_INST
    YF --> OHLCV --> T_BARS
    RSS --> NEWS --> T_NEWS

    T_INST --> QUANT
    T_BARS --> QUANT
    QUANT --> VERD --> T_SNAP

    GROWW --> GROWW_SCRIPT --> VERDICT_SKILL
    MANUAL --> VERDICT_SKILL
    T_TUNE --> VERDICT_SKILL
    VERDICT_SKILL <-->|"MCP STDIO"| SERVER

    T_SNAP --> EVAL_SKILL
    T_BARS --> EVAL_SKILL
    EVAL_SKILL --> T_TUNE
    EVAL_SKILL -->|"Update Empirical Rules"| MANUAL

    classDef ext fill:#1e293b,stroke:#38bdf8,color:#f8fafc
    classDef mcp fill:#0f172a,stroke:#22c55e,color:#f8fafc
    classDef db fill:#172554,stroke:#a855f7,color:#f8fafc
    classDef agent fill:#31102f,stroke:#f59e0b,color:#f8fafc

    class UPSTOX,YF,RSS,GROWW ext
    class SERVER,INST,OHLCV,NEWS,QUANT,VERD mcp
    class T_INST,T_BARS,T_NEWS,T_SNAP,T_TUNE db
    class VERDICT_SKILL,GROWW_SCRIPT,EVAL_SKILL,MANUAL agent
```

---

## Project Structure

```text
tbot/
├── pyproject.toml                        # uv / PEP 621 metadata & dependencies (Python >=3.14)
├── requirements.txt                      # Pinned pip-compatible requirements
├── uv.lock                               # Locked dependency graph
├── .env.example                          # Environment variable template
├── .gitignore                            # Excludes .venv, *.db, __pycache__, .env
├── README.md                             # Project documentation & setup guide
├── learnings.md                          # Empirical NSE market field manual & audit lessons
├── prompt.md                             # Standalone equity research prompt template
├── scripts/
│   └── verify_e2e.py                     # End-to-end verification script
├── .agents/
│   ├── plugins/tbot/
│   │   ├── plugin.json                   # Agent plugin manifest
│   │   └── mcp_config.json               # MCP server launch configuration
│   └── skills/
│       ├── verdict/
│       │   ├── SKILL.md                  # /verdict SOP (anti-hallucination, Groww audit, sizing)
│       │   └── scripts/
│       │       └── read_groww_reports.py # Zero-dependency Excel parser for Groww holdings/P&L
│       └── tbot-self-tune/
│           ├── SKILL.md                  # /tbot-self-tune post-hoc audit & calibration SOP
│           └── scripts/
│               └── evaluate_verdicts.py  # Realized outcome scorer vs deduplicated OHLCV & ^NSEI
└── src/tbot/
    ├── __init__.py
    ├── config.py                         # Constants, 22-feed RSS registry, Nifty 500 watchlists
    ├── db.py                             # SQLite WAL persistence + read-only SQL executor
    ├── instruments.py                    # Upstox NSE.json.gz sync, search, lookup & mapping
    ├── yahoo_finance.py                  # Multi-interval OHLCV & quote fetcher (IST normalized)
    ├── rss_feeds.py                      # Static (Tier 1–4) + Dynamic RSS & NSE filings fetcher
    ├── indicators.py                     # Quantitative technical, risk, liquidity & sizing formulas
    ├── verdicts.py                       # Snapshot & batch verdict persistence
    └── server.py                         # MCPServer entrypoint (41 tools, 3 prompts, 3 resources)
```

---

## 1. Installation & Setup

### Prerequisites
- Python `>=3.14`
- [`uv`](https://docs.astral.sh/uv/) (recommended) or `pip`

### Install Dependencies

Using `uv`:

```bash
git clone <YOUR_REPO_URL> tbot
cd tbot
uv sync
cp .env.example .env   # Optional: customise DB path, risk-free rate, equity
```

Or using `pip`:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
```

---

## 2. Initial Data Sync (NSE Instruments & Tier 1/2 RSS Feeds)

Pre-populate `tbot.db` from the CLI (or let the LLM invoke `sync_nse_instruments` and `poll_rss_feeds` on first run):

```bash
.venv/bin/python -c "
import asyncio
from tbot.db import Database
from tbot.instruments import sync_nse_instruments
from tbot.rss_feeds import poll_rss_feeds

async def init():
    db = Database()
    inst = await sync_nse_instruments(db)
    print('Instruments synced:', inst)
    rss = await poll_rss_feeds(db, tiers=[1, 2])
    print('RSS feeds polled:', rss)

asyncio.run(init())
"
```

---

## 3. Running & Registering the MCP Server

The server communicates over **STDIO** (`tbot` script entrypoint or `.venv/bin/tbot`). All logs are routed strictly to `stderr` so `stdout` carries only valid MCP JSON-RPC frames.

### MCP Client Config (Claude Desktop / Cursor / Antigravity)

```json
{
  "mcpServers": {
    "tbot": {
      "command": "/path/to/tbot/.venv/bin/tbot",
      "args": [],
      "env": {
        "TBOT_DB_PATH": "/path/to/tbot/tbot.db",
        "TBOT_RISK_FREE_RATE": "0.065",
        "TBOT_ACCOUNT_EQUITY": "1000000",
        "TBOT_LOG_LEVEL": "INFO"
      }
    }
  }
}
```

Or using `uv`:

```bash
uv --directory /path/to/tbot run tbot
```

---

## 4. MCP Capabilities (`41` Tools, `3` Prompts, `3` Resources)

### Tools
- **NSE Instruments (`5`):** `sync_nse_instruments`, `search_instruments`, `lookup_instrument`, `get_watchlist`, `resolve_symbols_to_yahoo`
- **Yahoo Finance OHLCV (`4`):** `fetch_ohlcv`, `fetch_multiple_ohlcv`, `get_stored_ohlcv`, `get_latest_quote`
- **RSS News & Filings (`3`):** `poll_rss_feeds`, `fetch_ticker_news`, `get_fresh_market_news`
- **Quantitative Math & Portfolio Sizing (`24`):**
  - Composite suites: `compute_indicators`, `compute_indicators_batch`
  - Returns & Stat-Arb: `calc_returns`, `calc_z_score`, `calc_beta`, `calc_ols_spread`, `calc_half_life`
  - Volatility & Risk: `calc_volatility`, `calc_atr`, `calc_sharpe_sortino`, `calc_max_drawdown`
  - Momentum, Trend & Depth: `calc_ema`, `calc_momentum`, `calc_rvol`, `calc_liquidity`, `calc_rsi`, `calc_macd`, `calc_bollinger`, `calc_vwap`
  - Sizing & Execution: `calc_kelly`, `calc_position_size`, `allocate_portfolio`, `calc_implementation_shortfall`, `calc_microprice`
- **SQLite Analytics & Verdicts (`5`):** `save_trading_verdict`, `save_trading_verdicts_batch`, `get_verdicts`, `get_indicator_snapshots`, `run_readonly_sql` (`SELECT`/`WITH`/`EXPLAIN` only)

### Prompts & Resources
- **Prompts (`3`):** `trading_analysis`, `stock_screener`, `pairs_analysis`
- **Resources (`3`):** `tbot://schema`, `tbot://feeds`, `tbot://watchlists`

### SQLite Tables
- `instruments`, `ohlcv_bars`, `rss_feeds`, `news_items`, `indicator_snapshots`, `verdicts`, `verdict_evaluations`, `self_tuning_runs`

---

## 5. Agent Skills & Helper Scripts

- **`/verdict` (`.agents/skills/verdict/SKILL.md`):** Evidence-backed pre-market/intraday screening SOP integrating `learnings.md`, `self_tuning_runs`, Groww portfolio holdings, liquidity gates, corporate-action spike checks, and `2×ATR` stops.
  - Parse local Groww Excel exports (`Stocks_Holdings_Statement_*.xlsx`, MF holdings, P&L, order history):
    ```bash
    .venv/bin/python .agents/skills/verdict/scripts/read_groww_reports.py
    ```
- **`/tbot-self-tune` (`.agents/skills/tbot-self-tune/SKILL.md`):** Post-session grading of stored verdicts against realized deduplicated NSE closes and `^NSEI`:
  ```bash
  .venv/bin/python .agents/skills/tbot-self-tune/scripts/evaluate_verdicts.py \
    --max-date YYYY-MM-DD --fetch --save-run "audit_YYYYMMDD"
  ```

---

## 6. End-to-End Verification

Run the end-to-end verification suite (tests Upstox `NSE.json.gz` sync, RSS feeds, Yahoo Finance OHLCV, quantitative formulas, SQLite read-only enforcement, verdict persistence, and `MCPServer` registration):

```bash
.venv/bin/python scripts/verify_e2e.py
```
