"""Market regimes: uptrend, sideways, downtrend (spec section 8).

Each label on day t uses only closes up to and including t.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

UP, SIDE, DOWN = "Uptrend", "Sideways", "Downtrend"
DEFINITIONS = {
    "price_slope": "Price and slope vs 200-DMA (3 states)",
    "price_dma": "Price vs 200-DMA (2 states)",
    "cross": "50/200 moving-average cross",
    "abs_mom": "Absolute momentum (12m return vs liquid fund)",
    "breadth": "Breadth (% of stocks above their own 200-DMA)",
    "vote": "Vote of three (price, absolute momentum, breadth)",
}


def _confirm(raw: pd.Series, k: int) -> pd.Series:
    """A new label is accepted only after it has held for k consecutive closes."""
    if k <= 1:
        return raw
    out = []
    cur = None
    run_lab, run_len = None, 0
    for v in raw.values:
        if v == run_lab:
            run_len += 1
        else:
            run_lab, run_len = v, 1
        if cur is None or (v != cur and run_len >= k):
            cur = v
        out.append(cur)
    return pd.Series(out, raw.index)


def price_vs_dma(index: pd.Series, dma: int = 200, band: float = 0.0) -> pd.Series:
    """+1 above, -1 below, carrying the previous state while inside the +/- band (hysteresis)."""
    ma = index.rolling(dma).mean()
    out, state = [], np.nan
    for p, m in zip(index.values, ma.values):
        if np.isnan(m):
            out.append(np.nan); continue
        if p > m * (1 + band):
            state = 1
        elif p < m * (1 - band):
            state = -1
        elif np.isnan(state):
            state = 1 if p >= m else -1
        out.append(state)
    return pd.Series(out, index.index)


def labels(index: pd.Series, definition: str = "price_slope", dma: int = 200, band: float = 0.0,
           confirm: int = 1, cash: pd.Series | None = None, breadth: pd.Series | None = None) -> pd.Series:
    """Daily regime labels for an index level series."""
    index = index.dropna()
    ma = index.rolling(dma).mean()
    pv = price_vs_dma(index, dma, band)
    if definition == "price_slope":
        slope = ma - ma.shift(21)
        lab = np.where((pv > 0) & (slope > 0), UP, np.where((pv < 0) & (slope < 0), DOWN, SIDE))
    elif definition == "price_dma":
        lab = np.where(pv > 0, UP, DOWN)
    elif definition == "cross":
        fast = index.rolling(50).mean()
        lab = np.where(fast > ma, UP, DOWN)
    elif definition in ("abs_mom", "vote", "breadth"):
        am = _abs_mom(index, cash)
        br = breadth.reindex(index.index).ffill() if breadth is not None else pd.Series(np.nan, index.index)
        if definition == "abs_mom":
            lab = np.where(am > 0, UP, DOWN)
        elif definition == "breadth":
            lab = np.where(br > 0.6, UP, np.where(br < 0.4, DOWN, SIDE))
        else:
            up = (pv > 0).astype(int) + (am > 0).astype(int) + (br > 0.6).astype(int)
            dn = (pv < 0).astype(int) + (am < 0).astype(int) + (br < 0.4).astype(int)
            lab = np.where(up >= 2, UP, np.where(dn >= 2, DOWN, SIDE))
    else:
        raise ValueError(f"unknown regime definition {definition}")
    lab = pd.Series(lab, index.index)
    lab[ma.isna()] = SIDE if definition != "price_dma" else UP
    return _confirm(lab, confirm)


def _abs_mom(index: pd.Series, cash: pd.Series | None) -> pd.Series:
    """Index 12-month return minus the liquid fund's 12-month return (calendar months)."""
    def r12(s):
        past = s.reindex(s.index - pd.DateOffset(months=12), method="ffill").values
        return pd.Series(s.values / past - 1, s.index)
    out = r12(index)
    if cash is not None:
        c = cash.reindex(index.index, method="ffill")
        out = out - r12(c)
    return out


def breadth_series(adj_filled: pd.DataFrame, members_mask: pd.DataFrame, dma: int = 200) -> pd.Series:
    """Share of universe members above their own 200-DMA each day."""
    ma = adj_filled.rolling(dma, min_periods=dma).mean()
    above = (adj_filled > ma) & members_mask & ma.notna()
    n = (members_mask & ma.notna()).sum(axis=1)
    return (above.sum(axis=1) / n.replace(0, np.nan))
