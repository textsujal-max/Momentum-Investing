"""Small, pure formulas (spec section 5). Arrays in, numbers or arrays out. No files, no network.

Every function here has a hand-checked test in tests/test_core_calc.py.
P = adjusted close; i = row of the signal day; counts are trading days unless stated.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252


# ------------------------------------------------------------------ 5.1 / 5.2 returns
def daily_returns(adj: np.ndarray) -> np.ndarray:
    """Return from the previous *traded* price. A day with no trade gives NaN, never 0."""
    a = pd.DataFrame(adj)
    r = a.ffill().pct_change(fill_method=None).where(a.notna())
    return r.to_numpy()


def lookback_return(adj_filled: np.ndarray, i: int, lookback: int, skip: int = 0) -> np.ndarray:
    """R(L, S) = P[i - S] / P[i - L] - 1. 12-1 = (252, 21); 6-1 = (126, 21).
    adj_filled = prices forward-filled (max 5 sessions, the staleness rule)."""
    if i - lookback < 0:
        return np.full(adj_filled.shape[1:], np.nan)
    return adj_filled[i - skip] / adj_filled[i - lookback] - 1


def lookback_return_months(s: pd.Series, t: pd.Timestamp, months: int) -> float:
    """Calendar-month lookback (ETF strategies): price on t / last price on or before t - months."""
    s = s.dropna()
    past = s.loc[: t - pd.DateOffset(months=months)]
    if past.empty or t not in s.index:
        return np.nan
    return float(s.loc[t] / past.iloc[-1] - 1)


# ------------------------------------------------------------------ 5.3 volatility
def rolling_vol(adj: np.ndarray, window: int = 252, min_valid: int = 200, cap: float | None = 0.5) -> np.ndarray:
    """Annualised stdev of daily returns over the last `window` rows (>= min_valid valid days).
    Stock returns are capped at +/-50% so one bad print does not dominate."""
    r = pd.DataFrame(daily_returns(adj))
    if cap is not None:
        r = r.clip(-cap, cap)
    return (r.rolling(window, min_periods=min_valid).std() * np.sqrt(TRADING_DAYS)).to_numpy()


def vol_of(returns: np.ndarray) -> float:
    r = returns[~np.isnan(returns)]
    return float(np.std(r, ddof=1) * np.sqrt(TRADING_DAYS)) if len(r) > 1 else np.nan


# ------------------------------------------------------------------ 5.5 ranks
def pct_rank(x: pd.Series) -> pd.Series:
    """Percentile rank 0..1, ties share the average rank (pandas rank(pct=True))."""
    return x.rank(pct=True)


def order_by_score(score: pd.Series) -> pd.Series:
    """Highest score first; equal scores broken alphabetically (same inputs -> same picks)."""
    return score.sort_index().sort_values(ascending=False, kind="mergesort")


# ------------------------------------------------------------------ 5.6 scores
def score_risk_adjusted_blend(r12: pd.Series, r6: pd.Series, vol: pd.Series) -> pd.Series:
    """A and B: (rank of R(252,21)/vol + rank of R(126,21)/vol) / 2, only stocks with R12-1 > 0.
    Ranks are taken across the eligible set passed in (filters first, ranks after)."""
    s = (pct_rank(r12 / vol) + pct_rank(r6 / vol)) / 2
    return s[r12 > 0]


def score_with_lowvol(mom_score: pd.Series, vol: pd.Series, weight: float = 0.5) -> pd.Series:
    """C (weight 0.5) and the low-vol tilt control: blend of momentum-score rank and low-vol rank."""
    if mom_score.empty:
        return mom_score
    return (1 - weight) * pct_rank(mom_score) + weight * pct_rank(-vol.reindex(mom_score.index))


def nse_style_score(r6: pd.Series, r12: pd.Series, vol: pd.Series) -> pd.Series:
    """Nifty200 Momentum 30 idea: z-scores of vol-adjusted 6m and 12m returns, averaged to Z,
    then 1 + Z if Z >= 0 else 1 / (1 - Z). Check against NSE's methodology before relying on it."""
    def z(x):
        return (x - x.mean()) / x.std(ddof=0)
    zz = (z(r6 / vol) + z(r12 / vol)) / 2
    return pd.Series(np.where(zz >= 0, 1 + zz, 1 / (1 - zz)), index=zz.index)


def nse_normalise(z: float) -> float:
    return 1 + z if z >= 0 else 1 / (1 - z)


# ------------------------------------------------------------------ 5.7 ETF weights
def inverse_vol_weights(vols: pd.Series, k: int) -> pd.Series:
    """Inverse-vol weights for the passing assets, scaled by (passing count / k): the rest is cash."""
    if vols.empty:
        return vols
    if vols.isna().any() or (vols <= 0).any():
        inv = pd.Series(1.0, index=vols.index)
    else:
        inv = 1 / vols
    return inv / inv.sum() * (len(vols) / k)


def round_weights(w: dict[str, float], step: float = 0.05, cash_key: str = "CASH") -> dict[str, float]:
    """Round risky weights to `step`; cash keeps its intended share (also rounded); the rounding
    crumb goes to the biggest holding, never to cash."""
    risky = {a: v for a, v in w.items() if a != cash_key}
    cash = round((1.0 - sum(risky.values())) / step) * step
    out = {a: round(v / step) * step for a, v in risky.items()}
    resid = 1.0 - sum(out.values()) - cash
    if out and abs(resid) > 1e-12:
        big = max(sorted(out), key=lambda a: out[a])
        out[big] += resid
    elif abs(resid) > 1e-12:
        cash += resid
    out = {a: round(v, 10) for a, v in out.items() if v > 1e-9}
    if cash > 1e-9:
        out[cash_key] = round(cash, 10)
    return out


def vol_target_scale(weights: np.ndarray, cov: np.ndarray, target: float) -> float:
    """Scale factor <= 1 so the portfolio's volatility (full covariance) is at most `target`."""
    pv = float(np.sqrt(weights @ cov @ weights))
    return min(1.0, target / pv) if pv > 0 else 1.0


# ------------------------------------------------------------------ 5.8 cash
def cash_index(dates: pd.DatetimeIndex, rates_pct: dict[int, float], fee: float = 0.002,
               fixed: float | None = None) -> pd.Series:
    """Value of Rs 1 in a liquid fund on each trading day. Grows every calendar day at that
    year's 91-day T-bill yield minus the fee: C_t = C_{t-1} x (1 + y - fee)^(d/365)."""
    y = np.array([fixed + fee if fixed is not None else year_rate(rates_pct, d.year) / 100 for d in dates]) - fee
    gap = np.diff(dates.values).astype("timedelta64[D]").astype(float)
    growth = np.concatenate([[1.0], (1 + y[1:]) ** (gap / 365.0)])
    return pd.Series(np.cumprod(growth), dates, name="CASH")


def year_rate(rates_pct: dict[int, float], year: int) -> float:
    """That year's rate; years after the table use the last known year, before it the first."""
    if year in rates_pct:
        return rates_pct[year]
    ys = sorted(rates_pct)
    return rates_pct[ys[-1]] if year > ys[-1] else rates_pct[ys[0]]


def floor_shares(amount: float, price: float, headroom: float = 0.003) -> int:
    """Whole shares that fit in `amount`, keeping 0.3% room for charges."""
    if price <= 0 or not np.isfinite(price) or amount <= 0:
        return 0
    return int(np.floor(amount / (price * (1 + headroom))))
