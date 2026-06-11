# t-bot

An async, dependency-injected Python foundation for an AI-assisted trading system.
The bot currently collects, deduplicates, and persists market news on a schedule,
and exposes control through a Discord bot. It is the groundwork for a larger
**USD/JPY trading system powered by an AI memory layer (Hindsight)** — see
[Vision & Roadmap](#vision--roadmap).

---

## What it does today

- **Market-news collection** — queries a self-hosted [SearXNG](https://searxng.org)
  metasearch instance for news about watched symbols, biased toward Indian market
  outlets (Moneycontrol, NDTV Profit, Economic Times, …) plus a global fallback.
- **Deduplication** — drops exact and near-duplicate stories using URL/content
  hashes and a MinHash (Jaccard) similarity check, scoped per symbol.
- **Persistence** — stores watched symbols and unique articles in SQLite
  (`aiosqlite`), with fingerprints kept for future dedup runs.
- **Scheduling** — re-collects news for every active symbol on a cron schedule
  (APScheduler), and runs once at startup.
- **Discord control** — mention the bot to pick symbols and check status
  (`@bot pick SBI`, `@bot ping`, `@bot help`).
- **Structured logging & graceful shutdown** — shared logger and a shutdown
  coordinator wired once at the composition root.

---

## Architecture

The codebase follows a strict dependency-injection pattern (see
`.cursor/rules/python-service-di.mdc`): **`src/index.py` is the only composition
root**. It constructs every client, repository, and service and wires them
together. Services never build their own cross-cutting dependencies.

```
src/
├── index.py                     # composition root — wires everything
├── common/                      # shared infra (no business logic)
│   ├── database.py              # aiosqlite connection wrapper
│   ├── settings.py              # pydantic-settings env config
│   └── shutdown.py              # graceful shutdown coordinator
└── services/
    ├── news/                    # SearXNG news capability
    │   ├── service.py           # orchestration
    │   ├── client.py            # SearXNG HTTP client
    │   ├── sources.py           # market-news outlets + query plans
    │   ├── dedup.py             # MinHash near-duplicate detection
    │   ├── repository.py        # SQLite schema + persistence
    │   ├── scheduler.py         # APScheduler cron runner
    │   └── types.py             # pydantic data contracts
    ├── discord/                 # Discord bot + Typer-style command runner
    └── logger/                  # structured logging
```

### Runtime flow

```mermaid
flowchart LR
    DC["Discord<br/>(@bot pick SYMBOL)"] --> NS[NewsService]
    CR["Cron<br/>(APScheduler)"] --> NS
    NS --> SX["SearXNG client"]
    SX --> NS
    NS --> DD["Deduplicator<br/>(MinHash)"]
    DD --> NS
    NS --> RP["NewsRepository"]
    RP --> DB[("SQLite")]
```

---

## Quick start

### 1. Prerequisites

- Python **3.13+**
- [uv](https://docs.astral.sh/uv/) (recommended) for dependency management
- Docker (for the SearXNG + Valkey backend)

### 2. Start the search backend

```bash
docker compose up -d
```

This launches SearXNG on `http://localhost:8080` (JSON output enabled) backed by
Valkey.

### 3. Configure environment

```bash
cp .env.example .env
```

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `development` | Environment label |
| `LOG_LEVEL` | `info` | Logging verbosity |
| `DISCORD_BOT_TOKEN` | _(empty)_ | Discord token; leave empty to run cron-only |
| `SQLITE_DB_PATH` | `data/t_bot.db` | SQLite file (relative to project root or absolute) |
| `SEARXNG_BASE_URL` | `http://localhost:8080` | SearXNG instance URL |
| `NEWS_CRON` | `* * * * *` | 5-field cron for news collection |
| `NEWS_TIME_RANGE` | `week` | SearXNG time window (`day`/`week`/`month`/`year`) |
| `NEWS_DEDUP_LOOKBACK_DAYS` | `30` | Days of fingerprints compared for dedup |

### 4. Install & run

```bash
uv sync
uv run dev
```

Without a Discord token the process stays alive and runs news collection on the
cron schedule. With a token set, it also connects the Discord bot.

### Discord commands

| Command | Description |
|---|---|
| `@bot pick <SYMBOL>` | Track a symbol and fetch its market news (e.g. `@bot pick SBI`) |
| `@bot ping` | Check connectivity |
| `@bot help` | List commands |

---

## Vision & Roadmap

`t-bot` is the execution shell for a single-pair (**USD/JPY**) trading system that
learns from a year of structured history before risking capital. The full
motivation, architecture, and planning live in
[`example_USD_JPY_workspace/`](example_USD_JPY_workspace/):

- [`Motivation.md`](example_USD_JPY_workspace/Motivation.md) — goals, environments, and the before-live pipeline
- [`1_tentaive_plans/higher_level_planning.md`](example_USD_JPY_workspace/1_tentaive_plans/higher_level_planning.md) — the master phased plan
- [`1_tentaive_plans/github_tools.md`](example_USD_JPY_workspace/1_tentaive_plans/github_tools.md) — evaluated data fetchers & news analyzers
- [`1_tentaive_plans/tables_needed_V1.md`](example_USD_JPY_workspace/1_tentaive_plans/tables_needed_V1.md) / [`V2`](example_USD_JPY_workspace/1_tentaive_plans/tables_needed_V2.md) — data model for every pipeline step
- [`working_plans/news/`](example_USD_JPY_workspace/working_plans/news/) — news ingestion, classification & enrichment design

The system runs across two environments:

```mermaid
stateDiagram-v2
    state "Phase 1 — Before Live Trading" as P1 {
        [*] --> Collect: 1y historical data
        Collect --> Model: news + price behavior models
        Model --> Prime: Hindsight priming
        Prime --> Backtest: walk-forward validation
    }
    state "Phase 2 — After Live Trading" as P2 {
        [*] --> Execute: live trades
        Execute --> Ingest: real-time feed
        Ingest --> Learn: retain + reflect
        Learn --> Execute: update mental models
    }
    P1 --> P2: Go / No-Go passed
```

### Further steps (Phase 1 drilling order)

The next milestones, in build order, are drawn directly from the plans:

1. **News data & schema** *(current focus)* — build the `news_events` table:
   economic-calendar events for USD & JPY, tier classification, surprise
   magnitude/direction, and post-release pip reactions (15m / 1h / 4h).
2. **Price data & schema** — `price_data` base table from 1-minute OHLCV
   (Dukascopy / yfinance / OANDA), session labeling, ATR, and multi-timeframe
   resampling.
3. **Macro context** — `macro_context` daily snapshot: DXY, Nikkei, VIX, US/JP
   10Y yield spread, BOJ balance sheet, macro-regime labels.
4. **News behavior model** — derive `news_behavior_model`: average pip move per
   event/tier/surprise, sustained vs reversal rates, session variance.
5. **Price behavior model** — `session_volatility_profile`: per-session range,
   volatility thresholds, trend-vs-range bias.
6. **Strategy definition** — `strategy_setups`: entry/SL/TP, confluence
   requirements, invalidation, and risk parameters for the single tradable setup.
7. **Hindsight priming** — load a year of structured experiences into memory
   banks (`news_memory`, `price_behavior`, `strategy_kb`, `macro_regime`).
8. **Mental-model generation** — run Reflect to synthesize beliefs, then
   human-validate each generated model.
9. **Backtesting & validation** — walk-forward backtest, segment by
   session / tier / regime / volatility, and confirm memory-assisted decisions
   beat a no-memory baseline before any Go/No-Go decision.

**Tooling under evaluation:** price fetchers (`dukascopy_python`, `yfinance`,
OANDA), news fetchers (Forex Factory scraper, `fcsapi`, GDELT), and analyzers
(`FinGPT` for sentiment, `TradingAgents` as an architecture reference).

> Phase 2 (live execution, continuous ingestion, and automated learning loops)
> is intentionally deferred until Phase 1 validation passes.

---

## Development

```bash
uv run ruff check src     # lint
uv run ruff format src    # format
```

Conventions: full type hints on public APIs, Pydantic models for data contracts,
and protocols only when an abstraction is genuinely needed (see the DI rule).
