"""Shared test helpers: a tiny made-up market so engine rules can be checked by hand."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.data import MarketData  # noqa: E402


def make_md(n_days=700, n_stocks=30, seed=0, start="2014-01-01", prices=None, index=None) -> MarketData:
    """Random-walk stocks that are all index members, plus three ETFs and two indices."""
    rng = np.random.default_rng(seed)
    d = pd.bdate_range(start, periods=n_days)
    syms = [f"S{j:02d}" for j in range(n_stocks)]
    if prices is None:
        drift = rng.normal(0.0004, 0.0006, n_stocks)
        r = rng.normal(drift, 0.018, (n_days, n_stocks))
        prices = 100 * np.exp(np.cumsum(r, axis=0))
    adj = pd.DataFrame(prices, d, syms)
    close = adj.copy()
    opn = adj.shift(1).bfill()
    value = pd.DataFrame(5e8, d, syms)
    series = pd.DataFrame(0, d, syms).astype("int8")
    me = pd.Series(d, index=d).groupby(d.to_period("M")).last()
    members = pd.DataFrame([(t, s, "test") for t in [d[0]] + list(me.values) for s in syms],
                           columns=["date", "symbol", "source"])
    stops = pd.DataFrame(columns=["symbol", "first_trade", "last_trade", "last_close", "last_series", "high_1y",
                                  "fall_from_high", "exit_day", "treatment", "reason", "was_in_universe"])
    er = rng.normal(0.0003, 0.01, (n_days, 3))
    etf = pd.DataFrame(100 * np.exp(np.cumsum(er, axis=0)), d, ["NIFTYBEES", "MON100", "GOLDBEES"])
    info = pd.DataFrame({"tax_class": ["equity", "other", "other"], "stt_sell_pct": [0.001, 0, 0]},
                        index=["NIFTYBEES", "MON100", "GOLDBEES"])
    if index is None:
        index = adj.mean(axis=1)
    idx = pd.DataFrame({"NIFTY50": index, "NIFTY500": index, "MIDCAP50": index})
    return MarketData(adj=adj, close=close, open=opn, value=value, series=series, members=members, stops=stops,
                      etf=etf, etf_info=info, index=idx, cash_rates={y: 6.0 for y in range(2010, 2030)},
                      version="test")


@pytest.fixture
def md_small():
    return make_md()
