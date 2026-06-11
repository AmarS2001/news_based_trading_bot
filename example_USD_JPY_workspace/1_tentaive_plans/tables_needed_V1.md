# Tables Needed — USD/JPY Trading System

---

## Master Summary

| Table Name | Required in Step | Column Names |
|---|---|---|
| `price_data` | 1.1 | date, time_jst, open, high, low, close, volume, timeframe, session, session_overlap, day_of_week, atr_14, volatility_regime |
| `news_events` | 1.2 | date, time_jst, event_name, currency, tier, forecast, actual, previous, surprise, surprise_magnitude, surprise_direction, pip_move_15min, pip_move_1hr, pip_move_4hr, direction_15min, sustained, reversal, session, macro_narrative, vix_level, boj_intervention_risk, yield_spread_10y, notes |
| `macro_context` | 1.3 | date, dxy_close, nikkei_close, vix_close, us_10y_yield, jp_10y_yield, yield_spread, boj_balance_sheet, macro_regime, regime_notes |
| `news_behavior_model` | 2 | event_name, tier, surprise_true_avg_pip, surprise_false_avg_pip, dominant_direction, sustained_rate, reversal_rate, session_variance, sample_count, reliability_score |
| `session_volatility_profile` | 3 | session, avg_range_pips, median_range_pips, high_vol_threshold, low_vol_threshold, trend_bias, sample_count |
| `strategy_setups` | 4, 7 | date, time_jst, setup_id, setup_type, timeframe, entry_price, sl_price, tp_price, rr_ratio, session, news_tier_nearby, macro_regime, volatility_regime, confluences, outcome, pips_result, result_rr, notes |
| `hindsight_retain_log` | 5 | retain_id, date, bank_name, entity_label, tags, narrative_text, metadata_json, retained_at |
| `mental_models_log` | 6 | model_id, bank_name, generated_at, model_text, source_experience_count, validated, validation_notes |
| `backtest_results` | 7 | setup_id, date, session, news_tier, macro_regime, volatility_regime, outcome, pips_result, result_rr, running_winrate, running_avg_r, drawdown |

---

## Table Subsections

---

### `price_data`
*Step 1.1 — Core price feed for USD/JPY*

- **date** — Calendar date of the candle
- **time_jst** — Candle open time in JST; always use JST as the single timezone standard across the whole system
- **open / high / low / close** — Standard OHLC prices; pip precision to 3 decimal places for JPY pairs (e.g. 148.320)
- **volume** — Tick volume from broker; not real market volume but useful for relative comparison
- **timeframe** — Which timeframe this row belongs to (1min / 5min / 15min / 1hr / 4hr / daily); kept in one table with timeframe as a column so joins are easier
- **session** — Which major session this candle falls in (tokyo / london / new_york / off_hours)
- **session_overlap** — Boolean; true when candle falls in London-NY overlap (highest liquidity window for USD/JPY)
- **day_of_week** — Monday through Friday; useful because Monday opens and Friday closes behave differently
- **atr_14** — 14-period ATR at candle close; used for dynamic SL sizing and volatility regime classification
- **volatility_regime** — Derived from ATR: low / medium / high; thresholds defined once in `session_volatility_profile` table

---

### `news_events`
*Step 1.2 — Economic calendar with USD/JPY-specific reaction data*

- **date** — Date the event was released
- **time_jst** — Exact release time in JST
- **event_name** — Full event name e.g. "BOJ Rate Decision", "US CPI MoM"
- **currency** — Which currency is directly impacted: USD or JPY
- **tier** — Seriousness level 1–4; Tier 1 = market moving, Tier 4 = noise
- **forecast** — Consensus market expectation at time of release
- **actual** — The released value
- **previous** — Prior period's reading; sometimes revised at release time
- **surprise** — Boolean; true when actual ≠ forecast beyond a minimal threshold
- **surprise_magnitude** — Absolute difference between actual and forecast; size of the surprise matters as much as direction
- **surprise_direction** — Who benefited: usd_bullish / jpy_bullish / neutral
- **pip_move_15min** — How many pips USD/JPY moved in the 15 minutes after release; measured from release candle open to 15min later close
- **pip_move_1hr** — Same but 1 hour window
- **pip_move_4hr** — Same but 4 hour window; tells us if the move sustained
- **direction_15min** — Was USD/JPY up or down 15min after release
- **sustained** — Boolean; true if the move direction at 15min was still intact at 4hr
- **reversal** — Boolean; true if the move fully reversed within 4hr; opposite of sustained
- **session** — Which session the event landed in; same event in different sessions can behave very differently
- **macro_narrative** — The broader context tag at time of event e.g. "boj_hawkish_pivot", "fed_pause_period"; helps Mental Models connect events to regimes
- **vix_level** — VIX at close of prior day; JPY is a safe-haven so risk sentiment amplifies or dampens reactions
- **boj_intervention_risk** — USD/JPY specific; flag true when MOF/BOJ had been verbally warning about yen weakness around this date
- **yield_spread_10y** — US 10Y minus JP 10Y yield at time of event; this spread is the single strongest structural driver of USD/JPY direction
- **notes** — Any qualitative context that cannot be captured in numbers e.g. "first rate hike in 17 years"

---

### `macro_context`
*Step 1.3 — Daily macro snapshot that frames all price and news data*

- **date** — Calendar date
- **dxy_close** — US Dollar Index daily close; when DXY is trending strongly it dominates all USD pairs
- **nikkei_close** — Nikkei 225 daily close; strong Nikkei = risk-on = JPY weakness typically
- **vix_close** — VIX daily close; spikes above 20–25 trigger safe-haven JPY demand
- **us_10y_yield** — US 10-year treasury yield daily close
- **jp_10y_yield** — Japan 10-year JGB yield daily close; BOJ yield curve control makes this uniquely important
- **yield_spread** — us_10y_yield minus jp_10y_yield; the primary long-term driver of USD/JPY; widening = USD/JPY up, narrowing = USD/JPY down
- **boj_balance_sheet** — Monthly BOJ balance sheet size; only updated monthly, carry forward daily; signals accommodation level
- **macro_regime** — Current labeled regime: usd_bullish_trend / jpy_bullish_trend / ranging / high_volatility_event; used by agent as context filter
- **regime_notes** — What caused the current regime e.g. "Fed hiking cycle", "BOJ YCC adjustment period"

---

### `news_behavior_model`
*Step 2 — Derived table; the personality of each news event built from news_events history*

- **event_name** — Same as in news_events; this is the join key
- **tier** — Tier of this event type
- **surprise_true_avg_pip** — Average pip move when surprise = true; this is the core edge number
- **surprise_false_avg_pip** — Average pip move when surprise = false; baseline noise level
- **dominant_direction** — For surprise events, which direction fires most often: usd_bullish / jpy_bullish / mixed
- **sustained_rate** — Percentage of surprise events where the move sustained past 4hr; high sustained rate = tradable
- **reversal_rate** — Percentage of surprise events that fully reversed; high reversal rate = fade opportunity not momentum
- **session_variance** — Whether the reaction differs significantly by session; if yes, session column matters in strategy logic
- **sample_count** — How many historical instances this model is based on; low sample count = low confidence
- **reliability_score** — Composite score 0–10 combining surprise_true_avg_pip, sustained_rate, and sample_count; agent uses this to decide how much weight to give the event

---

### `session_volatility_profile`
*Step 3 — Baseline volatility expectations per session*

- **session** — tokyo / london / new_york / london_ny_overlap
- **avg_range_pips** — Average candle range in pips for this session across 1 year
- **median_range_pips** — Median is more robust than average for this; outlier news events skew the average
- **high_vol_threshold** — ATR level above which we classify the session as high volatility
- **low_vol_threshold** — ATR level below which we classify as low volatility / ranging
- **trend_bias** — Does USD/JPY tend to trend or range during this session historically
- **sample_count** — Number of sessions in the sample

---

### `strategy_setups`
*Steps 4 and 7 — Every historical setup found that matches strategy criteria*

- **date / time_jst** — When the setup appeared
- **setup_id** — Unique ID; used to link to backtest_results
- **setup_type** — The setup category e.g. breakout / mean_reversion / news_momentum; only one type in this system but keep the column for future
- **timeframe** — Which timeframe the setup triggered on
- **entry_price / sl_price / tp_price** — Exact price levels
- **rr_ratio** — Risk:reward at time of entry
- **session** — Which session the setup appeared in
- **news_tier_nearby** — Highest tier news event within 2 hours of setup; important for filtering dangerous setups
- **macro_regime** — Which macro regime was active at time of setup; from macro_context table
- **volatility_regime** — Low / medium / high at time of setup
- **confluences** — List of confirming factors present at entry e.g. "session_open, trend_aligned, yield_spread_widening"
- **outcome** — win / loss / breakeven
- **pips_result** — Actual pips gained or lost
- **result_rr** — Actual R:R achieved
- **notes** — Why this setup was valid or what caused the outcome

---

### `hindsight_retain_log`
*Step 5 — Audit log of every experience retained into Hindsight*

- **retain_id** — Unique ID for the retain call
- **date** — Date of the experience being retained (not the retain call date)
- **bank_name** — Which Hindsight bank this went into: news_memory / price_behavior / strategy_kb / macro_regime
- **entity_label** — Hindsight entity_label tag e.g. "news_event", "trade_outcome", "macro_shift"
- **tags** — Array of tags sent with the retain call e.g. ["tier_1", "boj", "surprise", "jpy_bullish"]
- **narrative_text** — The first-person narrative text that was retained; this is what Hindsight actually stores
- **metadata_json** — Full metadata dict sent with the retain call; stored as JSON string for reference
- **retained_at** — Timestamp of the actual retain API call

---

### `mental_models_log`
*Step 6 — Record of every Mental Model generated by Hindsight Reflect*

- **model_id** — Unique ID
- **bank_name** — Which bank the reflect was run on
- **generated_at** — When reflect was triggered
- **model_text** — The full Mental Model text returned by Hindsight
- **source_experience_count** — How many retained experiences were in the bank at time of reflect
- **validated** — Boolean; did a human review and confirm this Mental Model is accurate
- **validation_notes** — Human notes on the quality or any corrections needed

---

### `backtest_results`
*Step 7 — Running performance log of strategy during backtesting*

- **setup_id** — Links back to strategy_setups table
- **date** — Trade date
- **session** — Session this trade was in
- **news_tier** — Highest news tier active during the trade
- **macro_regime** — Macro regime at time of trade
- **volatility_regime** — Volatility regime at time of trade
- **outcome** — win / loss / breakeven
- **pips_result** — Actual pips
- **result_rr** — Actual R achieved
- **running_winrate** — Win rate up to and including this trade; running calculation
- **running_avg_r** — Average R up to and including this trade; the core edge metric
- **drawdown** — Drawdown from equity peak at time of this trade; used for max drawdown calculation

---
