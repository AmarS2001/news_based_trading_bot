"""
tbot.indicators – Deterministic quantitative & technical indicator formulas.

Pure computation functions using pandas / numpy / scipy.
Every function returns Python-native types suitable for JSON serialisation.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats as sp_stats

from tbot.config import (
    MAX_CIRCUIT_LOCK_DAYS_20D,
    MIN_AVG_DAILY_TURNOVER_CR,
    MIN_LIQUID_PRICE_INR,
    MIN_MEDIAN_DAILY_TURNOVER_CR,
    MIN_MEDIAN_DAILY_VOLUME,
    RISK_FREE_RATE,
    TRADING_DAYS_PER_YEAR,
)

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _to_float(v: Any) -> float:
    """Convert numpy / pandas scalar to Python float."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return float("nan")
    return float(v)


def _to_float_list(arr: Any) -> list[float]:
    """Convert array-like to a plain list[float]."""
    if arr is None:
        return []
    return [_to_float(x) for x in np.asarray(arr).ravel()]


def _ensure_array(seq: list[float] | np.ndarray | pd.Series) -> np.ndarray:
    """Coerce input to a 1-D float64 numpy array."""
    return np.asarray(seq, dtype=np.float64)


def sanitize_json(obj: Any) -> Any:
    """Recursively convert numpy types and replace NaN / Inf floats with None for strict JSON."""
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        val = float(obj)
        return None if (math.isnan(val) or math.isinf(val)) else val
    if isinstance(obj, np.ndarray):
        return [sanitize_json(v) for v in obj.tolist()]
    if isinstance(obj, dict):
        return {k: sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize_json(v) for v in obj]
    return obj


def periods_per_year_for_interval(interval: str) -> int:
    """Return annualization factor N for NSE bars (09:15-15:30 IST = 375 mins/day)."""
    mapping = {
        "1m": TRADING_DAYS_PER_YEAR * 375,
        "2m": TRADING_DAYS_PER_YEAR * 187,
        "5m": TRADING_DAYS_PER_YEAR * 75,
        "15m": TRADING_DAYS_PER_YEAR * 25,
        "30m": TRADING_DAYS_PER_YEAR * 13,
        "60m": TRADING_DAYS_PER_YEAR * 7,
        "1h": TRADING_DAYS_PER_YEAR * 7,
        "90m": TRADING_DAYS_PER_YEAR * 5,
        "1d": TRADING_DAYS_PER_YEAR,
        "1wk": 52,
        "1mo": 12,
    }
    return mapping.get(interval, TRADING_DAYS_PER_YEAR)


# ═════════════════════════════════════════════════════════════════════════════
# Category 1: Returns & Statistical Signals
# ═════════════════════════════════════════════════════════════════════════════


def simple_return(prices: list[float]) -> list[float]:
    """Period-over-period simple return.

    Formula
    -------
    R_t = (P_t − P_{t−1}) / P_{t−1}

    Returns a list of length ``len(prices) - 1``.
    """
    p = _ensure_array(prices)
    if len(p) < 2:
        return []
    ret = np.diff(p) / p[:-1]
    # Guard against division by zero (price was 0)
    ret = np.where(np.isfinite(ret), ret, float("nan"))
    return _to_float_list(ret)


def log_return(prices: list[float]) -> list[float]:
    """Period-over-period logarithmic return.

    Formula
    -------
    r_t = ln(P_t / P_{t−1})

    Returns a list of length ``len(prices) - 1``.
    """
    p = _ensure_array(prices)
    if len(p) < 2:
        return []
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = p[1:] / p[:-1]
        ret = np.log(ratio)
    ret = np.where(np.isfinite(ret), ret, float("nan"))
    return _to_float_list(ret)


def z_score(series: list[float], window: int = 20) -> dict:
    """Rolling Z-score of the last value in *series*.

    Formula
    -------
    Z_t = (X_t − μ_N) / σ_N

    Uses the last *window* observations to compute μ and σ.
    """
    s = _ensure_array(series)
    if len(s) == 0:
        return {"z_score": float("nan"), "mean": float("nan"),
                "std": float("nan"), "series_last": float("nan")}
    win = s[-window:]
    mu = float(np.nanmean(win))
    sigma = float(np.nanstd(win, ddof=1)) if len(win) > 1 else 0.0
    last = float(s[-1])
    z = (last - mu) / sigma if sigma != 0.0 else float("nan")
    return {
        "z_score": _to_float(z),
        "mean": _to_float(mu),
        "std": _to_float(sigma),
        "series_last": _to_float(last),
    }


def linear_regression_beta(
    returns_y: list[float],
    returns_x: list[float],
) -> dict:
    """OLS beta (sensitivity) of *returns_y* against *returns_x*.

    Formula
    -------
    β = Cov(R_y, R_x) / Var(R_x)
    """
    ry = _ensure_array(returns_y)
    rx = _ensure_array(returns_x)
    n = min(len(ry), len(rx))
    if n < 2:
        return {"beta": float("nan"), "alpha": float("nan"),
                "r_squared": float("nan")}
    ry, rx = ry[:n], rx[:n]
    # Drop pairs with NaN
    mask = np.isfinite(ry) & np.isfinite(rx)
    ry, rx = ry[mask], rx[mask]
    if len(ry) < 2:
        return {"beta": float("nan"), "alpha": float("nan"),
                "r_squared": float("nan")}
    slope, intercept, r_value, _p, _se = sp_stats.linregress(rx, ry)
    return {
        "beta": _to_float(slope),
        "alpha": _to_float(intercept),
        "r_squared": _to_float(r_value ** 2),
    }


def ols_spread(
    prices_y: list[float],
    prices_x: list[float],
) -> dict:
    """OLS hedge-ratio spread for pairs / stat-arb.

    Model
    -----
    P_y = α + β · P_x + ε

    The *spread* is the residual ε series.
    """
    py = _ensure_array(prices_y)
    px = _ensure_array(prices_x)
    n = min(len(py), len(px))
    if n < 2:
        return {"alpha": float("nan"), "beta": float("nan"),
                "spread": [], "current_spread": float("nan"),
                "spread_z_score": float("nan")}
    py, px = py[:n], px[:n]
    slope, intercept, _r, _p, _se = sp_stats.linregress(px, py)
    spread = py - (intercept + slope * px)
    mu = float(np.nanmean(spread))
    sigma = float(np.nanstd(spread, ddof=1)) if len(spread) > 1 else 0.0
    cur = float(spread[-1])
    sz = (cur - mu) / sigma if sigma != 0.0 else float("nan")
    return {
        "alpha": _to_float(intercept),
        "beta": _to_float(slope),
        "spread": _to_float_list(spread),
        "current_spread": _to_float(cur),
        "spread_z_score": _to_float(sz),
    }


def half_life_mean_reversion(spread: list[float]) -> dict:
    """Estimate mean-reversion half-life via OLS on lag-1 differences.

    Model
    -----
    ΔX_t = λ · X_{t−1} + α + ε_t
    τ½ = −ln 2 / λ

    ``is_mean_reverting`` is True when λ < 0 and half-life > 0.
    """
    s = _ensure_array(spread)
    if len(s) < 3:
        return {"half_life": float("nan"), "lambda": float("nan"),
                "is_mean_reverting": False}
    lag = s[:-1]
    delta = np.diff(s)
    mask = np.isfinite(lag) & np.isfinite(delta)
    lag, delta = lag[mask], delta[mask]
    if len(lag) < 2:
        return {"half_life": float("nan"), "lambda": float("nan"),
                "is_mean_reverting": False}
    slope, _intercept, _r, _p, _se = sp_stats.linregress(lag, delta)
    if slope >= 0:
        return {
            "half_life": float("inf"),
            "lambda": _to_float(slope),
            "is_mean_reverting": False,
        }
    hl = -math.log(2) / float(slope)
    return {
        "half_life": _to_float(hl),
        "lambda": _to_float(slope),
        "is_mean_reverting": bool(hl > 0),
    }


# ═════════════════════════════════════════════════════════════════════════════
# Category 2: Volatility, Risk & Performance
# ═════════════════════════════════════════════════════════════════════════════


def annualized_volatility(
    returns: list[float],
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
) -> float:
    """Annualised realised volatility.

    Formula
    -------
    σ_annual = σ_period × √N
    """
    r = _ensure_array(returns)
    r = r[np.isfinite(r)]
    if len(r) < 2:
        return float("nan")
    return _to_float(float(np.std(r, ddof=1)) * math.sqrt(periods_per_year))


def ewma_volatility(
    returns: list[float],
    lam: float = 0.94,
) -> list[float]:
    """Exponentially Weighted Moving Average (RiskMetrics-style) volatility.

    Formula
    -------
    σ²_t = λ · σ²_{t−1} + (1 − λ) · r²_t

    Returns the σ series (standard deviations, not variances).
    """
    r = _ensure_array(returns)
    if len(r) == 0:
        return []
    var = np.empty(len(r), dtype=np.float64)
    var[0] = r[0] ** 2
    for t in range(1, len(r)):
        var[t] = lam * var[t - 1] + (1 - lam) * r[t] ** 2
    return _to_float_list(np.sqrt(var))


def true_range(
    high: list[float],
    low: list[float],
    close: list[float],
) -> list[float]:
    """True Range series.

    Formula
    -------
    TR_t = max(H_t − L_t, |H_t − C_{t−1}|, |L_t − C_{t−1}|)

    First element uses H_0 − L_0 (no previous close available).
    """
    h = _ensure_array(high)
    lo = _ensure_array(low)
    c = _ensure_array(close)
    n = min(len(h), len(lo), len(c))
    if n == 0:
        return []
    h, lo, c = h[:n], lo[:n], c[:n]
    tr = np.empty(n, dtype=np.float64)
    tr[0] = h[0] - lo[0]
    if n > 1:
        hl = h[1:] - lo[1:]
        hc = np.abs(h[1:] - c[:-1])
        lc = np.abs(lo[1:] - c[:-1])
        tr[1:] = np.maximum(hl, np.maximum(hc, lc))
    return _to_float_list(tr)


def average_true_range(
    high: list[float],
    low: list[float],
    close: list[float],
    period: int = 14,
) -> dict:
    """Average True Range (ATR).

    Formula
    -------
    ATR_N = (1/N) · Σ_{i=0}^{N−1} TR_{t−i}

    Uses simple moving average of TR for the initial ATR, then Wilder
    smoothing: ATR_t = (ATR_{t−1} · (N−1) + TR_t) / N.
    """
    tr_series = true_range(high, low, close)
    tr_arr = _ensure_array(tr_series)
    if len(tr_arr) < period:
        return {"atr": float("nan"), "atr_series": _to_float_list(tr_arr)}
    atr_arr = np.empty(len(tr_arr), dtype=np.float64)
    atr_arr[:period - 1] = float("nan")
    atr_arr[period - 1] = np.mean(tr_arr[:period])
    for i in range(period, len(tr_arr)):
        atr_arr[i] = (atr_arr[i - 1] * (period - 1) + tr_arr[i]) / period
    return {
        "atr": _to_float(atr_arr[-1]),
        "atr_series": _to_float_list(atr_arr),
    }


def sharpe_ratio(
    returns: list[float],
    risk_free_rate: float = RISK_FREE_RATE,
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
) -> float:
    """Annualised Sharpe ratio.

    Formula
    -------
    Sharpe = (R̄_p − R_f / N) / σ_p × √N
    """
    r = _ensure_array(returns)
    r = r[np.isfinite(r)]
    if len(r) < 2:
        return float("nan")
    rf_per_period = risk_free_rate / periods_per_year
    excess = r - rf_per_period
    mu = float(np.mean(excess))
    sigma = float(np.std(r, ddof=1))
    if sigma == 0.0:
        return float("nan")
    return _to_float(mu / sigma * math.sqrt(periods_per_year))


def sortino_ratio(
    returns: list[float],
    risk_free_rate: float = RISK_FREE_RATE,
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
) -> float:
    """Annualised Sortino ratio (downside-deviation denominator).

    Formula
    -------
    Sortino = (R̄_p − R_f / N) / σ_downside × √N

    σ_downside uses only negative excess returns.
    """
    r = _ensure_array(returns)
    r = r[np.isfinite(r)]
    if len(r) < 2:
        return float("nan")
    rf_per_period = risk_free_rate / periods_per_year
    excess = r - rf_per_period
    mu = float(np.mean(excess))
    downside = excess[excess < 0]
    if len(downside) == 0:
        return float("inf") if mu > 0 else float("nan")
    sigma_down = float(np.sqrt(np.mean(downside ** 2)))
    if sigma_down == 0.0:
        return float("nan")
    return _to_float(mu / sigma_down * math.sqrt(periods_per_year))


def max_drawdown(prices: list[float]) -> dict:
    """Maximum drawdown (peak-to-trough percentage decline).

    Formula
    -------
    MDD = max_t  ( (max_{s≤t} V_s − V_t) / max_{s≤t} V_s )
    """
    p = _ensure_array(prices)
    if len(p) < 2:
        return {"max_drawdown": 0.0, "peak_index": 0, "trough_index": 0}
    running_max = np.maximum.accumulate(p)
    with np.errstate(divide="ignore", invalid="ignore"):
        dd = (running_max - p) / running_max
    dd = np.where(np.isfinite(dd), dd, 0.0)
    trough_idx = int(np.argmax(dd))
    peak_idx = int(np.argmax(p[: trough_idx + 1])) if trough_idx > 0 else 0
    return {
        "max_drawdown": _to_float(dd[trough_idx]),
        "peak_index": peak_idx,
        "trough_index": trough_idx,
    }


# ═════════════════════════════════════════════════════════════════════════════
# Category 3: Momentum & Trend Indicators
# ═════════════════════════════════════════════════════════════════════════════


def ema(prices: list[float], period: int = 20) -> list[float]:
    """Exponential Moving Average.

    Formula
    -------
    EMA_t = α · P_t + (1 − α) · EMA_{t−1},  α = 2 / (N + 1)
    """
    p = _ensure_array(prices)
    if len(p) == 0:
        return []
    series = pd.Series(p)
    result = series.ewm(span=period, adjust=False).mean()
    return _to_float_list(result.values)


def momentum(prices: list[float], period: int = 10) -> dict:
    """Rate-of-change and volatility-scaled momentum.

    Formula
    -------
    Mom_{t,k} = P_t / P_{t−k} − 1
    VolScaled = r_{t−k:t} / σ_{t,k}   where r = ln(P_t/P_{t−k}), σ_{t,k} = std(log_rets)*√k
    """
    p = _ensure_array(prices)
    if len(p) <= period:
        return {
            "momentum": float("nan"),
            "vol_scaled_momentum": float("nan"),
            "momentum_series": [],
        }
    with np.errstate(divide="ignore", invalid="ignore"):
        mom = p[period:] / p[:-period] - 1.0
    mom = np.where(np.isfinite(mom), mom, float("nan"))

    # Volatility-scaled momentum over last k periods
    vol_scaled = float("nan")
    with np.errstate(divide="ignore", invalid="ignore"):
        log_rets = np.diff(np.log(p[-(period + 1):]))
    log_rets = log_rets[np.isfinite(log_rets)]
    if len(log_rets) >= 2:
        cum_log_ret = float(np.sum(log_rets))
        sigma_k = float(np.std(log_rets, ddof=1)) * math.sqrt(len(log_rets))
        if sigma_k > 0:
            vol_scaled = cum_log_ret / sigma_k

    return {
        "momentum": _to_float(mom[-1]),
        "vol_scaled_momentum": _to_float(vol_scaled),
        "momentum_series": _to_float_list(mom),
    }


def rsi(prices: list[float], period: int = 14) -> dict:
    """Relative Strength Index (Wilder's smoothing).

    Formula
    -------
    RSI = 100 − 100 / (1 + RS)
    RS  = AvgGain / AvgLoss
    """
    p = _ensure_array(prices)
    if len(p) < period + 1:
        return {"rsi": float("nan"), "rsi_series": []}
    deltas = np.diff(p)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)

    rsi_arr = np.full(len(deltas), float("nan"), dtype=np.float64)

    # Seed
    avg_gain = np.mean(gains[:period])
    avg_loss = np.mean(losses[:period])
    if avg_loss == 0:
        rsi_arr[period - 1] = 100.0
    else:
        rs = avg_gain / avg_loss
        rsi_arr[period - 1] = 100.0 - 100.0 / (1.0 + rs)

    # Wilder smoothing
    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        if avg_loss == 0:
            rsi_arr[i] = 100.0
        else:
            rs = avg_gain / avg_loss
            rsi_arr[i] = 100.0 - 100.0 / (1.0 + rs)

    return {
        "rsi": _to_float(rsi_arr[-1]),
        "rsi_series": _to_float_list(rsi_arr),
    }


def macd(
    prices: list[float],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> dict:
    """Moving Average Convergence Divergence.

    Components
    ----------
    MACD line   = EMA(fast) − EMA(slow)
    Signal line = EMA(MACD line, signal)
    Histogram   = MACD line − Signal line
    """
    p = _ensure_array(prices)
    if len(p) < slow:
        return {
            "macd_line": float("nan"),
            "signal_line": float("nan"),
            "histogram": float("nan"),
            "macd_series": [],
            "signal_series": [],
            "histogram_series": [],
        }
    s = pd.Series(p)
    ema_fast = s.ewm(span=fast, adjust=False).mean()
    ema_slow = s.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    histogram = macd_line - signal_line
    return {
        "macd_line": _to_float(macd_line.iloc[-1]),
        "signal_line": _to_float(signal_line.iloc[-1]),
        "histogram": _to_float(histogram.iloc[-1]),
        "macd_series": _to_float_list(macd_line.values),
        "signal_series": _to_float_list(signal_line.values),
        "histogram_series": _to_float_list(histogram.values),
    }


def bollinger_bands(
    prices: list[float],
    period: int = 20,
    num_std: float = 2.0,
) -> dict:
    """Bollinger Bands.

    Components
    ----------
    Middle = SMA(N)
    Upper  = Middle + k · σ_N
    Lower  = Middle − k · σ_N
    %b     = (P − Lower) / (Upper − Lower)
    BW     = (Upper − Lower) / Middle
    """
    p = _ensure_array(prices)
    if len(p) < period:
        return {
            "upper": float("nan"), "middle": float("nan"),
            "lower": float("nan"), "bandwidth": float("nan"),
            "%b": float("nan"),
            "upper_series": [], "middle_series": [], "lower_series": [],
        }
    s = pd.Series(p)
    mid = s.rolling(window=period).mean()
    std = s.rolling(window=period).std(ddof=1)
    upper = mid + num_std * std
    lower = mid - num_std * std

    cur_upper = _to_float(upper.iloc[-1])
    cur_lower = _to_float(lower.iloc[-1])
    cur_mid = _to_float(mid.iloc[-1])
    cur_price = _to_float(p[-1])
    bw = (cur_upper - cur_lower) / cur_mid if cur_mid != 0 else float("nan")
    pct_b = ((cur_price - cur_lower) / (cur_upper - cur_lower)
             if (cur_upper - cur_lower) != 0 else float("nan"))
    return {
        "upper": cur_upper,
        "middle": cur_mid,
        "lower": cur_lower,
        "bandwidth": _to_float(bw),
        "%b": _to_float(pct_b),
        "upper_series": _to_float_list(upper.values),
        "middle_series": _to_float_list(mid.values),
        "lower_series": _to_float_list(lower.values),
    }


def relative_volume(volumes: list[float], period: int = 20) -> dict:
    """Relative Volume (RVOL).

    Formula
    -------
    RVOL = V_current / mean(V_{t−N … t−1})
    """
    v = _ensure_array(volumes)
    if len(v) == 0:
        return {"rvol": float("nan"), "avg_volume": float("nan"),
                "current_volume": float("nan")}
    cur = float(v[-1])
    if len(v) < 2:
        return {"rvol": float("nan"), "avg_volume": float("nan"),
                "current_volume": _to_float(cur)}
    lookback = v[max(-period - 1, -len(v)): -1]
    avg = float(np.nanmean(lookback)) if len(lookback) > 0 else 0.0
    rvol = cur / avg if avg != 0.0 else float("nan")
    return {
        "rvol": _to_float(rvol),
        "avg_volume": _to_float(avg),
        "current_volume": _to_float(cur),
    }


def liquidity_profile(
    close: list[float],
    high: list[float],
    low: list[float],
    volumes: list[float],
    *,
    period: int = 20,
    min_median_turnover_cr: float = MIN_MEDIAN_DAILY_TURNOVER_CR,
    min_avg_turnover_cr: float = MIN_AVG_DAILY_TURNOVER_CR,
    min_median_volume: int = MIN_MEDIAN_DAILY_VOLUME,
    min_price: float = MIN_LIQUID_PRICE_INR,
    max_circuit_days: int = MAX_CIRCUIT_LOCK_DAYS_20D,
) -> dict[str, Any]:
    """Assess two-way market depth and liquidity ("good buyers and sellers").

    Evaluates trailing *period* completed daily bars using median and average
    INR turnover (in Crores), median share volume, zero-volume days, and
    circuit-locked (``high == low``) sessions so one-off spikes cannot mask
    thin order books.
    """
    c = _ensure_array(close)
    h = _ensure_array(high)
    l = _ensure_array(low)
    v = _ensure_array(volumes)
    n = min(len(c), len(h), len(l), len(v))
    if n == 0:
        return {
            "bars_checked": 0,
            "latest_close": float("nan"),
            "avg_daily_turnover_cr": float("nan"),
            "median_daily_turnover_cr": float("nan"),
            "avg_daily_volume": 0,
            "median_daily_volume": 0,
            "zero_volume_days": 0,
            "circuit_lock_days": 0,
            "is_liquid": False,
            "rejection_reasons": ["no OHLCV bars"],
        }

    w = min(period, n)
    c_w = c[-w:]
    h_w = h[-w:]
    l_w = l[-w:]
    v_w = v[-w:]

    turnovers_cr = (c_w * v_w) / 1e7
    avg_turn = float(np.nanmean(turnovers_cr))
    med_turn = float(np.nanmedian(turnovers_cr))
    avg_vol = int(round(float(np.nanmean(v_w))))
    med_vol = int(round(float(np.nanmedian(v_w))))
    zero_vol_days = int(np.sum(v_w <= 0))
    circuit_days = int(np.sum(np.isclose(h_w, l_w, rtol=0.0, atol=1e-9)))
    latest_close = float(c_w[-1])

    reasons: list[str] = []
    if math.isnan(latest_close) or latest_close < min_price:
        reasons.append(f"close {latest_close:.2f} < min_price {min_price:.2f}")
    if math.isnan(med_turn) or med_turn < min_median_turnover_cr:
        reasons.append(f"median turnover {med_turn:.2f}Cr < {min_median_turnover_cr:.2f}Cr")
    if math.isnan(avg_turn) or avg_turn < min_avg_turnover_cr:
        reasons.append(f"avg turnover {avg_turn:.2f}Cr < {min_avg_turnover_cr:.2f}Cr")
    if med_vol < min_median_volume:
        reasons.append(f"median volume {med_vol} < {min_median_volume}")
    if zero_vol_days > 0:
        reasons.append(f"{zero_vol_days} zero-volume day(s)")
    if circuit_days > max_circuit_days:
        reasons.append(f"{circuit_days} circuit-lock day(s) > {max_circuit_days}")

    return {
        "bars_checked": w,
        "latest_close": round(latest_close, 2) if not math.isnan(latest_close) else float("nan"),
        "avg_daily_turnover_cr": round(avg_turn, 2) if not math.isnan(avg_turn) else float("nan"),
        "median_daily_turnover_cr": round(med_turn, 2) if not math.isnan(med_turn) else float("nan"),
        "avg_daily_volume": avg_vol,
        "median_daily_volume": med_vol,
        "zero_volume_days": zero_vol_days,
        "circuit_lock_days": circuit_days,
        "is_liquid": len(reasons) == 0,
        "rejection_reasons": reasons,
    }


# ═════════════════════════════════════════════════════════════════════════════
# Category 4: Position Sizing & Execution
# ═════════════════════════════════════════════════════════════════════════════


def kelly_criterion(
    win_prob: float,
    win_loss_ratio: float,
    fraction: float = 1.0,
) -> dict:
    """Kelly Criterion optimal bet fraction.

    Formula
    -------
    f* = p − q / b
    f_frac = c · f*

    Where p = win probability, q = 1 − p, b = win/loss ratio, c = fraction.
    """
    p = float(win_prob)
    b = float(win_loss_ratio)
    q = 1.0 - p
    if b == 0:
        full_kelly = float("-inf")
    else:
        full_kelly = p - q / b
    frac_kelly = fraction * full_kelly
    return {
        "full_kelly": _to_float(full_kelly),
        "fractional_kelly": _to_float(frac_kelly),
        "fraction_used": _to_float(fraction),
    }


def volatility_target_position_size(
    account_equity: float,
    target_vol: float,
    asset_volatility: float,
    price: float,
) -> dict:
    """Position size based on a volatility target.

    Formula
    -------
    Position Size (shares) = (Equity × σ_target) / (σ_asset × Price)
    """
    if asset_volatility == 0 or price == 0:
        return {"shares": 0, "notional": 0.0, "position_pct": 0.0}
    raw_shares = (account_equity * target_vol) / (asset_volatility * price)
    shares = int(raw_shares)
    notional = shares * price
    pct = notional / account_equity if account_equity != 0 else 0.0
    return {
        "shares": shares,
        "notional": _to_float(notional),
        "position_pct": _to_float(pct),
    }


def vwap(prices: list[float], volumes: list[float]) -> dict:
    """Volume-Weighted Average Price.

    Formula
    -------
    VWAP = Σ(P_i × Q_i) / Σ(Q_i)
    """
    p = _ensure_array(prices)
    v = _ensure_array(volumes)
    n = min(len(p), len(v))
    if n == 0:
        return {"vwap": float("nan"), "vwap_series": []}
    p, v = p[:n], v[:n]
    cum_pv = np.cumsum(p * v)
    cum_v = np.cumsum(v)
    with np.errstate(divide="ignore", invalid="ignore"):
        vwap_series = cum_pv / cum_v
    vwap_series = np.where(np.isfinite(vwap_series), vwap_series, float("nan"))
    return {
        "vwap": _to_float(vwap_series[-1]),
        "vwap_series": _to_float_list(vwap_series),
    }


def implementation_shortfall(
    arrival_price: float,
    fill_prices: list[float],
    fill_quantities: list[float],
    total_intended_qty: float,
) -> dict:
    """Implementation Shortfall (IS).

    Components
    ----------
    execution_cost = Σ(Q_i × (Fill_i − Arrival)) / (Total_Q × Arrival)
    opportunity_cost = (Total_intended − Σ Q_i) × (last_fill − Arrival) / (Total_intended × Arrival)
    total_is = execution_cost + opportunity_cost   (expressed as a fraction)
    is_bps  = total_is × 10 000
    """
    fp = _ensure_array(fill_prices)
    fq = _ensure_array(fill_quantities)
    n = min(len(fp), len(fq))
    if n == 0 or arrival_price == 0 or total_intended_qty == 0:
        return {"total_is": float("nan"), "execution_cost": float("nan"),
                "opportunity_cost": float("nan"), "is_bps": float("nan")}
    fp, fq = fp[:n], fq[:n]
    filled_qty = float(np.sum(fq))
    exec_cost = float(np.sum(fq * (fp - arrival_price)))
    exec_cost_frac = exec_cost / (total_intended_qty * arrival_price)

    unfilled = total_intended_qty - filled_qty
    last_fill = float(fp[-1])
    opp_cost_frac = (unfilled * (last_fill - arrival_price)) / (
        total_intended_qty * arrival_price
    )

    total_is = exec_cost_frac + opp_cost_frac
    return {
        "total_is": _to_float(total_is),
        "execution_cost": _to_float(exec_cost_frac),
        "opportunity_cost": _to_float(opp_cost_frac),
        "is_bps": _to_float(total_is * 10_000),
    }


# ═════════════════════════════════════════════════════════════════════════════
# Category 5: Order Book & Microstructure
# ═════════════════════════════════════════════════════════════════════════════


def microprice(
    bid_price: float,
    ask_price: float,
    bid_qty: float,
    ask_qty: float,
) -> dict:
    """Size-weighted microprice.

    Formula
    -------
    P_micro = (Q_ask × P_bid + Q_bid × P_ask) / (Q_bid + Q_ask)
    """
    total_qty = bid_qty + ask_qty
    if total_qty == 0:
        return {"microprice": float("nan"), "midprice": float("nan"),
                "spread": float("nan"), "spread_bps": float("nan")}
    mp = (ask_qty * bid_price + bid_qty * ask_price) / total_qty
    mid = (bid_price + ask_price) / 2.0
    spread = ask_price - bid_price
    spread_bps = (spread / mid * 10_000) if mid != 0 else float("nan")
    return {
        "microprice": _to_float(mp),
        "midprice": _to_float(mid),
        "spread": _to_float(spread),
        "spread_bps": _to_float(spread_bps),
    }


def order_book_imbalance(bid_qty: float, ask_qty: float) -> dict:
    """Order Book Imbalance (OBI).

    Formula
    -------
    OBI = (Q_bid − Q_ask) / (Q_bid + Q_ask)

    Range: [−1, +1].  Positive → buying pressure.
    """
    total = bid_qty + ask_qty
    if total == 0:
        return {"obi": float("nan"), "interpretation": "no liquidity"}
    obi = (bid_qty - ask_qty) / total
    if obi > 0.3:
        interp = "strong buying pressure"
    elif obi > 0.1:
        interp = "mild buying pressure"
    elif obi < -0.3:
        interp = "strong selling pressure"
    elif obi < -0.1:
        interp = "mild selling pressure"
    else:
        interp = "balanced"
    return {"obi": _to_float(obi), "interpretation": interp}


# ═════════════════════════════════════════════════════════════════════════════
# BONUS: Composite convenience function
# ═════════════════════════════════════════════════════════════════════════════


def compute_all_indicators(
    prices: list[float],
    high: list[float],
    low: list[float],
    close: list[float],
    volumes: list[float],
    benchmark_prices: list[float] | None = None,
    risk_free_rate: float = RISK_FREE_RATE,
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
) -> dict:
    """Run a comprehensive suite of indicators and return partial results on error.

    Computes: RSI, MACD, Bollinger Bands, ATR, EMA(20), EMA(50), momentum,
    relative volume, annualised volatility, Sharpe, Sortino, max drawdown,
    Z-score, and optionally beta (if *benchmark_prices* supplied).

    Each indicator is computed independently; failures are caught and the
    ``errors`` key lists any indicator that could not be calculated.
    """
    results: dict[str, Any] = {"periods_per_year": periods_per_year}
    errors: list[str] = []
    rets = simple_return(prices)

    def _safe(name: str, fn, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        try:
            results[name] = fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: {exc}")

    _safe("rsi", rsi, prices)
    _safe("macd", macd, prices)
    _safe("bollinger_bands", bollinger_bands, prices)
    _safe("atr", average_true_range, high, low, close)
    _safe("ema_20", ema, prices, 20)
    _safe("ema_50", ema, prices, 50)
    _safe("momentum", momentum, prices)
    _safe("relative_volume", relative_volume, volumes)
    _safe("liquidity", liquidity_profile, close, high, low, volumes)
    _safe("annualized_volatility", annualized_volatility, rets, periods_per_year)
    _safe("sharpe_ratio", sharpe_ratio, rets, risk_free_rate, periods_per_year)
    _safe("sortino_ratio", sortino_ratio, rets, risk_free_rate, periods_per_year)
    _safe("max_drawdown", max_drawdown, prices)
    _safe("z_score", z_score, prices)

    if benchmark_prices is not None:
        bench_rets = simple_return(benchmark_prices)
        _safe("beta", linear_regression_beta, rets, bench_rets)

    if errors:
        results["errors"] = errors
    return results


def summarize_indicator_results(
    result: dict[str, Any],
    *,
    include_series: bool = False,
    series_tail: int = 0,
) -> dict[str, Any]:
    """Return a compact indicator payload by stripping full-length bar arrays.

    When *include_series* is ``True``, returns a shallow copy of *result*
    unchanged. When ``False``, removes ``*_series`` arrays and replaces
    ``ema_20`` / ``ema_50`` lists with their latest scalar value. If
    *series_tail* > 0, preserves only the trailing *series_tail* elements
    under ``<key>_tail`` for recent-trend inspection.
    """
    if include_series:
        return dict(result)

    compact: dict[str, Any] = {}
    for key, val in result.items():
        if key in ("ema_20", "ema_50") and isinstance(val, list):
            compact[key] = val[-1] if val else None
            if series_tail > 0 and val:
                compact[f"{key}_tail"] = val[-series_tail:]
        elif isinstance(val, dict):
            sub: dict[str, Any] = {}
            for sk, sv in val.items():
                if sk.endswith("_series") and isinstance(sv, list):
                    if series_tail > 0 and sv:
                        sub[f"{sk}_tail"] = sv[-series_tail:]
                    continue
                sub[sk] = sv
            compact[key] = sub
        else:
            compact[key] = val
    return compact


def allocate_portfolio(
    capital_inr: float,
    candidates: list[dict[str, Any]],
    *,
    target_vol: float = 0.15,
    max_weight_pct: float = 0.35,
    min_cash_buffer_pct: float = 0.03,
) -> dict[str, Any]:
    """Compute an integer-share INR portfolio allocation across candidates.

    Each candidate dict requires ``symbol``, ``price`` (> 0), and
    ``annualized_volatility`` (> 0), and may optionally include ``score``
    (default 1.0) to tilt weights toward higher-conviction names.

    Uses inverse-volatility sizing capped at *max_weight_pct* per position,
    reserves *min_cash_buffer_pct* for brokerage/slippage, and converts
    target notionals into whole NSE equity shares.
    """
    if capital_inr <= 0:
        raise ValueError("capital_inr must be positive")
    if not (0 < max_weight_pct <= 1.0):
        raise ValueError("max_weight_pct must be in (0, 1]")
    if not (0 <= min_cash_buffer_pct < 1.0):
        raise ValueError("min_cash_buffer_pct must be in [0, 1)")

    investable = capital_inr * (1.0 - min_cash_buffer_pct)
    valid: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for c in candidates:
        sym = str(c["symbol"]).upper().replace(".NS", "")
        price = float(c["price"])
        vol = float(c["annualized_volatility"])
        score = float(c.get("score", 1.0))
        if price <= 0 or vol <= 0 or score <= 0:
            skipped.append({"symbol": sym, "reason": "invalid price, volatility, or score"})
            continue
        if price > investable * max_weight_pct and price > investable:
            skipped.append({"symbol": sym, "price": price, "reason": "1 share exceeds investable budget"})
            continue
        raw_weight = (target_vol / vol) * score
        valid.append({"symbol": sym, "price": price, "vol": vol, "score": score, "raw": raw_weight})

    if not valid:
        return {
            "capital_inr": round(capital_inr, 2),
            "investable_budget": round(investable, 2),
            "allocations": [],
            "skipped": skipped,
            "total_invested": 0.0,
            "cash_remaining": round(capital_inr, 2),
            "invested_pct": 0.0,
        }

    # Normalize and iteratively apply single-name max_weight_pct cap
    total_raw = sum(v["raw"] for v in valid)
    weights = {v["symbol"]: v["raw"] / total_raw for v in valid}
    capped: dict[str, float] = {}
    remaining = dict(weights)

    while remaining:
        over = {s: w for s, w in remaining.items() if w > max_weight_pct}
        if not over:
            break
        for s in over:
            capped[s] = max_weight_pct
            remaining.pop(s)
        leftover_budget = 1.0 - sum(capped.values())
        rem_sum = sum(remaining.values())
        if leftover_budget <= 0 or rem_sum <= 0:
            for s in list(remaining):
                capped[s] = 0.0
                remaining.pop(s)
            break
        scale = leftover_budget / rem_sum
        remaining = {s: w * scale for s, w in remaining.items()}

    final_weights = {**capped, **remaining}

    allocations: list[dict[str, Any]] = []
    total_invested = 0.0
    for v in valid:
        sym = v["symbol"]
        price = v["price"]
        target_notional = capital_inr * final_weights.get(sym, 0.0)
        # Keep within investable budget
        target_notional = min(target_notional, investable - total_invested)
        shares = int(target_notional // price)
        if shares <= 0:
            skipped.append({
                "symbol": sym,
                "price": price,
                "target_notional": round(target_notional, 2),
                "reason": "share price exceeds position allocation",
            })
            continue
        notional = round(shares * price, 2)
        total_invested += notional
        allocations.append({
            "symbol": sym,
            "price": round(price, 2),
            "shares": shares,
            "notional": notional,
            "weight_pct": round((notional / capital_inr) * 100.0, 2),
            "annualized_volatility": round(v["vol"], 4),
        })

    # Top up spare cash inside investable budget by adding 1 share to lowest-weight affordable positions
    allocations.sort(key=lambda a: a["weight_pct"])
    max_single_notional = capital_inr * max_weight_pct
    for a in allocations:
        spare = investable - total_invested
        if spare >= a["price"] and (a["notional"] + a["price"]) <= max_single_notional:
            a["shares"] += 1
            a["notional"] = round(a["shares"] * a["price"], 2)
            a["weight_pct"] = round((a["notional"] / capital_inr) * 100.0, 2)
            total_invested = round(sum(x["notional"] for x in allocations), 2)

    allocations.sort(key=lambda a: a["notional"], reverse=True)
    total_invested = round(total_invested, 2)
    return {
        "capital_inr": round(capital_inr, 2),
        "investable_budget": round(investable, 2),
        "allocations": allocations,
        "skipped": skipped,
        "total_invested": total_invested,
        "cash_remaining": round(capital_inr - total_invested, 2),
        "invested_pct": round((total_invested / capital_inr) * 100.0, 2),
    }
