"""Adaptive Asset Allocation (Butler, Philbrick, Gordillo, ReSolve), adapted for an Indian investor.

The idea, checked once a month:
  1. Momentum: rank a handful of ETFs (Indian large caps, next 50, banks, US tech, gold...)
     on their return over the last `mom_months` (6 by default) and keep the best `top_k` (3).
  2. Absolute filter: a chosen ETF is only held if it also beat the liquid fund over the same
     months. If it did not, its slot goes to the liquid fund. In a broad bear market this
     moves most of the money to cash automatically.
  3. Risk weights: the chosen ETFs are not held equally. Each gets weight in proportion to
     1 / (its volatility over the last `vol_days` days), so a calm asset (gold, a large-cap
     ETF) gets more money than a jumpy one. This is a simple, robust stand-in for ReSolve's
     minimum-variance step and needs no correlation estimate.
  4. Optional volatility target: if the chosen mix had a volatility above `vol_target` over
     the last `vol_days` days (using the correlations too), everything is scaled down and the
     rest goes to the liquid fund.

Weights are rounded to 5% steps so that tiny changes do not cause a trade.
The trading engine (next-day execution, costs, optional tax) is the one in dual_momentum.py.
Every function is covered by tests in tests/test_aaa.py.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from mlab import dual_momentum as DM
from mlab.dual_momentum import SAFE, DMConfig


@dataclass
class AAAConfig(DMConfig):
    mom_months: int = 6
    vol_days: int = 60
    vol_target: float | None = None      # e.g. 0.10 = 10% a year; None = off
    step: float = 0.05                    # round weights to this step

    def __post_init__(self):
        # the engine waits until the longest lookback is available
        self.lookbacks = (self.mom_months,)


def _round_weights(w: dict[str, float], step: float) -> dict[str, float]:
    """Round to `step`. Cash keeps the share it was meant to have (failed slots, volatility
    target), also rounded; the crumb left by rounding goes to the biggest holding, so rounding
    alone never puts money in cash."""
    risky = {k: v for k, v in w.items() if k != SAFE}
    cash = round((1.0 - sum(risky.values())) / step) * step
    out = {k: round(v / step) * step for k, v in risky.items()}
    resid = 1.0 - sum(out.values()) - cash
    if out and abs(resid) > 1e-12:
        big = max(out, key=out.get)
        out[big] += resid
    elif abs(resid) > 1e-12:
        cash += resid
    out = {k: round(v, 10) for k, v in out.items() if v > 1e-9}
    if cash > 1e-9:
        out[SAFE] = round(cash, 10)
    return out


def choose(prices: pd.DataFrame, t: pd.Timestamp, cfg: AAAConfig) -> tuple[dict[str, float], pd.Series]:
    """Target weights for a signal day using only prices up to and including t."""
    sc = pd.Series({a: DM.lookback_return(prices[a], t, cfg.mom_months) for a in cfg.risky + [SAFE]})
    hurdle = sc[SAFE]
    ranked = sc[cfg.risky].dropna().sort_values(ascending=False)
    chosen = list(ranked.index[:cfg.top_k])
    passing = [a for a in chosen if ranked[a] > hurdle]
    if not passing:
        return {SAFE: 1.0}, sc
    rets = prices.loc[:t, passing].pct_change(fill_method=None).iloc[-cfg.vol_days:]
    vol = rets.std() * np.sqrt(252)
    vol = vol.where(vol > 0)
    if vol.isna().any():                                 # not enough history: equal weight
        inv = pd.Series(1.0, index=passing)
    else:
        inv = 1 / vol
    risky_share = len(passing) / cfg.top_k               # failed slots stay in cash
    w = inv / inv.sum() * risky_share
    if cfg.vol_target and not vol.isna().any():
        cov = rets.cov() * 252
        port_vol = float(np.sqrt(w.values @ cov.values @ w.values))
        if port_vol > cfg.vol_target:
            w = w * cfg.vol_target / port_vol
    return _round_weights(w.to_dict(), cfg.step), sc


def backtest(prices: pd.DataFrame, cfg: AAAConfig, start=None, end=None, capital=200000.0):
    return DM.backtest(prices, cfg, start=start, end=end, capital=capital, chooser=choose)
