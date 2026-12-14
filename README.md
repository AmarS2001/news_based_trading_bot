# tbot — Indian Equity (NSE) Trading Research MCP Server

An MCP (Model Context Protocol) server built with the official Python `mcp` SDK (`MCPServer`) that powers an LLM-driven **Indian equity (NSE) trading research and suggestion assistant**.

> **Disclaimer:** `tbot` is strictly for **research and decision-support only**. It does not provide financial advice or execute live orders.

---

## Architecture & Project Structure

```text
tbot/
├── pyproject.toml            # uv / PEP 621 project metadata & dependencies
├── requirements.txt          # Pinned pip-compatible requirements export
├── .env.example              # Environment variable template
├── README.md                 # Setup, sync & MCP client configuration guide
├── scripts/
│   └── verify_e2e.py         # End-to-end verification script
└── src/tbot/
    ├── __init__.py
    ├── config.py             # Constants, 22-feed RSS registry, Nifty 50 / Next 50 watchlists
    ├── db.py                 # SQLite WAL persistence + safe read-only SQL interface
    ├── instruments.py        # Upstox NSE.json.gz sync, search, lookup & ticker mapping
    ├── yahoo_finance.py      # Multi-interval OHLCV & quote fetcher (IST normalized)
    ├── rss_feeds.py          # Static (Tier 1–4) + Dynamic RSS ingestion with ETag/Last-Modified
    ├── indicators.py         # Deterministic quantitative & technical math (25+ formulas)
    ├── verdicts.py           # Indicator snapshot & BUY/HOLD/SELL verdict persistence
    └── server.py             # MCPServer entrypoint (STDIO transport, logs strictly to stderr)
```

---

## 1. Installation & Setup

### Prerequisites
- Python `>=3.15` (managed automatically by `uv`)
- [`uv`](https://docs.astral.sh/uv/)

### Install Dependencies

Using `uv` (recommended):

```bash
cd /Users/amarssajjanshetty/workfolder3/tbot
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

You can pre-populate `tbot.db` from the CLI before launching your MCP client (or let the LLM invoke `sync_nse_instruments` and `poll_rss_feeds` on first run):

```bash
uv run python -c "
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

The server communicates over **STDIO** (`tbot` script entrypoint or `uv --directory ... run tbot`). All logs are routed to `stderr` so `stdout` carries only valid MCP JSON-RPC frames.

### Claude Desktop (`~/Library/Application Support/Claude/claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "tbot": {
      "command": "uv",
      "args": [
        "--directory",
        "/Users/amarssajjanshetty/workfolder3/tbot",
        "run",
        "tbot"
      ],
      "env": {
        "TBOT_DB_PATH": "/Users/amarssajjanshetty/workfolder3/tbot/tbot.db",
        "TBOT_RISK_FREE_RATE": "0.065",
        "TBOT_ACCOUNT_EQUITY": "1000000",
        "TBOT_LOG_LEVEL": "INFO"
      }
    }
  }
}
```

### Cursor (`.cursor/mcp.json` or Global MCP Settings)

```json
{
  "mcpServers": {
    "tbot": {
      "command": "/Users/amarssajjanshetty/workfolder3/tbot/.venv/bin/tbot",
      "args": [],
      "env": {
        "TBOT_DB_PATH": "/Users/amarssajjanshetty/workfolder3/tbot/tbot.db",
        "TBOT_RISK_FREE_RATE": "0.065",
        "TBOT_ACCOUNT_EQUITY": "1000000"
      }
    }
  }
}
```

### Antigravity / Generic MCP STDIO Client

```bash
uv --directory /Users/amarssajjanshetty/workfolder3/tbot run tbot
```

---

## 4. Available MCP Capabilities

### Tools
- **NSE Instruments:** `sync_nse_instruments`, `search_instruments`, `lookup_instrument`, `get_watchlist`, `resolve_symbols_to_yahoo`
- **Yahoo Finance OHLCV:** `fetch_ohlcv`, `fetch_multiple_ohlcv`, `get_stored_ohlcv`, `get_latest_quote`
- **RSS News:** `poll_rss_feeds` (Tier 1–4 static feeds with `ETag`/`If-Modified-Since` + HTML discovery fallback), `fetch_ticker_news` (Google News India `IN-RSS-05`, Yahoo Finance `IN-RSS-06`, NSE Corporate Announcements `IN-RSS-03`, plus cached static feeds; normalized IST + UTC timestamps)
- **Quantitative Math:** `compute_indicators` (composite suite), plus standalone tools:
  - Returns & Stat-Arb: `calc_returns`, `calc_z_score`, `calc_beta`, `calc_ols_spread`, `calc_half_life`
  - Volatility & Risk: `calc_volatility` (standard & EWMA), `calc_atr`, `calc_sharpe_sortino`, `calc_max_drawdown`
  - Momentum & Trend: `calc_ema`, `calc_momentum` (ROC + volatility-scaled), `calc_rvol`, `calc_rsi`, `calc_macd`, `calc_bollinger`
  - Execution & Sizing: `calc_vwap`, `calc_kelly`, `calc_position_size`, `calc_implementation_shortfall`
  - Microstructure: `calc_microprice` (Microprice + Order Book Imbalance)
- **SQLite Analytics & Verdicts:** `run_readonly_sql` (`SELECT`/`WITH`/`EXPLAIN` only), `save_trading_verdict`, `get_verdicts`, `get_indicator_snapshots`

### Prompts & Resources
- **Prompts:** `trading_analysis`, `stock_screener`, `pairs_analysis`
- **Resources:** `tbot://schema`, `tbot://feeds`, `tbot://watchlists`

---

## 5. End-to-End Verification

Run the end-to-end verification suite (tests live Upstox `NSE.json.gz` sync, live RSS feeds, live Yahoo Finance multi-interval OHLCV, all 25+ quantitative formulas, SQLite read-only enforcement, verdict persistence, and `MCPServer` registration):

```bash
uv run python scripts/verify_e2e.py
```
