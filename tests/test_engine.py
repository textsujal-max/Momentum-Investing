"""Tests with answers worked out by hand. Run with:  pytest -q"""
import numpy as np
import pandas as pd
import pytest

from mlab import engine as E


def bdays(n, start="2020-01-01"):
    return pd.bdate_range(start, periods=n)


def growth(n, daily, start=100.0, idx=None):
    idx = idx if idx is not None else bdays(n)
    return pd.Series(start * (1 + daily) ** np.arange(n), idx)


# ---------------------------------------------------------------- statistics
def test_cagr_exact():
    idx = pd.DatetimeIndex(["2020-01-01", "2022-01-01"])
    e = pd.Series([100.0, 121.0], idx)
    s = E.stats(e)
    years = (idx[1] - idx[0]).days / 365.25
    assert s["CAGR"] == pytest.approx(1.21 ** (1 / years) - 1, abs=1e-12)
    assert s["Total return"] == pytest.approx(0.21)


def test_max_drawdown():
    e = pd.Series([100, 120, 60, 90, 130.0], bdays(5))
    assert E.drawdown(e).min() == pytest.approx(-0.5)
    assert E.stats(e)["Max drawdown"] == pytest.approx(-0.5)


def test_yearly_returns():
    idx = pd.DatetimeIndex(["2020-06-30", "2020-12-31", "2021-12-31"])
    e = pd.Series([100, 110, 99.0], idx)
    y = E.yearly_returns({"x": e})["x"]
    assert y[2020] == pytest.approx(0.10)
    assert y[2021] == pytest.approx(-0.10)


# ---------------------------------------------------------------- calendars
def test_monthly_rebalance_is_last_trading_day():
    idx = bdays(70, "2021-01-01")
    d = E.rebalance_dates(idx, "M")
    assert pd.Timestamp("2021-01-29") in d   # Jan 31 2021 was a Sunday
    assert pd.Timestamp("2021-02-26") in d
    assert all(x in idx for x in d)


def test_quarterly_and_weekly_counts():
    idx = bdays(260, "2021-01-04")
    assert len(E.rebalance_dates(idx, "Q")) == 4
    w = E.rebalance_dates(idx, "W")
    assert len(w) == 52
    assert len(E.rebalance_dates(idx, "2W")) == 26


# ---------------------------------------------------------------- signals
def make_prices(n=400):
    idx = bdays(n)
    cols = {f"S{i}": growth(n, 0.0002 * i, idx=idx) for i in range(1, 11)}
    return pd.DataFrame(cols)


def test_momentum_values_exact():
    px = make_prices()
    t = px.index[-1]
    tab = E.momentum_table(px, t)
    g = 1.0002 * 3
    # S3 grows (1+0.0006) per day: 12-1 return = 1.0006^(252-21) - 1
    assert tab.at["S3", "ret_12_1"] == pytest.approx(1.0006 ** 231 - 1, rel=1e-9)
    assert tab.at["S3", "ret_6m"] == pytest.approx(1.0006 ** 126 - 1, rel=1e-9)
    assert tab.at["S3", "ret_3m"] == pytest.approx(1.0006 ** 63 - 1, rel=1e-9)
    assert g > 0


def test_ranking_order_and_top_n():
    px = make_prices()
    cfg = E.Config(top_n=3, buffer=0, above_200dma=False)
    sc = E.score_table(E.momentum_table(px, px.index[-1]), cfg)
    assert E.pick(sc, cfg) == ["S10", "S9", "S8"]


def test_exclude_list():
    px = make_prices()
    cfg = E.Config(top_n=3, buffer=0, above_200dma=False, exclude=frozenset({"S10"}))
    sc = E.score_table(E.momentum_table(px, px.index[-1]), cfg)
    assert E.pick(sc, cfg) == ["S9", "S8", "S7"]


def test_max_price_filter():
    px = make_prices()
    px["S10"] *= 1000            # S10 becomes very expensive
    cfg = E.Config(top_n=3, buffer=0, above_200dma=False, max_price=10_000)
    sc = E.score_table(E.momentum_table(px, px.index[-1]), cfg)
    assert E.pick(sc, cfg) == ["S9", "S8", "S7"]


def test_buffer_keeps_holding():
    px = make_prices()
    cfg = E.Config(top_n=3, buffer=6, above_200dma=False)
    sc = E.score_table(E.momentum_table(px, px.index[-1]), cfg)
    # S6 is rank 5: inside the buffer, so it stays; S2 (rank 9) is dropped
    got = E.pick(sc, cfg, held=["S6", "S2"])
    assert got == ["S6", "S10", "S9"]


def test_not_enough_history_is_skipped():
    px = make_prices()
    px.loc[px.index[:300], "S10"] = np.nan   # only 100 days of S10
    sc = E.score_table(E.momentum_table(px, px.index[-1]), E.Config(above_200dma=False))
    assert "S10" not in sc.index


def test_no_look_ahead():
    """Changing prices AFTER the signal date must not change the signal."""
    px = make_prices()
    t = px.index[300]
    a = E.momentum_table(px, t)
    px2 = px.copy()
    px2.loc[px.index[301]:] *= np.random.default_rng(0).uniform(0.2, 5, px2.loc[px.index[301]:].shape)
    b = E.momentum_table(px2, t)
    pd.testing.assert_frame_equal(a, b)


# ---------------------------------------------------------------- backtest
def test_backtest_growth_no_costs():
    """Every stock grows 0.1% a day: portfolio must grow exactly 0.1% a day."""
    n = 400
    idx = bdays(n)
    px = pd.DataFrame({f"S{i}": growth(n, 0.001, idx=idx) for i in range(5)})
    bench = growth(n, 0.001, idx=idx)
    cfg = E.Config(top_n=3, cost_per_side=0.0, buffer=0, above_200dma=False)
    res = E.backtest(px, bench, cfg, capital=100.0)
    days = len(res.equity) - 1
    assert res.equity.iloc[-1] == pytest.approx(100 * 1.001 ** days, rel=1e-9)


def test_backtest_entry_cost():
    n = 300
    idx = bdays(n)
    px = pd.DataFrame({f"S{i}": pd.Series(100.0, idx) * (1 + 0.0001 * i) for i in range(5)})
    cfg = E.Config(top_n=2, cost_per_side=0.01, cash_rate=0.0, buffer=0, above_200dma=False)
    res = E.backtest(px, pd.Series(100.0, idx), cfg, capital=1000.0)
    # flat prices: only cost is the first buy (1% of 1000 = 10); later rebalances trade nothing
    assert res.costs_paid == pytest.approx(10.0, rel=1e-9)
    assert res.equity.iloc[-1] == pytest.approx(990.0, rel=1e-9)


def test_trend_filter_full_cash_earns_cash_rate():
    """Market in a downtrend the whole time: full-cash rule must earn exactly the cash rate."""
    n = 400
    idx = bdays(n)
    px = pd.DataFrame({f"S{i}": growth(n, 0.002, idx=idx) for i in range(5)})
    bench = growth(n, -0.001, idx=idx)
    cfg = E.Config(top_n=3, trend_rule="full", cost_per_side=0.0, cash_rate=0.10,
                   buffer=0, above_200dma=False)
    res = E.backtest(px, bench, cfg, capital=100.0)
    rf_d = 1.10 ** (1 / 252) - 1
    assert res.exposure.max() == 0
    assert res.equity.iloc[-1] == pytest.approx(100 * (1 + rf_d) ** (len(res.equity) - 1), rel=1e-9)


def test_trend_filter_half():
    n = 400
    idx = bdays(n)
    px = pd.DataFrame({f"S{i}": pd.Series(100.0, idx) for i in range(5)})
    cfg = E.Config(top_n=3, trend_rule="half", cost_per_side=0.0, buffer=0, above_200dma=False)
    res = E.backtest(px, growth(n, -0.001, idx=idx), cfg)
    assert res.holdings["exposure"].eq(0.5).all()


def test_trades_happen_day_after_signal():
    px = make_prices()
    res = E.backtest(px, px.mean(axis=1), E.Config(top_n=3, above_200dma=False))
    h = res.holdings
    nxt = [px.index[px.index.get_loc(s) + 1] for s in h["signal_date"]]
    assert list(h["trade_date"]) == nxt


# ---------------------------------------------------------------- orders
def test_orders_fit_capital():
    prices = pd.Series({"A": 1234.5, "B": 87.2, "C": 4999.0, "D": 15.1})
    df = E.build_orders(list(prices.index), prices, capital=200000)
    spent = (df["Target qty"] * df["Price"]).sum()
    assert spent <= 200000
    assert spent > 200000 - prices.max()          # leftover is less than one costly share
    assert (df["Target qty"] >= 0).all()


def test_orders_diff_with_current():
    prices = pd.Series({"A": 100.0, "B": 100.0})
    df = E.build_orders(["A"], prices, capital=1000, current={"B": 5}).set_index("Ticker")
    assert df.at["A", "Action"] == "BUY" and df.at["A", "Trade qty"] == 10
    assert df.at["B", "Action"] == "SELL" and df.at["B", "Trade qty"] == -5


# ---------------------------------------------------------------- data repair
def test_split_repair_keeps_latest_price_and_true_returns():
    from mlab.data import repair_splits
    idx = bdays(6)
    # true (split-adjusted) prices 10.0 ... 10.5. A 1:10 split before day 3 was missed, so
    # days 0 and 2 show the old 10x price; day 1 is a glitch already showing the new scale.
    raw = pd.DataFrame({"X": [100, 10.1, 102, 10.3, 10.4, 10.5]}, idx)
    fixed, fixes = repair_splits(raw)
    assert fixed["X"].iloc[-1] == 10.5                       # today's price untouched
    assert list(fixed["X"].round(4)) == [10.0, 10.1, 10.2, 10.3, 10.4, 10.5]
    assert fixes["X"] == 3


def test_split_repair_leaves_normal_moves_alone():
    from mlab.data import repair_splits
    raw = pd.DataFrame({"X": [100, 70, 95, 60, 100.0]}, bdays(5))  # big but real moves
    fixed, fixes = repair_splits(raw)
    assert list(fixed["X"]) == [100, 70, 95, 60, 100] and not fixes


# ---------------------------------------------------------------- weighting
def test_weight_schemes_add_up_and_match_description():
    for name, w in E.WEIGHT_SCHEMES.items():
        if w:
            assert len(w) == 12 and sum(w) == pytest.approx(1.0)
    w = E.WEIGHT_SCHEMES["Top 5 get 50%, next 7 get 50%"]
    assert sum(w[:5]) == pytest.approx(0.5) and sum(w[5:]) == pytest.approx(0.5)
    w = E.WEIGHT_SCHEMES["Top 3 get 40%, next 9 get 60%"]
    assert sum(w[:3]) == pytest.approx(0.4)
    w = E.WEIGHT_SCHEMES["Contrarian: last 5 get 50%, first 7 get 50%"]
    assert sum(w[-5:]) == pytest.approx(0.5) and w[-1] > w[0]


def test_slot_weights_rescale_when_fewer_picks():
    w = E.slot_weights(3, (0.5, 0.3, 0.1, 0.1))
    assert w == pytest.approx([0.5 / 0.9, 0.3 / 0.9, 0.1 / 0.9])
    assert E.slot_weights(4) == pytest.approx([0.25] * 4)


def test_backtest_uses_rank_weights():
    """Two stocks: rank 1 grows 1%/day, rank 2 is flat. With 75/25 weights and no costs,
    day-one growth after the trade must be 0.75%."""
    n = 300
    idx = bdays(n)
    px = pd.DataFrame({"A": growth(n, 0.01, idx=idx), "B": pd.Series(100.0, idx) * np.linspace(1, 1.0001, n)})
    cfg = E.Config(top_n=2, buffer=0, above_200dma=False, cost_per_side=0.0, rank_weights=(0.75, 0.25))
    res = E.backtest(px, px["A"], cfg, capital=100.0)
    assert res.equity.iloc[1] / res.equity.iloc[0] - 1 == pytest.approx(0.75 * 0.01 + 0.25 * (px["B"].pct_change().iloc[-1]), rel=1e-3)


def test_orders_follow_rank_weights():
    prices = pd.Series({"A": 10.0, "B": 10.0})
    df = E.build_orders(["A", "B"], prices, capital=1000, rank_weights=(0.7, 0.3)).set_index("Ticker")
    assert df.at["A", "Target qty"] == 70 and df.at["B", "Target qty"] == 30
