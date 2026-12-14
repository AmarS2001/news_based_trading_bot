# Trading Learnings & Market Field Manual (`tbot`)

> **Living Knowledge Base:** Written from the perspective of a risk-first Indian equities (NSE) quantitative trader, grounded strictly in realized `tbot.db` post-hoc audits, NSE market microstructure tests, and live session observations. Update this file whenever `tbot-self-tune` uncovers a new regime edge or failure mode.

---

## 1. Empirical Audit Scorecard (`2026-11-28` to `2026-12-07`)

From `self_tuning_runs` (`#1: dec08_baseline_self_audit`, `106` unique graded calls across `41` BUY and `65` HOLD verdicts):

* **BUY Calls (`n=41` unique):** **`65.9%` strict win rate** (`85.4%` CORRECT + PARTIAL), only `14.6%` wrong, mean score **`0.782`**, `T+1` mean **`+1.07%`**, cumulative mean **`+2.34%`** (**`+1.65%` alpha vs `^NSEI`**), Brier error `0.143`.
  * **Zero `2×ATR` stop breaches (`0 / 58` raw BUY calls):** A `2×ATR(14)` stop gives NSE swing setups enough breathing room to survive routine noise without getting whipsawed.
* **HOLD Calls (`n=65` unique):** **`49.2%` accuracy**, **`36.9%` wrong**, mean score **`0.612`**, Brier error **`0.278`** (avg stated confidence `0.814` was **~32 points overconfident**).

---

## 2. Trend & Momentum Playbook (What Actually Worked vs Failed)

### Rule 1: `falling_knife` Filters Save Capital (`75.0%` accurate, `-2.88%` alpha avoided)
* When a stock is in a structural downtrend (`Close < EMA20 < EMA50`, negative 6-month `Sharpe`, deep `MDD`), positive PR headlines (e.g., `APLAPOLLO` European partnership headline with `RSI 28.5`, `10d Mom -26.1%`; `THERMAX` data-centre brokerage target with `Sharpe -2.72`; `OLAELEC` EV share drop with `Sharpe -0.94`) are classic **headline traps**. Staying out with `0.80–0.92` confidence works.

### Rule 2: Stop Confusing "Overbought" With "Bearish" (`avoid_chasing` only `40.0%` accurate, `0.372` Brier)
* In a rising Nifty tape (`^NSEI` climbing from `~25,600` to `25,921`), high-Sharpe momentum leaders with `RSI 68–76` or `BB %B > 1.0` (`GLENMARK +6.37%–7.35%`, `ANTHEM +5.92%`, `COHANCE +5.55%`, `FLUOROCHEM +4.19%`, `MCX +4.41%`, `HAL`, `BEML`) frequently **keep running**.
* **Adjustment:**
  * Never slap `0.80+` confidence on an `avoid_chasing` HOLD when `Sharpe > 1.5`. Cap confidence at **`<= 0.65`** and label it strictly as *"wait for pullback — do not chase extended entry"*, not a bearish call.
  * Allow high-Sharpe momentum leaders (`Sharpe >= 1.5`) up to `RSI 74` if `BB %B <= 1.0`.

### Rule 3: Don't Buy `Close > EMA20` Pullbacks While Short-Term Momentum Is Actively Rolling Over
* **Case Study (`BHARTIARTL` `#58`, Dec 1 BUY at ₹2,107 → `-2.47%` / `-2.61%` excess):** Even though `Close > EMA20 > EMA50` and `Sharpe 1.28`, both `MACD hist (-10.30)` and `10d momentum (-2.16%)` were negative, and institutional profit-taking (`Chris Wood` exit) pushed price down below `EMA20` (`₹2,055`).
* **Adjustment:** When buying a pullback near `EMA20`, require either `MACD hist > -2` / turning up OR positive `10d momentum` + clean institutional flow.

### Rule 4: Respect `Sharpe >= 1.0` and Trend Strength in Up-Tapes
* Across deduplicated BUY calls, winners averaged higher 6-month `BB %B` (`0.771` vs `0.737`) and slightly higher `Beta` (`0.735` vs `0.598`). Low-Sharpe defensive picks (`MAXHEALTH` `Sharpe 0.556`, `TORNTPHARM` `0.87`) lagged faster leaders (`BOSCHLTD +14.5%`, `COFORGE +8.7%`, `HAL +7.3%`, `TCS +4.3%`).

---

## 3. Macro & Sector Regime Lessons

### Rule 5: Never Override Strong Bank Charts on Macro Rate-Hike Narrative Alone (`16.7%` accurate, `0.469` Brier)
* Fading `PNB` (`Sharpe 2.73`) and `AXISBANK` purely on the RBI 50 bps repo rate-hike narrative was our single worst category (`66.7%` wrong, stocks rallied `+1.76%` / `+1.52%` vs `^NSEI`).
* **Adjustment:** Macro headwinds only turn into tradable shorts/avoids when **price confirms** (`Close < EMA20` or `MACD` breakdown). Until `Close < EMA20`, treat macro-exposed uptrending banks as `HOLD` with capped confidence (`<= 0.62`), not high-conviction fades.
* Instead of fighting banks, express rate-hike caution by **preferring uncorrelated non-lenders** (IT exporters, healthcare/diagnostics, defence capex, debt-free consumer, ports/infrastructure) for fresh BUY allocations.

---

## 4. NSE Large-Deal Microstructure (Block vs Bulk Deals)

Empirical event study across **44 NSE block-deal events** (`01-Oct–07-Dec 2026`) and **26 Dec 7 bulk deals** via `snapshot-capital-market-largedeal` + `historicalOR/bulk-block-short-deals`:

1. **Block Deals Do NOT Push `^NSEI` Up:**
   * Correlation between daily block-deal INR notional and `^NSEI` return was **`r = -0.197`** (`T0`) and **`r = -0.072`** (`T+1`). Heavy block days (`>= ₹500 Cr`) saw flat index returns (`+0.04%` vs `+0.48%` on non-block days).
2. **Block Deals Are Supply Overhangs Near-Term:**
   * Across 44 events, stock excess returns vs `^NSEI` were **`-0.43%` (`T+1`)**, **`-1.50%` (`T+3`, `t=-2.26`)**, **`-2.51%` (`T+5`, `t=-2.98`)**, and **`-2.58%` (`T+10`, `t=-2.22`)**. Even when Mutual Funds/FPIs bought from non-institutional sellers (`n=11`), `T+5` excess averaged `-2.52%`.
   * **Trading Rule:** Treat PE/VC/promoter block sales (`PAYTM`, `SWIGGY`, `GROWW`, `MEESHO`, `CORONA` Dec 1 `-5.10%`) as supply digestion events. Only look for a rebound **after** the final tranche clears (e.g., `CORONA` recovering `+5.03%` / `+8.91%` after Dec 4's second block cross to HDFC MF).
3. **Bulk Deals Are Mostly HFT Churn, Not Institutional Accumulation:**
   * On `07-Dec-2026`, **77% (`20/26`)** of resolved bulk-deal stocks were two-way prop/HFT churn (`buy_qty ≈ sell_qty` by desks like `QE SECURITIES`, `MICROCURVES`, `ALGOCORE`, `IRAGE`, `NK SECURITIES`, `GRAVITON`). Do not mistake a `50x–235x RVOL` bulk-deal churn spike (`HGINFRA`, `KPITTECH`, `VASCONEQ`) for directional institutional buying.

---

## 5. Commodities & Gold ETF Discipline

* **Spot/ETF vs Futures Divergence (`GOLDBEES` Dec 7 Lesson):** Even after a `+3.45%` NSE Gold ETF bounce (`GOLDBEES ₹106.10`), check:
  1. Moving-average structure (`Close 106.10 < EMA20 106.54 < EMA50 112.35`, `6m Sharpe -1.914`) — bouncing *under* declining EMAs ahead of a major central-bank event (FOMC) is a **HOLD for existing hedges (`2×ATR` stop `₹101.68`)**, NOT a fresh tactical BUY.
  2. Post-NSE commodity hours (`MCX` trades until 23:30 IST): on Dec 7 evening, MCX gold slipped back from ₹1.30L to ₹1.29L as USD firmed after NSE closed, warning against chasing Gold ETFs at the next open before `EMA20` is reclaimed on `> 1.2x RVOL`.

---

## 6. Data Hygiene & Execution Discipline

1. **Deduplicate Yahoo Daily Bars by `MAX(volume)` per Calendar Date:** Yahoo Finance frequently injects both `T00:00:00+05:30` and `T05:30:00+05:30` rows, stale mid-day bars alongside EOD bars, and pre-open `00:00` placeholder rows (observed on `BHARTIARTL`, `BEL`, `^NSEI`). Always keep the highest-volume row per date (`<=` latest valid market date).
2. **Audit Corporate Actions Before Ranking:** `POLICYBZR` (`-36.0%` on `2026-09-24`) and `HEG` (`-62.62%` on `2026-09-07`) showed unadjusted split/bonus drops that poison `Sharpe`, `MDD`, and `AnnVol`. Always run a `> 35%` 1-day jump/drop scan.
3. **Execution Discipline:**
   * Avoid opening gaps `> +2.0%` above reference close (`> +1.5%` if stock already jumped `> +4%` the prior session like `TCS`).
   * Wait past the `09:15–09:30 IST` opening noise window.
   * Respect SEBI's Dec 7 CAS / `15:00–15:30 IST` VWAP settlement window on late-day executions.
   * Never average down through a `2×ATR` stop-loss.
