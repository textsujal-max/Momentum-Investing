"""Dual Momentum tests with answers worked out by hand. Run with:  pytest -q"""
import numpy as np
import pandas as pd
import pytest

from mlab import dual_momentum as DM
from mlab.dual_momentum import SAFE


def bdays(n, start="2020-01-01"):
    return pd.bdate_range(start, periods=n)


def table(idx, **daily):
    """Price table where each asset grows by a fixed daily rate (can be a function of day)."""
    out = {}
    for name, r in daily.items():
        rr = np.array([r(i) if callable(r) else r for i in range(len(idx))])
        rr[0] = 0.0
        out[name] = 100 * np.cumprod(1 + rr)
    return pd.DataFrame(out, idx)


# ---------------------------------------------------------------- cash asset
def test_cash_index_constant_rate_is_exact():
    idx = pd.DatetimeIndex(["2021-01-01", "2021-07-02", "2022-01-01"])
    c = DM.cash_index(idx, constant=0.06, fee=0.0)
    assert c.iloc[0] == 1.0
    assert c.iloc[-1] == pytest.approx(1.06, rel=1e-9)        # exactly 365 days later


def test_cash_index_uses_year_rate_minus_fee():
    idx = pd.bdate_range("2019-01-01", "2019-12-31")
    c = DM.cash_index(idx, rates={2019: 6.0}, fee=0.002)
    days = (idx[-1] - idx[0]).days
    assert c.iloc[-1] == pytest.approx(1.058 ** (days / 365), rel=1e-9)


# ---------------------------------------------------------------- signals
def test_lookback_return_uses_price_on_or_before():
    idx = pd.DatetimeIndex(["2020-01-31", "2020-02-28", "2021-01-29", "2021-02-26"])
    s = pd.Series([100, 105, 120, 126.0], idx)
    # 12 months before 2021-02-26 is 2020-02-26 -> last price on/before it is 2020-01-31
    assert DM.lookback_return(s, pd.Timestamp("2021-02-26"), 12) == pytest.approx(0.26)
    assert np.isnan(DM.lookback_return(s, pd.Timestamp("2020-02-28"), 12))   # not enough history


def test_blended_score_is_average():
    idx = pd.bdate_range("2019-01-01", "2021-01-01")
    s = pd.Series(np.linspace(100, 200, len(idx)), idx)
    t = idx[-1]
    want = np.mean([DM.lookback_return(s, t, 3), DM.lookback_return(s, t, 12)])
    assert DM.momentum_score(s, t, (3, 12)) == pytest.approx(want)


def test_choose_picks_strongest_if_it_beats_cash():
    idx = bdays(400)
    px = table(idx, IN=0.0010, US=0.0005, CASH=0.0002)
    w, sc = DM.choose(px, idx[-1], DM.DMConfig(risky=["IN", "US"]))
    assert w == {"IN": 1.0}
    assert sc["IN"] > sc["US"] > sc[SAFE]


def test_choose_goes_to_cash_when_best_loses_to_cash():
    idx = bdays(400)
    px = table(idx, IN=-0.0005, US=0.0001, CASH=0.0002)     # US best, but below cash
    w, _ = DM.choose(px, idx[-1], DM.DMConfig(risky=["IN", "US"]))
    assert w == {SAFE: 1.0}
    w2, _ = DM.choose(px, idx[-1], DM.DMConfig(risky=["IN", "US"], absolute=False))
    assert w2 == {"US": 1.0}                                # relative-only stays invested


def test_choose_top2_each_slot_checked_separately():
    idx = bdays(400)
    px = table(idx, A=0.0010, B=0.0001, C=-0.001, CASH=0.0002)
    w, _ = DM.choose(px, idx[-1], DM.DMConfig(risky=["A", "B", "C"], top_k=2))
    assert w == {"A": 0.5, SAFE: 0.5}


# ---------------------------------------------------------------- backtest
def test_backtest_follows_winner_and_charges_costs():
    idx = bdays(600)
    px = table(idx, IN=0.0008, US=0.0001, CASH=0.0)
    r = DM.backtest(px, DM.DMConfig(risky=["IN", "US"], cost_per_side=0.001), capital=100.0)
    assert set(r.log["holding"]) == {"IN"}
    # one buy of 100 at 0.1% cost, then IN's growth from the first trade day
    first = r.equity.index[0]
    growth = px["IN"].iloc[-1] / px["IN"].loc[first]
    assert r.equity.iloc[-1] == pytest.approx(100 / 1.001 * growth, rel=1e-9)
    assert r.costs_paid == pytest.approx(100 / 1.001 * 0.001, rel=1e-9)


def test_no_look_ahead_trade_happens_next_day():
    """A crash that starts the day after a signal must NOT be avoided by that signal."""
    idx = bdays(600)
    crash_day = 400
    px = table(idx, IN=lambda i: 0.001 if i < crash_day else -0.01, CASH=0.0)
    r = DM.backtest(px, DM.DMConfig(risky=["IN"], cost_per_side=0.0))
    for _, row in r.log.iterrows():
        assert row["trade_date"] > row["signal_date"]
        pos = idx.get_loc(row["trade_date"])
        assert pos == idx.get_loc(row["signal_date"]) + 1
    # strategy still holds IN on the crash day (signal before it was positive)
    held = r.log[r.log["trade_date"] <= idx[crash_day]]["holding"].iloc[-1]
    assert held == "IN"


def test_switches_to_cash_after_a_long_fall_and_back():
    idx = bdays(1100)
    # up for 300 days, down for 400, up again
    f = lambda i: 0.001 if i < 300 else (-0.001 if i < 700 else 0.002)
    px = table(idx, IN=f, CASH=0.00005)
    r = DM.backtest(px, DM.DMConfig(risky=["IN"], cost_per_side=0.0))
    seq = r.log["holding"].tolist()
    assert "CASH" in seq and seq[0] == "IN" and seq[-1] == "IN"
    assert DM.switches_per_year(r.log) > 0
    assert DM.time_in(r.log).sum() == pytest.approx(1.0)


def test_zero_cost_value_equals_chained_returns():
    idx = bdays(900)
    f = lambda i: 0.0015 if (i // 150) % 2 == 0 else -0.0012
    px = table(idx, IN=f, US=0.0003, CASH=0.0001)
    r = DM.backtest(px, DM.DMConfig(risky=["IN", "US"], cost_per_side=0.0), capital=1.0)
    # rebuild by hand: each day's return comes from the asset chosen at the last trade
    rets = px.pct_change().fillna(0)
    held = pd.Series(np.nan, idx, dtype=object)
    for _, row in r.log.iterrows():
        held.loc[row["trade_date"]] = row["holding"]
    held = held.ffill().loc[r.equity.index]
    daily = [rets.at[d, h] for d, h in zip(held.index[1:], held.shift(1).iloc[1:])]
    assert r.equity.iloc[-1] == pytest.approx(np.prod(1 + np.array(daily)), rel=1e-9)


# ---------------------------------------------------------------- tax
def test_tax_equity_short_and_long():
    assert DM.tax_due(10000, 0, 0, 0, 0) == pytest.approx(2000)               # 20% short-term
    assert DM.tax_due(0, 225000, 0, 0, 0) == pytest.approx(12500)             # 12.5% above 1.25L
    assert DM.tax_due(0, 100000, 0, 0, 0) == 0


def test_tax_losses_offset():
    # short-term loss of 5k offsets the slab-taxed liquid fund gain first
    assert DM.tax_due(-5000, 0, 0, 0, 8000) == pytest.approx(0.30 * 3000)
    # long-term loss cannot offset short-term gain
    assert DM.tax_due(10000, -10000, 0, 0, 0) == pytest.approx(2000)
    # gold/US long-term: 12.5%, no exemption
    assert DM.tax_due(0, 0, 0, 40000, 0) == pytest.approx(5000)


def test_backtest_with_tax_pays_less_than_gain():
    idx = bdays(1100)
    f = lambda i: 0.001 if i < 300 else (-0.001 if i < 700 else 0.002)
    px = table(idx, IN=f, CASH=0.0002)
    a = DM.backtest(px, DM.DMConfig(risky=["IN"]))
    b = DM.backtest(px, DM.DMConfig(risky=["IN"], tax=True))
    assert b.taxes_paid > 0
    assert b.equity.iloc[-1] < a.equity.iloc[-1]
