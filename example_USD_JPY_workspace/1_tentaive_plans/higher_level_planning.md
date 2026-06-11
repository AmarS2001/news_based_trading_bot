# USD/JPY Trading System with Hindsight AI
### Master Plan — High Level

---

## PHASE 1 — BEFORE LIVE TRADING

> Goal: Build intelligence. Prime-  with 1 year of structured historical knowledge before a single live trade is placed.

---

### 1. RAW DATA COLLECTION

**1.1 Price Data**
- OHLCV data for USD/JPY (1min, 5min, 15min, 1hr, 4hr, Daily)
- Session labeling per candle (Tokyo / London / New York / Overlap)
- Questions to resolve:
  - [ ] Does USD/JPY need different columns than other pairs? (Yes — JPY-specific macro drivers)
  - [ ] What is the source? (Broker feed / Dukascopy / OANDA API)
  - [ ] Tick data needed or OHLCV sufficient?

**1.2 News Data**
- 1 year of economic calendar events affecting USD and JPY
- Tier classification (1–4) per event
- Actual vs Forecast vs Previous values
- Surprise flag and surprise magnitude
- Pip reaction columns (15min / 1hr / 4hr post-release)
- Questions to resolve:
  - [ ] Does all currency pairs share the same news columns? (Partially — core schema same, pair-specific events differ)
  - [ ] News source: Forex Factory / Investing.com / Bloomberg API?
  - [ ] How to handle unscheduled events (BOJ intervention, geopolitical)?

**1.3 Macro Context Data**
- DXY (US Dollar Index) daily close
- Nikkei 225 daily close
- VIX daily close
- US 10Y / JP 10Y yield spread
- BOJ balance sheet changes (monthly)

---

### 2. NEWS BEHAVIOR MODEL

> Build the personality of each news event — how it moves USD/JPY historically.

- Map each event type → average pip move by tier + surprise combination
- Classify direction bias (USD bullish / JPY bullish / neutral) per event
- Identify sustained vs reversal patterns per event type
- Identify session-dependent reactions (same event, different session = different move)
- Output: `news_behavior_model.csv` — lookup table for agent use

---

### 3. PRICE BEHAVIOR MODEL

> Understand how USD/JPY moves structurally — independent of news.

- Session volatility profiles (avg range per session)
- Time-of-day pip range heatmaps
- Key support/resistance level methodology
- Trend vs range regime classification rules
- Volatility regime tagging (ATR-based: low / medium / high)

---

### 4. STRATEGY DEFINITION

> Define the single tradable setup clearly before any backtesting.

- Define entry conditions (technical trigger)
- Define confluence requirements (session + news alignment + trend)
- Define invalidation conditions
- Define risk parameters (SL / TP / R:R ratio)
- Questions to resolve:
  - [ ] What is the core setup type? (Breakout / Mean-reversion / Momentum / News fade)
  - [ ] What timeframe is primary?
  - [ ] Maximum trades per day / per session?

---

### 5. HINDSIGHT PRIMING (Historical Retain)

> Feed 1 year of structured experiences into Hindsight before live use.

- Design retain schema (first-person narrative + tags + metadata)
- Retain all Tier 1 and Tier 2 news events with outcomes
- Retain all strategy-valid setups found in historical data with outcomes
- Retain macro regime shifts (BOJ policy changes, Fed pivot moments)
- Design bank architecture:
  - `news_memory` bank
  - `price_behavior` bank
  - `strategy_kb` bank
  - `macro_regime` bank

---

### 6. MENTAL MODEL GENERATION (Reflect)

> After priming, trigger Reflect to synthesize beliefs from 1 year of data.

- Run reflect on `news_memory` → news behavior Mental Models
- Run reflect on `strategy_kb` → strategy edge Mental Models
- Run reflect on `macro_regime` → regime awareness Mental Models
- Review and validate generated Mental Models before going live
- Questions to resolve:
  - [ ] Minimum experience count before reflect produces quality output?
  - [ ] How to validate a Mental Model is accurate vs hallucinated?

---

### 7. BACKTESTING & VALIDATION

> Confirm strategy edge exists before live capital.

- Walk-forward backtest on 1 year of data
- Measure: Win rate / Average R / Max drawdown / Sharpe ratio
- Segment results by: session / news tier / macro regime / volatility regime
- Validate that Hindsight recall improves decision quality vs no-memory baseline
- Go / No-Go criteria defined before proceeding to Phase 2

---

## PHASE 2 — AFTER LIVE TRADING

> Goal: Self-improving system. Agent learns from live trades and refines itself over time.

*(Detailed planning deferred — to be expanded after Phase 1 is complete)*

**High-level components (placeholder):**
- Live data feed integration
- Real-time news ingestion pipeline
- Live trade execution layer
- Post-trade retain (async, every trade)
- Periodic reflect trigger (every N trades or drawdown event)
- Mental Model drift detection
- Strategy edge decay monitoring
- Human-in-the-loop review checkpoints

---

## DRILLING ORDER (Phase 1)

We go one by one in this sequence:

```
1.2 News Data & Columns       ← CURRENT FOCUS
1.1 Price Data & Columns
1.3 Macro Context Data
2.  News Behavior Model
3.  Price Behavior Model
4.  Strategy Definition
5.  Hindsight Priming Schema
6.  Mental Model Generation
7.  Backtesting & Validation
```

---
