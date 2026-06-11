# LLM-Powered Trading Bot — Architecture & Schema Design

> Status: Design proposal (v1). Targets the existing `t_bot` codebase conventions:
> dependency-injection composition root in `src/index.py`, self-contained services under
> `src/services/<name>/`, Pydantic data contracts, a single shared SQLite `Database`,
> and APScheduler-based cron. The `news` service and Discord interface already exist and
> are reused as-is.

---

## Table of contents

1. [Goals & scope](#1-goals--scope)
2. [Guiding principles](#2-guiding-principles)
3. [High-level architecture](#3-high-level-architecture)
4. [Services](#4-services)
5. [The decision pipeline (how the LLM trades)](#5-the-decision-pipeline-how-the-llm-trades)
6. [Triggering strategy (interval vs webhook vs tick)](#6-triggering-strategy)
7. [Broker data: what to fetch and how](#7-broker-data-what-to-fetch-and-how)
8. [Database schema](#8-database-schema)
9. [LLM tool surface](#9-llm-tool-surface)
10. [Safety, risk & guardrails](#10-safety-risk--guardrails)
11. [Wiring (composition root)](#11-wiring-composition-root)
12. [Configuration / settings additions](#12-configuration--settings-additions)
13. [Proposed directory layout](#13-proposed-directory-layout)
14. [Timeseries storage notes](#14-timeseries-storage-notes)
15. [Phased rollout](#15-phased-rollout)
16. [Open questions](#16-open-questions)

---

## 1. Goals & scope

Build a bot that, for one or more **watched symbols** (e.g. `SBIN`):

- Continuously collects **market news** (already done by the `news` service) as timeseries data.
- Continuously collects **market/price data** from a broker (Zerodha Kite / Groww) as timeseries data.
- Lets an **LLM read both** (news + price + derived indicators + current positions + risk limits)
  via **tool calls**, decide which **strategy** applies, and emit a **trading decision**.
- Executes that decision through the broker (with a **paper-trading** mode first), respecting
  **risk limits**.
- Runs across market hours, triggered by an **interval** and/or **price-driven events (webhook/tick)**.

### Confirmed v1 decisions

- **Asset class: equity (`EQ`) only in v1, but pluggable.** All sizing/decision/execution logic is
  routed through an **`AssetClassHandler`** seam (see [§4.1](#41-asset-class-pluggability)) so
  futures (`FUT`) and options (`CE`/`PE`) can be added later **without touching the core pipeline** —
  only a new handler + instrument rows. Nothing in the schema or services hard-codes "equity".
- **Broker: undecided → fully broker-agnostic.** The whole design talks only to the
  `BrokerClient` protocol. Zerodha is used purely as a concrete reference; Groww (or any broker)
  drops in as another implementation. No service depends on a specific broker SDK.
- **LLM cadence: gated, not fixed.** A cheap **rule-based pre-filter** decides _whether_ to call the
  LLM at all (see [§5.1](#51-the-prefilter-gate-controlling-llm-cost)), so cadence/cost adapts to
  whatever the chosen broker's data access allows rather than being locked to a fixed interval.
- **Raw ticks: persisted** to `ticks` (with a retention/rollup job), not in-memory only.

### Explicit non-goals (v1)

- No multi-account / multi-user portfolio management.
- No backtesting engine (designed for, but not built in v1 — see schema notes).
- No options-greeks modelling beyond storing OI; layered later via the asset-class handler.

---

## 2. Guiding principles

- **LLM proposes, deterministic code disposes.** The LLM never calls the broker directly.
  It outputs a structured `Decision`; a deterministic **RiskGuard** validates it; only then does
  **ExecutionService** place an order. This keeps the dangerous path auditable and testable.
- **Every service is self-contained** (`src/services/<name>/`) and wired only in `src/index.py`.
- **Program to protocols only where substitution is real.** The broker and the LLM both have
  multiple viable providers → they get `interfaces.py`. Internal-only services do not.
- **All cross-service data are Pydantic models**, never raw SDK/ORM shapes.
- **Idempotency everywhere on the write path** (decisions, orders) so retries/duplicate triggers
  can't double-fire trades.
- **Auditability**: every LLM run, tool call, risk check, and order transition is persisted.

---

## 3. High-level architecture

```mermaid
flowchart TB
    subgraph External
        BR[Broker API\nZerodha / Groww]
        SX[SearXNG]
        LLMP[LLM Provider\nOpenAI / Anthropic / local]
        WH[External webhooks\nTradingView / broker postback]
    end

    subgraph Triggers
        TS[TriggerService\ninterval + tick + webhook]
    end

    subgraph Ingestion
        NEWS[news service\n(existing)]
        MD[market_data service]
        TICK[tick stream\nKiteTicker WS]
    end

    subgraph Core
        DEC[llm DecisionService]
        RISK[RiskGuard]
        EXE[ExecutionService]
    end

    subgraph IO
        DISC[discord service\n(existing)]
        DB[(SQLite\nshared Database)]
    end

    SX --> NEWS --> DB
    BR --> MD --> DB
    BR --> TICK --> DB
    TICK --> TS
    WH --> TS
    TS -->|DecisionRequest| DEC
    DEC <-->|tool calls / reads| DB
    DEC --> LLMP
    DEC -->|Decision| RISK
    RISK -->|approved| EXE
    EXE --> BR
    EXE --> DB
    DISC <--> DB
    DISC -->|pick / status / pause| Core
```

**Data flow in one line:** _ingestion writes timeseries → a trigger fires → the LLM reads the DB
through tools → it emits a Decision → RiskGuard approves → ExecutionService places an order →
fills/positions are written back._

---

## 4. Services

| Service       | New?                                   | `interfaces.py`?     | Responsibility                                                                                                                  |
| ------------- | -------------------------------------- | -------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `news`        | exists                                 | no                   | Fetch + dedup + store market news (timeseries). Reused unchanged.                                                               |
| `logger`      | exists                                 | no                   | Structured JSON logging.                                                                                                        |
| `discord`     | exists                                 | no                   | Chat control surface (pick symbol, status, pause/resume, approve).                                                              |
| `broker`      | **new**                                | **yes**              | Abstraction over a broker (instruments, quotes, candles, orders, positions, tick stream). Zerodha + Groww implementations.      |
| `instruments` | **new**                                | no                   | Resolve a watched symbol (`SBI`) → a concrete tradable instrument (token, exchange, lot size). Maintains the instrument master. |
| `market_data` | **new**                                | no                   | Poll/stream price data via `broker`, compute candles + indicators, persist as timeseries.                                       |
| `indicators`  | **new** (or a module of `market_data`) | no                   | Pure functions to compute RSI/VWAP/ATR/SMA/MACD from candles.                                                                   |
| `llm`         | **new**                                | **yes** (LLM client) | Orchestrate a decision run: build context, expose tools, call the model, parse a structured `Decision`.                         |
| `risk`        | **new**                                | no                   | `RiskGuard`: deterministic validation of a `Decision` against `risk_limits`, positions, cooldowns.                              |
| `execution`   | **new**                                | no                   | Turn an approved `Decision` into broker orders; reconcile fills → `orders`/`positions`. Supports paper mode.                    |
| `trigger`     | **new**                                | no                   | Fan interval ticks, price-threshold events, and webhooks into idempotent `DecisionRequest`s.                                    |

> `broker` and `llm` get protocols because each has a **real second implementation**
> (Zerodha vs Groww; OpenAI vs Anthropic vs local + a fake for tests). Everything else has a
> single implementation wired once in `index.py`, so per the project rule they stay concrete.

### 4.1 Asset-class pluggability

v1 trades equity only, but futures/options must drop in later **without editing the decision,
risk, or execution core**. The seam is an **`AssetClassHandler`** protocol — the one place that
knows how a given instrument type is sized, priced, and validated. This is a justified
`interfaces.py` (multiple real implementations, swapped by DI).

```python
# services/assets/interfaces.py
class AssetClassHandler(Protocol):
    instrument_type: str            # "EQ" | "FUT" | "CE" | "PE"

    def quantity_for(self, decision: Decision, instrument: Instrument,
                     funds: AccountFunds) -> int: ...
    # equity: shares; FUT/options: multiples of lot_size

    def margin_required(self, order: OrderRequest, instrument: Instrument) -> float: ...
    # equity: notional (or SPAN-free); derivatives: SPAN+exposure

    def validate(self, decision: Decision, instrument: Instrument) -> None: ...
    # e.g. options: strike/expiry sanity; futures: lot multiples
```

- **v1 ships `EquityHandler` only.** `FuturesHandler` / `OptionsHandler` are added later as new
  classes — registered in `index.py` keyed by `instrument.instrument_type`.
- The decision pipeline always calls `handler = asset_registry[instrument.instrument_type]`; there
  are **no `if instrument_type == "EQ"` branches** anywhere in core code (Open/Closed principle).
- The schema is already asset-class-ready: `instruments` carries `instrument_type`, `lot_size`,
  `tick_size`, `expiry`, `strike`; `candles`/`ticks` carry `oi`. Adding derivatives
  needs **no migration** — just new instrument rows + a new handler.

```mermaid
flowchart LR
    DEC[DecisionService] --> REG{asset_registry\nby instrument_type}
    RISK[RiskGuard] --> REG
    EXE[ExecutionService] --> REG
    REG -->|EQ v1| EQH[EquityHandler]
    REG -. future .-> FUTH[FuturesHandler]
    REG -. future .-> OPTH[OptionsHandler]
```

---

## 5. The decision pipeline (how the LLM trades)

```mermaid
sequenceDiagram
    participant TS as TriggerService
    participant DEC as DecisionService (LLM)
    participant DB as Repositories (SQLite)
    participant M as LLM Provider
    participant RG as RiskGuard
    participant EX as ExecutionService
    participant BR as Broker

    TS->>DB: create DecisionRequest (dedupe_key)
    TS->>DEC: evaluate(request)
    DEC->>DB: load watched symbol + risk limits + open positions
    DEC->>M: chat(system+context, tools=[...])
    loop tool calls
        M-->>DEC: tool_call(get_recent_news / get_ohlc / get_indicators / ...)
        DEC->>DB: query
        DEC-->>M: tool result (recorded in decisions.tool_calls)
    end
    M-->>DEC: structured Decision (action, qty, SL, target, rationale)
    DEC->>DB: persist decisions row (output + context + tool_calls)
    DEC->>RG: validate(Decision)
    RG->>DB: update decisions.risk_passed / risk_reason
    alt approved
        RG->>EX: execute(Decision)
        EX->>BR: place_order(client_order_id idempotent)
        BR-->>EX: broker_order_id + status
        EX->>DB: persist orders / positions
    else rejected
        RG->>DB: mark request skipped (reason)
    end
```

Key points:

- The model is given **only tools**, not raw DB access. Tools are read-only except the final
  structured output. This bounds what it can do and makes every read auditable in `decisions.tool_calls`.
- The **final action is a structured output** (Pydantic-validated `Decision`), not a free-form
  order call — so malformed/hallucinated orders are rejected before they reach `risk`.
- `HOLD`/`NO_ACTION` is a first-class outcome and the expected common case.

### 5.1 The pre-filter gate (controlling LLM cost)

Because LLM cadence/cost isn't fixed (and may depend on how much/how fresh the chosen broker's
data is), a cheap **deterministic pre-filter runs before every LLM call** and decides whether the
situation is even worth asking the model about. **The LLM is only invoked when the gate opens.**

```mermaid
flowchart LR
    REQ[DecisionRequest] --> GATE{PreFilter\nrule-based, no LLM}
    GATE -->|no signal / cooldown / flat market| SKIP[record skipped\nno LLM call]
    GATE -->|signal worth evaluating| DEC[DecisionService -> LLM]
```

The pre-filter is just a set of `rule`-kind checks evaluated in-process (config-driven, no token
cost). Typical gates:

- **Cooldown / dedupe** — a decision for this symbol ran in the last `cooldown_seconds`.
- **Volatility / movement floor** — price/ATR moved less than X% since the last run → skip.
- **Fresh-input check** — no new news _and_ no notable candle/indicator change since last run → skip.
- **Indicator trip-wires** — only escalate to the LLM when something interesting happens
  (e.g. RSI crosses 30/70, price breaks a level, volume spike, a fresh high-impact headline).

This keeps LLM usage proportional to _activity_, not the clock. Each gate outcome is recorded as a
`decisions` row (`status='skipped'` + reason) so the gate itself stays auditable, and the
thresholds live in config so they're tunable without code changes. If the broker only
allows infrequent polling, the interval simply slows down and the gate does the rest — no redesign.

---

## 6. Triggering strategy

The `trigger` service supports three sources, all converging on a single idempotent
`DecisionRequest`. Use them together.

| Trigger              | Mechanism                                       | When it fires                                                | Notes                                                                        |
| -------------------- | ----------------------------------------------- | ------------------------------------------------------------ | ---------------------------------------------------------------------------- |
| **Interval**         | APScheduler cron, gated by market hours         | Every N minutes (e.g. 5m) per active symbol                  | Baseline cadence; mirrors the existing `news` scheduler pattern.             |
| **Tick threshold**   | Broker WebSocket ticks → in-process rule eval   | Price crosses a level / % move / volume spike (config rules) | Lowest latency, no external dependency. Preferred "price webhook" mechanism. |
| **External webhook** | Tiny ASGI endpoint (e.g. `aiohttp`/`starlette`) | TradingView alert or broker order postback hits an HTTP URL  | Optional. Also used for broker **order status postbacks**.                   |

**Recommended approach:** drive price-reactivity from the **broker tick stream + local
threshold rules (config)** (no public HTTP surface needed, no inbound auth headaches), and keep a **5-minute
interval** as the heartbeat. Add the external webhook endpoint only if you want TradingView-style
signals or broker postbacks.

**Idempotency & throttling:**

- Each `DecisionRequest` carries a `dedupe_key` (e.g. `{symbol}:{interval_bucket}` or
  `{symbol}:{rule_id}:{fired_minute}`) with a `UNIQUE` constraint, so duplicate triggers
  within the same window collapse to one run.
- A per-symbol **cooldown** (`risk_limits.cooldown_seconds`) prevents back-to-back LLM runs/orders.
- All triggers are **market-hours gated** (NSE 09:15–15:30 IST, configurable), plus a pre-open
  warmup window for data only.

---

## 7. Broker data: what to fetch and how

This resolves the "still needs to figure out this part" of the brief. The **broker is undecided**,
so the design is fully broker-agnostic: every row below is expressed against the `BrokerClient`
protocol. Zerodha Kite Connect is shown only as a **concrete reference** for what such an API
typically offers — Groww (or any broker) maps to the same protocol. v1 fetches **equity (`EQ`)
instruments only**, but the same calls serve futures/options once those handlers are added.

| Data                               | API                           | Cadence                 | Stored in                                |
| ---------------------------------- | ----------------------------- | ----------------------- | ---------------------------------------- |
| Instrument master                  | REST `instruments` dump       | Daily (pre-open)        | `instruments`                            |
| Live ticks (LTP, vol, bid/ask, OI) | WebSocket (broker stream)     | Streaming               | **`ticks` (persisted)** + feeds triggers |
| Quote / LTP / OHLC snapshot        | REST `quote` / `ltp` / `ohlc` | Interval (e.g. 1–5m)    | `candles` (latest), `ticks`              |
| Historical candles                 | REST `historical_data`        | On demand / backfill    | `candles`                                |
| Derived indicators                 | computed locally from candles | After each candle close | `candles.indicators` (JSON)              |
| Positions / holdings               | REST `positions` / `holdings` | After fills + periodic  | `positions`                              |
| Margins / funds                    | REST `margins`                | Periodic                | in-memory (optional snapshot later)      |
| Orders + status                    | REST `orders` + WS/postback   | Event-driven            | `orders` (status updated in place)       |

**Symbol resolution** (the missing link): a user picks `SBI` in Discord, but the broker needs an
**instrument token** + `tradingsymbol` (`SBIN`, exchange `NSE`). The `instruments` service maps
`watched_symbols.symbol` → a row in `instruments`. This is also where you decide equity vs
futures/options for the same underlying.

The `BrokerClient` protocol (in `services/broker/interfaces.py`) is the single seam:

```python
class BrokerClient(Protocol):
    async def list_instruments(self) -> list[Instrument]: ...
    async def get_quote(self, tokens: list[int]) -> list[Quote]: ...
    async def get_historical(self, token: int, interval: str,
                             frm: datetime, to: datetime) -> list[Candle]: ...
    async def place_order(self, order: OrderRequest) -> BrokerOrderAck: ...
    async def get_positions(self) -> list[BrokerPosition]: ...
    async def get_margins(self) -> AccountFunds: ...
    def stream_ticks(self, tokens: list[int]) -> AsyncIterator[Tick]: ...
```

A `PaperBrokerClient` implements the same protocol for safe testing (fills simulated against
live quotes). Live vs paper is chosen **only in `index.py`**.

---

## 8. Database schema

> **Simplified, on purpose.** v1 needs only **7 new tables** (plus the 2 that already exist).
> Audit detail that used to be separate tables (tool calls, risk checks, order events, trigger
> requests, per-indicator rows, sentiment rows) is folded into **JSON columns** on the row it
> belongs to. This keeps the model easy to read now, and any folded column can be promoted to its
> own table later if you ever need to query it heavily — without reshaping the core.

Conventions match the existing repo: SQLite, `INTEGER PRIMARY KEY AUTOINCREMENT`,
ISO/`datetime('now')` text timestamps, `UNIQUE` for dedup. Each service owns its tables via a
`_SCHEMA` in its `repository.py`, exactly like `news`.

### 8.1 The whole schema at a glance

| Table             | New?    | What it does (one line)                                                                                 |
| ----------------- | ------- | ------------------------------------------------------------------------------------------------------- |
| `watched_symbols` | exists  | The symbols we track (e.g. `SBIN`); set by Discord `pick`.                                              |
| `news_articles`   | exists  | News timeseries per symbol (+ optional `sentiment` JSON column).                                        |
| `instruments`     | **new** | Maps a symbol → a broker-tradable thing (token, exchange, type, lot size). The "SBI → tradable" bridge. |
| `candles`         | **new** | OHLCV price timeseries per interval, with indicators stored inline as JSON.                             |
| `ticks`           | **new** | Raw live ticks (persisted), used by triggers and for fine-grained history.                              |
| `decisions`       | **new** | One row per evaluation: the trigger, whether the LLM was called, its output, and the risk verdict.      |
| `orders`          | **new** | Every order we place (paper or live) and its latest status/fill.                                        |
| `positions`       | **new** | Current open position + P&L per instrument.                                                             |
| `risk_limits`     | **new** | The guardrails `RiskGuard` enforces (caps, daily-loss, cooldown).                                       |

```mermaid
erDiagram
    watched_symbols ||--o| instruments : "resolves to"
    watched_symbols ||--o{ news_articles : has
    instruments ||--o{ candles : has
    instruments ||--o{ ticks : has
    instruments ||--o{ decisions : evaluated_for
    instruments ||--o{ orders : for
    instruments ||--o{ positions : holds
    decisions ||--o{ orders : results_in
```

### 8.2 `instruments` — symbol → tradable bridge

Resolves a picked symbol into something the broker can actually trade. This is also where the
**asset-class pluggability** lives: `instrument_type` is `EQ` in v1, `FUT`/`CE`/`PE` later.

| Column                      | Type           | Notes                                                      |
| --------------------------- | -------------- | ---------------------------------------------------------- |
| `id`                        | INTEGER PK     |                                                            |
| `symbol`                    | TEXT           | app symbol, links to `watched_symbols.symbol`              |
| `broker`                    | TEXT           | which broker this token belongs to                         |
| `broker_token`              | TEXT           | instrument token used by broker API/WS                     |
| `exchange`                  | TEXT           | `NSE` / `BSE` / `NFO`                                      |
| `tradingsymbol`             | TEXT           | broker's symbol, e.g. `SBIN`                               |
| `instrument_type`           | TEXT           | `EQ` (v1) / `FUT` / `CE` / `PE` — drives the asset handler |
| `lot_size`                  | INTEGER        | order sizing (1 for equity)                                |
| `tick_size`                 | REAL           | price rounding                                             |
| `expiry` `strike`           | TEXT/REAL NULL | only used by derivatives later                             |
| `is_tradable`               | INTEGER        | default 1                                                  |
| `created_at` / `updated_at` | TEXT           |                                                            |
|                             |                | `UNIQUE(broker, exchange, tradingsymbol)`                  |

### 8.3 `candles` — price timeseries (with indicators inline)

The main price history the LLM reads. Indicators (RSI, VWAP, ATR…) are stored as a JSON blob on the
same row instead of a separate per-metric table — simpler, and they're always read together anyway.

| Column                      | Type                     | Notes                                                                             |
| --------------------------- | ------------------------ | --------------------------------------------------------------------------------- |
| `id`                        | INTEGER PK               |                                                                                   |
| `instrument_id`             | INTEGER FK → instruments |                                                                                   |
| `interval`                  | TEXT                     | `1m` / `5m` / `15m` / `1d`                                                        |
| `ts`                        | TEXT                     | candle open time, UTC                                                             |
| `open` `high` `low` `close` | REAL                     |                                                                                   |
| `volume`                    | INTEGER                  |                                                                                   |
| `oi`                        | INTEGER NULL             | open interest (for derivatives later)                                             |
| `indicators`                | TEXT NULL                | JSON, e.g. `{"rsi_14": 61.2, "vwap": 812.4, "atr_14": 5.1}`                       |
|                             |                          | `UNIQUE(instrument_id, interval, ts)`; index `(instrument_id, interval, ts DESC)` |

### 8.4 `ticks` — raw live ticks (persisted)

Streamed from the broker WebSocket. Feeds the trigger pre-filter and gives fine-grained recent
history. High volume → paired with a retention/rollup job (see [§14](#14-timeseries-storage-notes)).

| Column          | Type         | Notes                            |
| --------------- | ------------ | -------------------------------- |
| `id`            | INTEGER PK   |                                  |
| `instrument_id` | INTEGER FK   |                                  |
| `ts`            | TEXT         | receive time                     |
| `ltp`           | REAL         | last traded price                |
| `volume` `oi`   | INTEGER NULL |                                  |
| `bid` `ask`     | REAL NULL    | top of book                      |
|                 |              | index `(instrument_id, ts DESC)` |

### 8.5 `decisions` — one row per evaluation (trigger + LLM + risk)

The heart of the audit trail, collapsed into **one** table. Every time a trigger fires we write a
row. If the pre-filter skips it, the LLM columns stay empty and `status='skipped'`. If the LLM runs,
we store its output, its inputs/tool-calls as JSON, and the risk verdict — so you can always answer
"why did (or didn't) the bot act here?" from a single row.

| Column                                                | Type         | Notes                                                                     |
| ----------------------------------------------------- | ------------ | ------------------------------------------------------------------------- |
| `id`                                                  | INTEGER PK   |                                                                           |
| `instrument_id`                                       | INTEGER FK   |                                                                           |
| `symbol`                                              | TEXT         |                                                                           |
| `trigger_type`                                        | TEXT         | `interval` / `tick` / `webhook` / `manual`                                |
| `dedupe_key`                                          | TEXT         | `UNIQUE` — collapses duplicate triggers (idempotency)                     |
| `status`                                              | TEXT         | `skipped` (pre-filter) / `evaluated` / `executed` / `rejected` / `failed` |
| `strategy`                                            | TEXT NULL    | strategy key the LLM chose, e.g. `momentum_breakout`                      |
| `action`                                              | TEXT NULL    | `BUY` / `SELL` / `EXIT` / `HOLD`                                          |
| `quantity`                                            | INTEGER NULL |                                                                           |
| `order_type` `limit_price` `target_price` `stop_loss` | mixed NULL   | proposed order params                                                     |
| `confidence`                                          | REAL NULL    | 0..1                                                                      |
| `rationale`                                           | TEXT NULL    | the LLM's explanation                                                     |
| `context`                                             | TEXT NULL    | JSON snapshot of what the model saw (news/price/indicators)               |
| `tool_calls`                                          | TEXT NULL    | JSON list of tools the model invoked (audit)                              |
| `risk_passed`                                         | INTEGER NULL | 0/1; `risk_reason` explains a block                                       |
| `risk_reason`                                         | TEXT NULL    | e.g. `ok` / `max_order_value exceeded` / `cooldown`                       |
| `model`                                               | TEXT NULL    | model id + token usage if you want cost tracking                          |
| `created_at`                                          | TEXT         |                                                                           |

### 8.6 `orders` — orders placed (paper or live)

One row per order. The broker's status updates just **update this row** (latest status + fills);
no separate events table in v1. Keep a `raw` JSON if you want the last broker payload for debugging.

| Column                            | Type                        | Notes                                              |
| --------------------------------- | --------------------------- | -------------------------------------------------- |
| `id`                              | INTEGER PK                  |                                                    |
| `decision_id`                     | INTEGER FK → decisions NULL | which decision caused it                           |
| `instrument_id`                   | INTEGER FK                  |                                                    |
| `client_order_id`                 | TEXT                        | our idempotency key — `UNIQUE`                     |
| `broker_order_id`                 | TEXT NULL                   | assigned after placement — `UNIQUE`                |
| `side`                            | TEXT                        | `BUY` / `SELL`                                     |
| `order_type` `product`            | TEXT                        | `MARKET`/`LIMIT`/`SL`; `MIS`/`CNC`/`NRML`          |
| `quantity`                        | INTEGER                     |                                                    |
| `price` `trigger_price`           | REAL NULL                   |                                                    |
| `status`                          | TEXT                        | `CREATED`/`OPEN`/`COMPLETE`/`REJECTED`/`CANCELLED` |
| `filled_quantity` `average_price` | mixed                       | fill progress                                      |
| `status_message`                  | TEXT NULL                   | rejection reason etc.                              |
| `is_paper`                        | INTEGER                     | 1 = simulated                                      |
| `raw`                             | TEXT NULL                   | last broker payload (debug)                        |
| `created_at` / `updated_at`       | TEXT                        |                                                    |

### 8.7 `positions` — current holdings + P&L

| Column                          | Type       | Notes                                      |
| ------------------------------- | ---------- | ------------------------------------------ |
| `id`                            | INTEGER PK |                                            |
| `instrument_id`                 | INTEGER FK |                                            |
| `product`                       | TEXT       | `MIS` / `CNC` / `NRML`                     |
| `quantity`                      | INTEGER    | signed (negative = short)                  |
| `average_price` `last_price`    | REAL       |                                            |
| `realized_pnl` `unrealized_pnl` | REAL       | day P&L drives the daily-loss kill-switch  |
| `is_paper`                      | INTEGER    |                                            |
| `updated_at`                    | TEXT       |                                            |
|                                 |            | `UNIQUE(instrument_id, product, is_paper)` |

### 8.8 `risk_limits` — the guardrails

What `RiskGuard` checks before any order. One global row, plus optional per-symbol overrides.

| Column               | Type       | Notes                                              |
| -------------------- | ---------- | -------------------------------------------------- |
| `id`                 | INTEGER PK |                                                    |
| `symbol`             | TEXT NULL  | `NULL` = global default; set = per-symbol override |
| `max_order_value`    | REAL NULL  | cap on a single order                              |
| `max_position_value` | REAL NULL  | cap on total exposure per symbol                   |
| `max_daily_loss`     | REAL NULL  | kill-switch threshold                              |
| `cooldown_seconds`   | INTEGER    | min gap between actions per symbol                 |
| `is_active`          | INTEGER    |                                                    |
| `updated_at`         | TEXT       |                                                    |

### 8.9 Folded / deferred (kept out to stay simple)

These were separate tables in the first draft; they're **not needed for v1** and live as JSON
columns or config instead. Promote any of them to a real table later only if you query it heavily:

- **Indicators** → `candles.indicators` (JSON) instead of an `instrument_metrics` table.
- **News sentiment** → optional `sentiment` JSON column on `news_articles`.
- **Tool calls / risk checks / trigger requests** → JSON columns on `decisions`.
- **Order events** → folded into `orders` (status + `raw`).
- **Strategies registry / alert rules** → start as **config** (in code / settings / `strategies.params`);
  the chosen strategy is recorded as a text field on `decisions`.
- **Account snapshots** → optional; daily P&L can be summed from `positions` until you need history.

---

## 9. LLM tool surface

Read tools (each maps to a repository method and is logged to `decisions.tool_calls`):

| Tool                   | Args                         | Returns                                  |
| ---------------------- | ---------------------------- | ---------------------------------------- |
| `get_latest_quote`     | `symbol`                     | last price, day OHLC, volume             |
| `get_ohlc`             | `symbol, interval, lookback` | recent candles                           |
| `get_indicators`       | `symbol, interval, names[]`  | latest indicator values                  |
| `get_recent_news`      | `symbol, since, limit`       | titles/snippets (+ sentiment if present) |
| `get_open_positions`   | `symbol?`                    | current position(s) + PnL                |
| `get_risk_limits`      | `symbol?`                    | applicable limits + remaining headroom   |
| `list_strategies`      | —                            | active strategies with descriptions      |
| `get_recent_decisions` | `symbol, limit`              | recent actions (avoid flip-flopping)     |

**Output (not a tool — a validated structured response):** a `Decision` Pydantic model
(`action`, `strategy_key`, `quantity`, `order_type`, `limit_price`, `target_price`, `stop_loss`,
`confidence`, `rationale`). The LLM client (`services/llm/interfaces.py`) abstracts OpenAI /
Anthropic / local providers; a `FakeLLMClient` is used in tests.

### 9.1 Agent-framework choice (Ruflo, etc.)

The agent framework is **an implementation detail hidden behind `LLMClient`** — the architecture
doesn't depend on it. For this project:

- **Recommended: a lightweight, embeddable tool-calling layer in-process** — either the provider
  SDK's native function-calling, or **[Pydantic AI](https://ai.pydantic.dev/)** (fits naturally,
  since this codebase is already Pydantic + async + DI). It runs as one `LLMClient` implementation,
  keeps the `Decision` strongly typed, and adds no infra.
- **Ruflo is a poor fit here.** It's a TypeScript **multi-agent orchestration meta-harness for
  Claude Code / Codex** (swarms, shared memory, federation across machines) — built to coordinate
  _coding agents in an IDE/CLI_, not to embed a single decision-maker inside a long-running Python
  trading service. It would add a heavy second runtime and complexity this loop doesn't need, and
  independent reviews have flagged reliability/over-claiming concerns. **Not recommended for the
  trade-decision path.** (If you ever want multi-agent dev tooling around the repo, that's a
  separate concern from the bot.)

---

## 10. Safety, risk & guardrails

- **Paper-trading first.** `EXECUTION_MODE=paper` uses `PaperBrokerClient`; flip to `live` only
  after validation. Stored on every order via `is_paper`.
- **RiskGuard is deterministic and mandatory.** No order bypasses it. It checks: position/order
  value caps, max open orders, per-symbol cooldown, daily-loss kill-switch, market hours, and that
  a stop-loss is present for entries.
- **Idempotent writes.** `decisions.dedupe_key`, `orders.client_order_id`,
  `orders.broker_order_id` are all `UNIQUE`.
- **Human-in-the-loop option.** A `REQUIRE_APPROVAL=true` mode posts the proposed `Decision` to
  Discord and waits for an approve/reject reaction before `execution` runs — good for early live use.
- **Kill switch.** Discord `@bot pause` flips a flag (and/or `watched_symbols.is_active=0`) that the
  trigger service checks before every run.
- **Full audit.** A single `decisions` row (output + `context` + `tool_calls` + `risk_*`) plus the
  linked `orders` row reconstruct exactly why any trade happened.

---

## 11. Wiring (composition root)

Everything is constructed and injected in `src/index.py` (sketch — additions to the existing `run()`):

```python
# --- broker (protocol; pick implementation here only) ---
broker: BrokerClient = (
    PaperBrokerClient(http=http, logger=logger)
    if settings.execution_mode == "paper"
    else ZerodhaBrokerClient(http=http, settings=ZerodhaSettings(...), logger=logger)
)

# --- asset-class handlers (EQ now; FUT/options plug in here later) ---
asset_registry: dict[str, AssetClassHandler] = {"EQ": EquityHandler()}

instruments = InstrumentsService(broker=broker, repo=InstrumentRepository(db), logger=logger)
await instruments.initialize()

market_data = MarketDataService(
    broker=broker,
    instruments=instruments,
    repo=MarketDataRepository(db),
    indicators=IndicatorCalculator(),
    logger=logger,
)
await market_data.initialize()
market_scheduler = MarketDataScheduler(market_data, MarketDataConfig(interval="5m"), logger)

risk = RiskGuard(repo=RiskRepository(db), assets=asset_registry, logger=logger)
execution = ExecutionService(
    broker=broker, assets=asset_registry, repo=ExecutionRepository(db), logger=logger
)

llm: LLMClient = OpenAILLMClient(settings=LLMSettings(...))  # or Anthropic / Fake
decision = DecisionService(
    llm=llm,
    news=news,
    market_data=market_data,
    repo=DecisionRepository(db),
    logger=logger,
)

trigger = TriggerService(
    decision=decision,
    prefilter=PreFilter(repo=DecisionRepository(db)),  # gates LLM calls (§5.1)
    risk=risk,
    execution=execution,
    market_data=market_data,
    repo=TriggerRepository(db),
    config=TriggerConfig(interval="5m", market_hours=...),
    logger=logger,
)
trigger.start()  # registers interval cron + subscribes to tick stream

shutdown.register("market_scheduler", market_scheduler)
shutdown.register("trigger", trigger)
shutdown.register("broker", broker)  # closes WS / http
```

> Note: services receive `broker`, `news`, `market_data`, etc. as injected collaborators —
> they never instantiate them. This matches the existing `news`/`discord` wiring and the project's
> DI rule.

---

## 12. Configuration / settings additions

Add to `src/common/settings.py` (`Settings`) and `.env.example`:

| Env var                                                           | Default                            | Purpose                                                            |
| ----------------------------------------------------------------- | ---------------------------------- | ------------------------------------------------------------------ |
| `BROKER`                                                          | `zerodha`                          | which `BrokerClient` impl                                          |
| `EXECUTION_MODE`                                                  | `paper`                            | `paper` / `live`                                                   |
| `REQUIRE_APPROVAL`                                                | `true`                             | human approval before live orders                                  |
| `ZERODHA_API_KEY` / `ZERODHA_API_SECRET` / `ZERODHA_ACCESS_TOKEN` | —                                  | broker auth                                                        |
| `MARKET_DATA_CRON` / `MARKET_DATA_INTERVAL`                       | `*/5 * * * *` / `5m`               | price polling cadence                                              |
| `DECISION_INTERVAL_CRON`                                          | `*/5 * * * *`                      | interval trigger cadence                                           |
| `MARKET_OPEN` / `MARKET_CLOSE` / `MARKET_TZ`                      | `09:15` / `15:30` / `Asia/Kolkata` | market-hours gate                                                  |
| `LLM_PROVIDER` / `LLM_MODEL` / `LLM_API_KEY`                      | —                                  | model selection                                                    |
| `MAX_ORDER_VALUE` / `MAX_DAILY_LOSS` / `COOLDOWN_SECONDS`         | —                                  | default risk seeds                                                 |
| `ASSET_CLASSES`                                                   | `EQ`                               | enabled asset-class handlers (v1: `EQ`; later e.g. `EQ,FUT,CE,PE`) |
| `PREFILTER_MIN_MOVE_PCT` / `PREFILTER_REQUIRE_FRESH_INPUT`        | —                                  | LLM gate thresholds (also overridable via `strategies.params`)     |
| `PERSIST_TICKS` / `TICK_RETENTION_DAYS`                           | `true` / `7`                       | tick persistence + retention window                                |

---

## 13. Proposed directory layout

```
src/
  common/                # database.py, settings.py, shutdown.py  (extend settings)
  services/
    news/                # exists
    logger/              # exists
    discord/             # exists (add status/pause/approve commands)
    broker/
      interfaces.py      # BrokerClient protocol  ✅ (multiple impls)
      types.py           # Instrument, Quote, Candle, OrderRequest, Tick, ...
      zerodha.py         # ZerodhaBrokerClient
      groww.py           # GrowwBrokerClient
      paper.py           # PaperBrokerClient
      errors.py
    assets/
      interfaces.py      # AssetClassHandler protocol  ✅ (EQ now; FUT/options later)
      types.py
      equity.py          # EquityHandler (v1)
      # futures.py, options.py  -> added later, no core changes
    instruments/
      types.py
      service.py
      repository.py
    market_data/
      types.py
      service.py
      repository.py
      indicators.py      # pure indicator functions
      scheduler.py
    llm/
      interfaces.py      # LLMClient protocol  ✅ (multiple providers + fake)
      types.py           # Decision, ToolCall, DecisionContext
      service.py         # DecisionService
      tools.py           # tool definitions -> repository calls
      repository.py
      providers/openai.py, anthropic.py, fake.py
    risk/
      types.py
      service.py         # RiskGuard
      repository.py
    execution/
      types.py
      service.py
      repository.py
    trigger/
      types.py
      service.py
      prefilter.py       # rule-based gate -> decides whether to call the LLM (§5.1)
      scheduler.py
  index.py               # composition root — wire all of the above
docs/
  trading-bot-architecture.md   # this file
```

---

## 14. Timeseries storage notes

- **SQLite (current) is fine for the MVP**: candles + indicators at 1–5m for a handful of symbols is
  low volume, and WAL mode (already enabled) handles concurrent reads/writes well.
- **`ticks` is persisted (confirmed) and is the main scaling risk.** Tick-level data grows
  fast, so persistence is paired with:
  1. A **retention job** (APScheduler) that deletes ticks older than `TICK_RETENTION_DAYS`.
  2. A **rollup** from ticks → `candles` so long-term history stays compact while recent raw
     ticks remain queryable by the LLM/triggers.
  3. Batched/transactional inserts from the tick stream to keep write amplification low under WAL.
- **If you outgrow SQLite** (many symbols, tick persistence, backtesting over months), migrate the
  timeseries tables to **PostgreSQL + TimescaleDB** (hypertables on `ts`). The repository pattern
  already isolates SQL, so only `common/database.py` + the repositories change — services and the
  schema shape stay the same.
- Keep `ts` in **UTC ISO-8601**; convert to IST only at display/market-hours boundaries.

---

## 15. Phased rollout

1. **Phase 0 — instrument plumbing:** `broker` protocol + one read-only `BrokerClient` impl +
   `instruments` service + `EquityHandler` (the only asset handler in v1). Resolve picked symbols
   to `EQ` tokens.
2. **Phase 1 — market data:** `market_data` service (interval polling of candles + persisted ticks
   with retention) + `indicators`. Verify timeseries persistence. (News already works.)
3. **Phase 2 — decisions (dry run):** `prefilter` gate + `llm` `DecisionService` with tools;
   persist `decisions` rows but **execute nothing**. Confirm the gate keeps LLM calls sparse; review
   rationales.
4. **Phase 3 — paper trading:** add `risk` + `execution` with `PaperBrokerClient`. End-to-end loop,
   no real money.
5. **Phase 4 — triggers:** `trigger` service with interval + tick thresholds + market hours.
6. **Phase 5 — guarded live:** `EXECUTION_MODE=live` + `REQUIRE_APPROVAL=true` via Discord, tight
   `risk_limits`, kill switch.
7. **Phase 6 — optional:** external webhook endpoint, news sentiment scoring, backtesting on stored
   candles, TimescaleDB migration.

---

## 16. Open questions

### Resolved

- ✅ **Asset class:** equity (`EQ`) only in v1, **pluggable** for futures/options via the
  `AssetClassHandler` seam ([§4.1](#41-asset-class-pluggability)) — no core changes needed later.
- ✅ **Broker:** undecided → design is **fully broker-agnostic** behind the `BrokerClient` protocol;
  Zerodha shown only as a reference, Groww/any broker drops in as another implementation.
- ✅ **LLM cadence/cost:** gated by a deterministic **pre-filter** ([§5.1](#51-the-prefilter-gate-controlling-llm-cost))
  so model calls track _activity_, not the clock; adapts to whatever data access the chosen broker allows.
- ✅ **Tick persistence:** `ticks` is **persisted**, with a retention + rollup job ([§14](#14-timeseries-storage-notes)).

### Still open (decide later, none block v1 design)

- **Specific broker + credentials/auth flow** (once chosen) — only a new `BrokerClient` impl + env vars.
- **LLM provider/model + budget** — affects `LLMClient` impl, not the architecture.
- **Decision authority in early live:** auto-execute vs require Discord approval (`REQUIRE_APPROVAL`).
- **Pre-filter thresholds** (volatility floor, RSI trip-wires) — tunable via `strategies.params`, no code change.

```

```
