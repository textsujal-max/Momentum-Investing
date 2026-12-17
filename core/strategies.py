"""Strategy rules: who to hold on a signal day (spec sections 4, 5.6, 5.7 and 6.3).

Strategies only decide WHAT to hold. The engine (core/engine.py) decides how many shares,
pays the charges and the tax, so every strategy is treated the same way.
All functions read rows up to and including the signal row i only.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from core import calc
from core.config import RunConfig
from core.data import CASH, MarketData


# ------------------------------------------------------------------ signal days (6.1)
def signal_days(dates: pd.DatetimeIndex, freq: str = "monthly", anchor: str = "feb", offset: int = 0) -> set:
    """Last trading day of each period. Quarterly anchors: feb = Feb/May/Aug/Nov, mar = Mar/Jun/Sep/Dec.
    `offset` shifts the quarterly cycle by whole months (used for staggered tranches)."""
    s = pd.Series(dates, index=dates)
    if freq == "weekly":
        return set(s.groupby(dates.to_period("W-FRI")).last().values)
    ends = s.groupby(dates.to_period("M")).last()
    if freq == "quarterly":
        base = 2 if anchor == "feb" else 3
        ends = ends[[(p.month - base - offset) % 3 == 0 for p in ends.index]]
    elif freq in ("half-yearly", "semiannual"):
        ends = ends[[(p.month - 5 - offset) % 6 == 0 for p in ends.index]]
    return set(pd.DatetimeIndex(ends.values))


# ------------------------------------------------------------------ stock universe and scores
def eligible(md: MarketData, i: int, cfg: RunConfig) -> np.ndarray:
    """Column numbers of stocks that may be bought on signal row i (filters BEFORE ranking)."""
    t = md.dates[i]
    mem = md.members_on(t, "NIFTY500" if cfg.legacy else cfg.universe)
    cols = np.array(sorted(md.col[s] for s in mem if s in md.col), dtype=int)
    if len(cols) == 0:
        return cols
    raw = md.close_np[i, cols]
    ok = (md.series_np[i, cols] == 0) & ~np.isnan(raw) & (raw > cfg.min_price)
    if cfg.max_price and cfg.max_price > 0:
        ok &= raw <= cfg.max_price
    if not cfg.legacy:
        ok &= md.history_days[i, cols] >= 252
        if cfg.min_traded_value_cr > 0:
            ok &= np.nan_to_num(md.tv_med_np[i, cols]) >= cfg.min_traded_value_cr * 1e7
    return cols[ok]


def _sym(md, cols):
    return md.adj.columns[cols]


def stock_scores(md: MarketData, i: int, cfg: RunConfig, kind: str = "momentum", lowvol_w: float = 0.0,
                 cols: np.ndarray | None = None) -> pd.Series:
    """Score per stock on row i, best first. kind: momentum | lowvol (pure low-vol sleeve)."""
    if i < 260:
        return pd.Series(dtype=float)
    if cfg.legacy:
        return _legacy_scores(md, i, cfg, kind, lowvol_w)
    cols = eligible(md, i, cfg) if cols is None else cols
    if len(cols) == 0:
        return pd.Series(dtype=float)
    P = md.adj_sig_np
    names = _sym(md, cols)
    vol = pd.Series(md.vol_np[i, cols], names)
    need = [i, i - 21, i - 126, i - 252, i - 63]
    fresh = ~np.isnan(P[need][:, cols]).any(axis=0) & vol.notna().to_numpy()
    cols, names, vol = cols[fresh], names[fresh], vol[fresh]
    if kind == "lowvol":
        return calc.order_by_score(calc.pct_rank(-vol))
    r12 = pd.Series(P[i - 21, cols] / P[i - 252, cols] - 1, names)
    r6 = pd.Series(P[i - 21, cols] / P[i - 126, cols] - 1, names)
    m = cfg.momentum
    adj_ = vol if cfg.risk_adjusted else pd.Series(1.0, names)
    if m == "blend":
        s = (calc.pct_rank(r12 / adj_) + calc.pct_rank(r6 / adj_)) / 2
        s = s[r12 > 0]
    elif m == "nse":
        r12n = pd.Series(P[i, cols] / P[i - 252, cols] - 1, names)
        r6n = pd.Series(P[i, cols] / P[i - 126, cols] - 1, names)
        s = calc.nse_style_score(r6n, r12n, adj_)
    elif m == "12-1":
        s = (r12 / adj_)[r12 > 0]
    elif m == "6-1":
        s = (r6 / adj_)[r6 > 0]
    elif m == "3m":
        r3 = pd.Series(P[i, cols] / P[i - 63, cols] - 1, names)
        s = (r3 / adj_)[r3 > 0]
    else:
        raise ValueError(m)
    if lowvol_w > 0:
        s = calc.score_with_lowvol(s, vol, lowvol_w)
    return calc.order_by_score(s.dropna())


def _legacy_scores(md, i, cfg, kind, lowvol_w):
    """Exactly the research engine (pitbt.engine.PITData.scores): ranks taken across all EQ members
    and only then filtered. Kept to reproduce the dashboard numbers."""
    t = md.dates[i]
    mem = md.members_on(t, "NIFTY500" if cfg.legacy else cfg.universe)
    cols = np.array(sorted(md.col[s] for s in mem if s in md.col), dtype=int)
    cols = cols[md.series_np[i, cols] == 0]
    names = _sym(md, cols)
    P = md.adj_sig_np
    raw = md.close_np[i, cols]
    traded = md.traded_np[i, cols]
    vol = pd.Series(md.vol_np[i, cols], names)
    if kind == "lowvol":
        ok = ~np.isnan(P[i, cols]) & (raw > 20) & traded
        s = (-vol).rank(pct=True)[ok & vol.notna().to_numpy()]
        return calc.order_by_score(s)
    p = P[[i - 252, i - 126, i - 21, i]][:, cols]
    ok = ~np.isnan(p).any(axis=0) & (np.nan_to_num(raw) > 20) & traded
    r12 = pd.Series(p[2] / p[0] - 1, names); r6 = pd.Series(p[2] / p[1] - 1, names)
    s = ((r12 / vol).rank(pct=True) + (r6 / vol).rank(pct=True)) / 2
    s = calc.order_by_score(s[ok & vol.notna().to_numpy() & (r12 > 0).to_numpy()])
    if lowvol_w > 0 and not s.empty:
        v = vol[s.index]
        s = calc.order_by_score((s.rank(pct=True) + (-v).rank(pct=True)) / 2)
    return s


def build_target_list(ranked: pd.Series, held: list[str], n: int, buffer: float,
                      exclude: set | None = None, industry: dict | None = None,
                      max_per_industry: int | None = None) -> list[str]:
    """6.3: keep holdings ranked within N x buffer (best N of them), fill the rest with the
    best-ranked stocks not held. Optional sector cap (control 6)."""
    exclude = exclude or set()
    ranks = pd.Series(np.arange(1, len(ranked) + 1), index=ranked.index)
    keep = [s for s in held if s in ranks.index and ranks[s] <= n * buffer and s not in exclude]
    keep = sorted(keep, key=lambda s: ranks[s])[:n]
    out = list(keep)
    count: dict = {}
    if max_per_industry:
        for s in out:
            g = (industry or {}).get(s)
            if g:
                count[g] = count.get(g, 0) + 1
    for s in ranked.index:
        if len(out) >= n:
            break
        if s in out or s in exclude:
            continue
        if max_per_industry:
            g = (industry or {}).get(s)
            if g and count.get(g, 0) >= max_per_industry:
                continue
            if g:
                count[g] = count.get(g, 0) + 1
        out.append(s)
    return out          # kept holdings (best rank first), then new names in rank order


# ------------------------------------------------------------------ ETF rules (5.7)
def etf_momentum(px: pd.DataFrame, t: pd.Timestamp, months: int) -> pd.Series:
    """Calendar-month lookback; months = 0 means the blend of 1, 3, 6 and 12 months."""
    lbs = (1, 3, 6, 12) if months == 0 else (months,)
    out = {}
    for a in px.columns:
        v = [calc.lookback_return_months(px[a], t, m) for m in lbs]
        out[a] = np.nan if any(np.isnan(v)) else float(np.mean(v))
    return pd.Series(out)


def etf_weights(px: pd.DataFrame, t: pd.Timestamp, cfg: RunConfig, hurdle_add: float = 0.0,
                legacy_equal: bool | None = None) -> tuple[dict, pd.Series]:
    """D: equal weight across the best k that beat the liquid fund. E, F: inverse-volatility weights,
    scaled by passing/k, rounded to 5% steps. px must include the CASH column and stop at t."""
    risky = [c for c in px.columns if c != CASH]
    sc = etf_momentum(px, t, cfg.etf_lookback)
    months = cfg.etf_lookback or 6
    hurdle = sc[CASH] + hurdle_add * months / 12
    ranked = sc[risky].dropna().sort_values(ascending=False, kind="mergesort")
    chosen = list(ranked.index[: cfg.top_k])
    passing = [a for a in chosen if ranked[a] > hurdle]
    equal = (cfg.strategy == "D") if legacy_equal is None else legacy_equal
    if not passing:
        return {CASH: 1.0}, sc
    if equal:
        w = {a: 1.0 / cfg.top_k for a in passing}
        c = 1.0 - sum(w.values())
        if c > 1e-9:
            w[CASH] = c
        return w, sc
    rets = px.loc[:t, passing].pct_change(fill_method=None).iloc[-cfg.vol_days:]
    vol = rets.std() * np.sqrt(252)
    w = calc.inverse_vol_weights(vol, cfg.top_k)
    if cfg.controls.vol_target and not vol.isna().any():
        cov = (rets.cov() * 252).to_numpy()
        w = w * calc.vol_target_scale(w.to_numpy(), cov, cfg.controls.vol_target_level)
    return calc.round_weights(w.to_dict(), cfg.weight_step, CASH), sc
