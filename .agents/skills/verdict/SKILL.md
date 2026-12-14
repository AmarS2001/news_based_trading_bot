---
name: verdict
description: >-
  Single-source-of-truth workflow for generating, sizing, and persisting evidence-backed
  NSE equity and ETF trading verdicts using the tbot MCP server. Use whenever the user
  asks for daily trading verdicts, stock/ETF BUY/HOLD/SELL calls, portfolio allocation
  for an upcoming NSE session, or verdict updates on specific tickers.
---

# `verdict` — Evidence-Backed NSE Verdict & Portfolio SOP

This skill is the **canonical, anti-hallucination operating procedure** for generating NSE trading verdicts via the `tbot` MCP server. Always read [learnings.md](../../../learnings.md) and query `self_tuning_runs` before screening so calibrated rules from prior post-hoc audits are applied automatically.

---

## Non-Negotiable Anti-Hallucination Rules

1. **Zero Fabricated Data:** Every price, indicator, timestamp, `feed_id`, article `title`, `link`, and `verdict_id` MUST come verbatim from `tbot` tool output or verified read-only SQLite queries against `tbot.db` in the current session.
2. **Calendar-Date + Max-Volume OHLCV Deduplication:** `ohlcv_bars` can contain duplicate timestamps per day (`T00:00:00+05:30` and `T05:30:00+05:30`), partial intraday bars, or pre-open placeholder bars. Always deduplicate by `substr(timestamp, 1, 10)` keeping the highest-volume bar (`ROW_NUMBER() OVER (PARTITION BY substr(timestamp,1,10) ORDER BY volume DESC, timestamp DESC) = 1`), and exclude any pre-open placeholder row whose session has not opened yet.
3. **Corporate-Action Spike Guard:** Before recommending any stock, scan its 126-day deduplicated series for single-day jumps/drops `> 35%` (unadjusted splits/bonuses, e.g. `POLICYBZR`, `HEG`). Flag and exclude unadjusted series from Sharpe/Vol ranking until verified.
4. **Intraday vs EOD `RVOL` Awareness:** During live market hours (`09:15–15:30 IST`), `RVOL` compares partial intraday volume against a 20-day *full-day* average. Always inspect both intraday `RVOL` and the prior completed session's full-day `RVOL`.

---

## Step-by-Step Verdict Workflow

### Step 1: Load Experience, Calibration, Live Holdings & Database Baseline
1. Read [learnings.md](../../../learnings.md) to load empirically validated trader rules and sector/macro lessons.
2. Read live Groww portfolio holdings & report paths from `/root/storage/downloads/Groww_reports` using the zero-dependency reader:
   ```bash
   .venv/bin/python .agents/skills/verdict/scripts/read_groww_reports.py
   ```
   - `/root/storage/downloads/Groww_reports` contains:
     - `Stocks_Holdings_Statement_*.xlsx` (root & `Stocks_Holdings_Statement/`): live NSE equity & ETF holdings (`Stock Name`, `ISIN`, `Quantity`, `Average buy price`, `Buy value`, `Closing price`, `Closing value`, `Unrealised P&L`), auto-resolved via `ISIN` to `tradingsymbol` / `yahoo_ticker` in `tbot.db`.
     - `holdings_reports/`: Mutual Fund holdings (`Holdings_Statement_*.xlsx`).
     - `stocks_pnl_report/`: realised/unrealised P&L & charges (`Stocks_PnL_Report_*.xlsx`).
     - `stocks_order_history/`: historical executions (`Stocks_Order_History_*.xlsx`).
     - `dividend_report/` & `tax_proof_ELSS/`: dividend and ELSS statements.
3. Read MCP resources `tbot://feeds`, `tbot://watchlists`, and `tbot://schema`.
4. Call `get_watchlist(watchlist="nifty500")` (which covers `nifty50`, `niftynext50`, `niftymidcap150`, and `niftysmallcap250` / `nextnifty250`, or pass a specific sub-index like `"niftysmallcap250"` / `"niftylargemidcap250"`) and `get_verdicts(limit=20)`.
5. Run `run_readonly_sql` to check:
   - Latest timestamps/counts in `ohlcv_bars` and `news_items`.
   - Latest calibrated parameters from `self_tuning_runs` (`SELECT * FROM self_tuning_runs ORDER BY id DESC LIMIT 1`).

### Step 2: Poll Fresh News & Categorize Catalysts
1. Call `poll_rss_feeds` for `tiers=[1, 2]` and `tiers=[3, 4]`.
2. **After polling completes**, call `get_fresh_market_news(limit=200, since_hours=72, tiers=[1, 2, 3])` (and check `tiers=[4]` for macro/policy context if needed).
3. Categorize items into:
   - **Macro / Policy Risks:** RBI policy/liquidity ops, US Fed / inflation cues, crude oil, FPI/DII rule changes.
   - **Index / Institutional Flows & Large Deals:** MSCI/FTSE rejigs, block/bulk deals.
     - *Deal Rule (from empirical audit):* Never treat `BLOCK_DEALS_DATA` as an automatic bullish catalyst (historically `-2.51%` excess over `T+5` due to PE/promoter supply overhang) and verify `BULK_DEALS_DATA` is directional rather than two-way HFT algo churn (`buy_qty ≈ sell_qty`).
   - **Stock-Specific Bullish Catalysts:** Brokerage upgrades, order wins, M&A/capacity expansions, sector breakouts.
   - **Negative / Risk Overhangs:** Auditor doubts, stake-sale overhangs, regulatory crackdowns, collapsing demand.

### Step 3: Batch-Fetch OHLCV & Run Data Hygiene
1. Run `compute_indicators_batch` (`auto_fetch=True`, `benchmark_symbol="^NSEI"`, `interval="1d"`, `period="6mo"`, `lookback=126`, `save_snapshot=True`) across:
   - **`nifty500`** (`nifty50` + `niftynext50` + `niftymidcap150` + `niftysmallcap250` / `"nextnifty250"`), ensuring broad coverage through the **Next Nifty 250**
   - All live equity/ETF holdings from `/root/storage/downloads/Groww_reports` (`stock_holdings.holdings[*].yahoo_ticker`)
   - Any additional valid NSE tickers resolved from Step 2 fresh news (`resolve_symbols_to_yahoo`).
2. Run the **Data Hygiene SQL Check** on `ohlcv_bars`:
   ```sql
   SELECT symbol, COUNT(*) AS total_rows, COUNT(DISTINCT substr(timestamp,1,10)) AS distinct_dates
   FROM ohlcv_bars
   WHERE interval = '1d'
   GROUP BY symbol
   HAVING COUNT(*) != COUNT(DISTINCT substr(timestamp,1,10)) OR symbol = '^NSEI'
   ```
   For every symbol (and benchmark `^NSEI`), recompute clean 126-day indicators on calendar-date-deduplicated bars (`MAX(volume)` per date) aligned strictly by date to `^NSEI`, using `tbot.indicators.compute_all_indicators` / `summarize_indicator_results`.

### Step 4: Calibrated Quantitative Screen & Ticker Filings Check
Apply the tuned screening rules from `self_tuning_runs` + [learnings.md](../../../learnings.md):

1. **BUY Qualification Criteria:**
   - **Liquidity & Market-Depth Gate ("Good Buyers & Sellers"):** Require `liquidity.is_liquid == True` (`20d median daily turnover >= ₹25 Cr`, `20d avg daily turnover >= ₹30 Cr`, `20d median volume >= 50,000 shares`, `zero_volume_days == 0`, `circuit_lock_days <= 1`, `close >= ₹50`, and `instrument_type == 'EQ'`). This rejects thin order books, `BE`/`SM` surveillance stocks, and 1–3 day spike traps whose average turnover is inflated while median liquidity is thin (e.g., `QUICKHEAL`, `SAKSOFT`, `EMUDHRA`).
   - **Trend Alignment:** `Close > EMA20 > EMA50`.
   - **Risk-Adjusted Strength:** Positive 6-month `Sharpe` and `Sortino` (`Sharpe >= 1.0` strongly preferred in uptrends; require clear multi-catalyst + positive `MACD` if `0 < Sharpe < 1.0`).
   - **Entry Timing:** `RSI(14)` ideally `50–68` (may extend up to `74` only for `Sharpe >= 1.5` momentum leaders with `BB %B <= 1.0`; avoid `BB %B > 1.0` upper-band chases).
   - **Short-Term Momentum Filter:** Avoid buying `Close > EMA20` stocks that have *both* deeply negative `MACD hist` and negative `10d momentum` while facing profit-taking headlines (e.g., `BHARTIARTL` Dec 1 failure pattern).
2. **HOLD / Avoid-Chasing / Falling-Knife Calibration Rules:**
   - **`falling_knife` (`Close < EMA20 < EMA50`, negative Sharpe):** Issue `HOLD` with high confidence (`0.80–0.92`).
   - **`avoid_chasing` (`Sharpe > 1.5`, `RSI > 70` or `BB %B > 1.0`):** Issue `HOLD` warning *only* as "extended entry — do not chase," **capped at `confidence <= 0.65`**. Never frame strong-Sharpe momentum as bearish.
   - **`macro_rate_risk` Override Guard:** Never issue a high-confidence bearish/HOLD call on a banking/financial stock purely on rate-hike narrative while `Close > EMA20 > EMA50` and `Sharpe > 1.5`. Cap at `confidence <= 0.62` until `Close < EMA20` confirms weakness.
3. **Existing Groww Holdings Audit:** Review every held stock/ETF from `read_groww_reports.py` against its cost basis (`avg_buy_price`), current technical trend, and `2×ATR` trailing stop:
   - **Strong Uptrend (`Close > EMA20 > EMA50`, `Sharpe >= 1.0`):** `HOLD` (or `BUY` / add if within entry criteria and not already overweight in total equity).
   - **Weakening / Downtrend (`Close < EMA20` or negative `Sharpe`):** `HOLD` with strict `2×ATR` stop or `SELL` / rotate if broken below `EMA50` with adverse filings or negative momentum.
   - Check concentration before adding new capital so fresh `BUY` picks don't inadvertently double-up on an already large Groww holding.
4. **Deep-Dive Verification:** Shortlist the top `10–15` candidates (plus any held stocks with fresh catalysts) and call `fetch_ticker_news(symbols=[...], time_window="7d", include_nse_filings=True)` to verify there are no adverse `IN-RSS-03` corporate filings (stake sales, auditor resignations, regulatory penalties).

### Step 5: Portfolio Allocation & Persistence
1. Select `4–6` diversified **BUY** candidates across uncorrelated sectors (accounting for existing Groww holdings exposure, avoiding concentrated macro risk and prohibitively high single-share prices that break integer allocation for the target capital).
2. Call `allocate_portfolio` with `capital_inr`, `max_weight_pct` (default `0.30`), `min_cash_buffer_pct` (default `0.05`), and each pick's clean `price`, `annualized_volatility`, and `score`.
3. Call `save_trading_verdicts_batch` (or `save_trading_verdict` for single-ticker queries) for new BUY picks, audited Groww holdings (`position_context="holding_<qty>_sh_avg_<price>"`), and notable headline HOLD alerts with:
   - Exact `feed_id`, `published_at`, `title`, and `link` citations.
   - Full deduplicated indicator dictionary (`close`, `ema20`, `ema50`, `rsi14`, `macd_hist`, `bb_pctb`, `rvol20`, `median_daily_turnover_cr`, `median_daily_volume`, `sharpe`, `sortino`, `mdd`, `ann_vol`, `beta_nsei`, `atr14`, `stop_2atr`, `shares`, `notional_inr`, `weight_pct`).
   - Explicit `2×ATR` stop-loss and invalidation trigger.

### Step 6: Required Output & Post-Session Loop
- Present: Macro Backdrop, Current Groww Holdings Audit (qty, avg buy price, unrealised P&L, verdict/trailing stop), Investment Plan Table (with `verdict_id`), Stock-by-Stock Thesis & Metrics, Headline Traps / HOLD Alerts, Execution Rules (gap-up limits, entry window `09:30–09:45 IST`, `2×ATR` stops, research-only disclaimer).
- After sessions close, run `tbot-self-tune` ([../tbot-self-tune/SKILL.md](../tbot-self-tune/SKILL.md)) to grade realized outcomes into `verdict_evaluations` and update [learnings.md](../../../learnings.md).
