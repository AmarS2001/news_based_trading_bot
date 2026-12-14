---
name: tbot-self-tune
description: >-
  Incremental post-hoc audit, honest scoring, and self-correction workflow for tbot
  trading verdicts. Use when the user asks to review past verdicts, score prediction
  accuracy against realized NSE prices, log evaluations into SQLite, or calibrate
  confidence and screening thresholds.
---

# tbot Self-Evaluation & Tuning Skill

Audits all stored `tbot` verdicts (`verdicts` table) against realized, calendar-date-deduplicated NSE OHLCV bars and `^NSEI` benchmark returns, persists honest scores to `verdict_evaluations` and `self_tuning_runs`, and tunes screening/confidence rules without hallucinating prices.

## Workflow

1. **Ensure Latest EOD Data & Evaluate All Verdicts**
   Run the deterministic evaluator script (use `--max-date` set to the latest completed NSE EOD date `YYYY-MM-DD`; add `--fetch` if new sessions have closed since the last fetch):
   ```bash
   .venv/bin/python .agents/skills/tbot-self-tune/scripts/evaluate_verdicts.py \
     --max-date YYYY-MM-DD --fetch --save-run "audit_YYYYMMDD"
   ```
   *This deduplicates `ohlcv_bars` by `substr(timestamp,1,10)` using highest volume (so partial intraday bars never overwrite full EOD bars), anchors each verdict within `[ist_date - 7d, ist_date]`, marks future/unclosed targets `PENDING`, and upserts all rows into `verdict_evaluations` + logs an aggregate scorecard in `self_tuning_runs`.*

2. **Inspect Worst Misses & Calibration Errors**
   Query `verdict_evaluations` and `self_tuning_runs` via `tbot` MCP `run_readonly_sql` to inspect:
   - `BUY` misses & stop breaches (`outcome_status != 'CORRECT'`)
   - `HOLD` false alarms (`outcome_status = 'WRONG'`, broken down by `avoid_chasing`, `falling_knife`, `headline_trap`, `macro_rate_risk`)
   - Brier score (`brier_error`) vs stated `confidence`

3. **Apply Self-Corrections to Active Pending Verdicts**
   Check any `PENDING` verdicts in `verdict_evaluations` against the latest `tuned_params_json` in `self_tuning_runs`:
   - Never assign `confidence > 0.65` on `avoid_chasing` `HOLD` alerts when `Sharpe > 1.5`.
   - Never issue high-confidence `macro_rate_risk` `HOLD` calls while `Close > EMA20 > EMA50` and `Sharpe > 1.5` (wait for `Close < EMA20`).
   - Prefer `BUY` candidates with `Sharpe >= 1.0` and verified `RVOL` over low-Sharpe defensive drags when `^NSEI` is in an uptrend.
   - Persist any recalibrated active verdicts via `save_trading_verdict` / `save_trading_verdicts_batch` with `position_context` tagged `self_tuned_<date>`.
   - Append newly discovered empirical patterns or threshold updates to [learnings.md](../../../learnings.md) and refine [../verdict/SKILL.md](../verdict/SKILL.md) if a rule changed.

4. **Validation**
   Verify row counts and latest audit run via `run_readonly_sql`:
   ```sql
   SELECT outcome_status, COUNT(*), ROUND(AVG(honest_score), 3)
   FROM verdict_evaluations
   WHERE is_duplicate_run = 0
   GROUP BY outcome_status;
   ```
