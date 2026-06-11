# Tables Needed — USD/JPY Trading System

---

## Drill Order

```
Step 1.1 — Price Data
Step 1.2 — News Data
Step 1.3 — Macro Context Data
Step 2   — News Behavior Model
Step 3   — Price Behavior Model
Step 4   — Strategy Definition
Step 5   — Hindsight Priming
Step 6   — Mental Model Generation
Step 7   — Backtesting & Validation
```

---

## Step 1.1 — Price Data

**Tables: 1**
→ `price_data_1min`

**Columns:**
date, time_jst, open, high, low, close, volume, session, session_overlap, day_of_week, atr_14, volatility_regime

**Column Explanations:**

- **date** — Calendar date of the candle
- **time_jst** — Candle open time in JST; JST is the single timezone standard across the whole system
- **open / high / low / close** — Standard OHLC prices; pip precision to 3 decimal places for JPY pairs (e.g. 148.320)
- **volume** — Tick volume from broker; not real market volume but useful for relative comparison within the same broker feed
- **session** — Which major session this candle falls in: tokyo / london / new_york / off_hours
- **session_overlap** — Boolean; true when candle falls in the London-NY overlap window; highest liquidity period for USD/JPY
- **day_of_week** — Monday through Friday; Monday opens and Friday closes behave differently and need filtering
- **atr_14** — 14-period ATR at candle close; used for dynamic SL sizing and volatility regime classification
- **volatility_regime** — Derived from ATR: low / medium / high; thresholds defined in session_volatility_profile table later

**Planning Notes:**
- `price_data_1min` is the single base table; all raw candles stored here
- Higher timeframes (5min, 15min, 1hr, 4hr, Daily) will be **generated from 1min** using aggregation functions
- Tools / functions for higher timeframe generation to be built as a separate task
- No separate tables needed for higher timeframes — they are computed on demand

---

## Step 1.2 — News Data

**Tables: 1**
→ `news_events`

**Columns:**
date, time_jst, event_name, currency, tier, forecast, actual, previous, surprise, surprise_magnitude, surprise_direction, pip_move_15min, pip_move_1hr, pip_move_4hr, direction_15min, sustained, reversal, session, macro_narrative, vix_level, boj_intervention_risk, yield_spread_10y, notes

**Column Explanations:**

- **date** — Date the event was released
- **time_jst** — Exact release time in JST
- **event_name** — Full event name e.g. "BOJ Rate Decision", "US CPI MoM"
- **currency** — Which currency is directly impacted: USD or JPY
- **tier** — Seriousness level 1–4; Tier 1 = market moving, Tier 4 = noise
- **forecast** — Consensus market expectation at time of release
- **actual** — The released value
- **previous** — Prior period reading; sometimes revised at release which itself can cause a move
- **surprise** — Boolean; true when actual differs from forecast beyond a minimal threshold
- **surprise_magnitude** — Absolute difference between actual and forecast; size of surprise matters as much as the direction
- **surprise_direction** — Who benefited from the surprise: usd_bullish / jpy_bullish / neutral
- **pip_move_15min** — Pips moved in the 15 minutes after release; measured from release candle open
- **pip_move_1hr** — Same but 1 hour window
- **pip_move_4hr** — Same but 4 hour window; tells us if the move sustained or faded
- **direction_15min** — Was USD/JPY up or down 15min after release
- **sustained** — Boolean; true if the move direction at 15min was still intact at 4hr
- **reversal** — Boolean; true if the move fully reversed within 4hr; high reversal rate = fade setup not momentum
- **session** — Which session the event landed in; same event in different sessions can behave very differently
- **macro_narrative** — Broader context tag at time of event e.g. "boj_hawkish_pivot", "fed_pause_period"
- **vix_level** — VIX at prior day close; JPY is a safe-haven so risk sentiment amplifies or dampens reactions
- **boj_intervention_risk** — USD/JPY specific; true when MOF/BOJ had been verbally warning about yen weakness around this date
- **yield_spread_10y** — US 10Y minus JP 10Y yield at time of event; the strongest structural driver of USD/JPY
- **notes** — Qualitative context that cannot be captured in numbers e.g. "first rate hike in 17 years"

**Planning Notes:**
- This is a manually curated + semi-automated table; sources: Forex Factory, Investing.com
- Pip move columns (15min, 1hr, 4hr) are populated by joining against `price_data_1min` after the fact
- Unscheduled events (BOJ intervention, geopolitical) get tier = 1 and a dedicated notes entry

---

## Step 1.3 — Macro Context Data

**Tables: 1**
→ `macro_context`

**Columns:**
date, dxy_close, nikkei_close, vix_close, us_10y_yield, jp_10y_yield, yield_spread, boj_balance_sheet, macro_regime, regime_notes

**Column Explanations:**

- **date** — Calendar date; one row per day
- **dxy_close** — US Dollar Index daily close; strong DXY trend dominates all USD pairs
- **nikkei_close** — Nikkei 225 daily close; strong Nikkei = risk-on = JPY weakness typically
- **vix_close** — VIX daily close; spikes above 20–25 trigger safe-haven JPY demand
- **us_10y_yield** — US 10-year treasury yield daily close
- **jp_10y_yield** — Japan 10-year JGB yield daily close; BOJ yield curve control makes this uniquely important for USD/JPY
- **yield_spread** — us_10y_yield minus jp_10y_yield; widening = USD/JPY up, narrowing = USD/JPY down; the primary long-term structural driver
- **boj_balance_sheet** — BOJ balance sheet size in trillion JPY; updated monthly, carry forward daily
- **macro_regime** — Current labeled regime: usd_bullish_trend / jpy_bullish_trend / ranging / high_volatility_event
- **regime_notes** — What caused or defines the current regime e.g. "Fed hiking cycle", "BOJ YCC adjustment period"

**Planning Notes:**
- Daily granularity only; joined to `price_data_1min` by date when needed
- macro_regime is a manually labeled column for now; automation possible later
- BOJ balance sheet is monthly — fill forward for daily rows

---

## Step 2 — News Behavior Model

**Tables: 1**
→ `news_behavior_model`

**Columns:**
event_name, tier, surprise_true_avg_pip, surprise_false_avg_pip, dominant_direction, sustained_rate, reversal_rate, session_variance, sample_count, reliability_score

**Column Explanations:**

- **event_name** — Join key back to news_events table
- **tier** — Tier of this event type
- **surprise_true_avg_pip** — Average pip move when surprise = true; the core edge number per event
- **surprise_false_avg_pip** — Average pip move when surprise = false; baseline noise level for comparison
- **dominant_direction** — For surprise events, which direction fires most consistently: usd_bullish / jpy_bullish / mixed
- **sustained_rate** — Percentage of surprise events where the move sustained past 4hr; high = tradable momentum
- **reversal_rate** — Percentage of surprise events that fully reversed; high = fade opportunity
- **session_variance** — Boolean; true if the reaction differs significantly by session; means session column must be used in logic
- **sample_count** — How many historical instances this model is built from; low count = low confidence
- **reliability_score** — Composite 0–10 score combining avg pip, sustained rate, and sample count; agent uses this to weight the event

**Planning Notes:**
- Derived table; generated by aggregating `news_events`
- Not manually filled; built by a function/script after news_events is complete
- Rebuilt whenever new news_events data is added

---

## Step 3 — Price Behavior Model

**Tables: 1**
→ `session_volatility_profile`

**Columns:**
session, avg_range_pips, median_range_pips, high_vol_threshold, low_vol_threshold, trend_bias, sample_count

**Column Explanations:**

- **session** — tokyo / london / new_york / london_ny_overlap
- **avg_range_pips** — Average pip range per candle for this session across 1 year
- **median_range_pips** — Median is more robust here; outlier news events skew the average
- **high_vol_threshold** — ATR level above which the session is classified high volatility
- **low_vol_threshold** — ATR level below which the session is classified low volatility / ranging
- **trend_bias** — Does USD/JPY tend to trend or range during this session historically
- **sample_count** — Number of sessions in the sample period

**Planning Notes:**
- Derived from `price_data_1min` aggregated by session
- Thresholds here feed back into the `volatility_regime` column in `price_data_1min`
- Built once then reviewed manually before use in strategy logic

---

## Step 4 — Strategy Definition

**Tables: 1**
→ `strategy_setups`

**Columns:**
date, time_jst, setup_id, setup_type, timeframe, entry_price, sl_price, tp_price, rr_ratio, session, news_tier_nearby, macro_regime, volatility_regime, confluences, outcome, pips_result, result_rr, notes

**Column Explanations:**

- **setup_id** — Unique ID; links to backtest_results table
- **setup_type** — The setup category; only one type in this system but column kept for future expansion
- **timeframe** — Which timeframe the setup triggered on; derived from 1min base
- **entry_price / sl_price / tp_price** — Exact price levels at setup identification
- **rr_ratio** — Risk:reward ratio planned at entry
- **session** — Session the setup appeared in
- **news_tier_nearby** — Highest tier news event within 2 hours of setup time; used to filter dangerous setups
- **macro_regime** — From macro_context table; what regime was active at time of setup
- **volatility_regime** — Low / medium / high at time of setup
- **confluences** — Confirming factors present at entry e.g. "session_open, trend_aligned, yield_spread_widening"
- **outcome** — win / loss / breakeven; filled during backtesting in Step 7
- **pips_result / result_rr** — Actual result; filled during Step 7
- **notes** — Why the setup was valid or what caused the specific outcome

**Planning Notes:**
- Setup identification logic defined in Step 4 (strategy definition)
- Outcome columns filled in Step 7 (backtesting)
- This table bridges strategy definition and validation

---

## Step 5 — Hindsight Priming

**Tables: 1**
→ `hindsight_retain_log`

**Columns:**
retain_id, date, bank_name, entity_label, tags, narrative_text, metadata_json, retained_at

**Column Explanations:**

- **retain_id** — Unique ID for the retain call
- **date** — Date of the experience being retained; not the date of the retain call
- **bank_name** — Which Hindsight bank: news_memory / price_behavior / strategy_kb / macro_regime
- **entity_label** — Hindsight entity_label value e.g. "news_event", "trade_outcome", "macro_shift"
- **tags** — Array of tags sent with retain e.g. ["tier_1", "boj", "surprise", "jpy_bullish"]
- **narrative_text** — The first-person narrative text retained; must be first-person for Hindsight to process correctly
- **metadata_json** — Full metadata dict as JSON string; kept here for audit and debugging
- **retained_at** — Timestamp of the actual Hindsight retain API call

**Planning Notes:**
- This is a local audit log only; Hindsight stores its own internal copy
- Useful for debugging recall misses and validating what was retained
- Async retain — fire and forget; does not block the pipeline

---

## Step 6 — Mental Model Generation

**Tables: 1**
→ `mental_models_log`

**Columns:**
model_id, bank_name, generated_at, model_text, source_experience_count, validated, validation_notes

**Column Explanations:**

- **model_id** — Unique ID
- **bank_name** — Which bank the reflect was triggered on
- **generated_at** — Timestamp when reflect was called
- **model_text** — Full Mental Model text returned by Hindsight; this is the synthesized belief
- **source_experience_count** — How many retained experiences were in the bank at time of reflect
- **validated** — Boolean; human reviewed and confirmed this Mental Model is accurate and not hallucinated
- **validation_notes** — Human notes; corrections or quality flags

**Planning Notes:**
- Reflect should only be triggered after sufficient experience count; minimum threshold to be determined in Step 6
- Every generated Mental Model must be human-validated before it is used in live trading
- This log is the record of the agent's growing belief system

---

## Step 7 — Backtesting & Validation

**Tables: 1**
→ `backtest_results`

**Columns:**
setup_id, date, session, news_tier, macro_regime, volatility_regime, outcome, pips_result, result_rr, running_winrate, running_avg_r, drawdown

**Column Explanations:**

- **setup_id** — Links to strategy_setups table
- **date** — Trade date
- **session** — Session this trade was in
- **news_tier** — Highest news tier active during the trade
- **macro_regime** — Macro regime at time of trade
- **volatility_regime** — Volatility regime at time of trade
- **outcome** — win / loss / breakeven
- **pips_result** — Actual pips gained or lost
- **result_rr** — Actual R achieved
- **running_winrate** — Win rate up to and including this trade; running calculation
- **running_avg_r** — Average R up to and including this trade; the primary edge metric
- **drawdown** — Drawdown from equity peak at this point; used for max drawdown calculation

**Planning Notes:**
- Segmentation analysis will be run across session / news_tier / macro_regime / volatility_regime
- Go / No-Go criteria to be defined before running backtest
- Hindsight recall quality will be validated against a no-memory baseline

---
