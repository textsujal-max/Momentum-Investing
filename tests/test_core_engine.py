"""Engine rules that must always hold (spec 14.2), regime labels and drawdown controls (14.1)."""
import numpy as np
import pandas as pd
import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from conftest import make_md
from core import engine, regime as R, strategies as S
from core.config import default_config
from core.data import LookAheadError


def cfg_small(sid="A", **kw):
    base = dict(start="2015-02-01", top_n=5, buffer=2.0, min_price=0.0)
    base.update(kw)
    return default_config(sid, **base)


# ------------------------------------------------------------------ invariants
def test_cash_never_negative_whole_shares_value_identity(md_small):
    r = engine.run(cfg_small(), md_small)
    assert r.cash.min() > -1.0
    buys = r.trades[r.trades.action.isin(["BUY", "TOPUP", "RESTORE"])]
    assert (buys.shares == np.floor(buys.shares)).all() and (buys.shares > 0).all()
    assert len(r.trades) > 20


def test_value_equals_cash_plus_holdings_every_day(md_small):
    cfg = cfg_small()
    ctx = engine.Context(cfg, md_small)
    panel = engine.make_panel(md_small, cfg, [])
    from core import tax as T
    b = engine.Book("A", cfg, md_small, panel, 2e5, T.TaxBook(), ctx, "stock",
                    engine.S.signal_days(md_small.dates, "monthly") and
                    {md_small.dates.get_loc(t) for t in S.signal_days(md_small.dates, "monthly")})
    strat = engine.StockStrategy(cfg, md_small, ctx, panel)
    for i in range(300, 500):
        b.execute(i)
        hv = sum(u * panel.adj_ff[i, c] for c, u in b.units.items())
        assert b.value(i) == pytest.approx(b.cash + hv, abs=0.01)
        if i in b.schedule:
            b.signal(i, strat)


def test_buy_and_hold_one_stock_matches_its_return():
    md = make_md(n_stocks=1, n_days=600)
    cfg = default_config("A", start="2015-02-01", top_n=1, buffer=3.0, min_price=0.0, costs=False, tax=False,
                         cash_fixed_rate=0.0)
    r = engine.run(cfg, md)
    buy = r.trades.iloc[0]
    assert (r.trades.action == "BUY").sum() == 1                 # bought once, never sold
    p = md.adj["S00"]
    t0 = pd.Timestamp(buy.date)
    held = float(buy.shares) * p
    expected = r.nav.loc[t0] + held.iloc[-1] - held.loc[t0]
    assert r.nav.iloc[-1] == pytest.approx(expected, rel=1e-9)


def test_costs_never_help(md_small):
    a = engine.run(cfg_small(costs=False, tax=False), md_small).nav.iloc[-1]
    b = engine.run(cfg_small(costs=True, tax=False), md_small).nav.iloc[-1]
    assert b < a


def test_determinism(md_small):
    r1 = engine.run(cfg_small(), md_small); r2 = engine.run(cfg_small(), md_small)
    pd.testing.assert_series_equal(r1.nav, r2.nav)
    pd.testing.assert_frame_equal(r1.trades, r2.trades)


def test_invested_share_respects_regime_action():
    # an index that falls steadily -> downtrend; action 0% -> nothing held after the first signal
    md = make_md(n_days=700)
    md.index[:] = np.linspace(200, 100, len(md.index))[:, None]
    r = engine.run(cfg_small(action_down="0", regime_def="price_dma"), md)
    late = r.invested.loc["2015-03-15":]
    assert late.max() < 1e-9


@settings(max_examples=6, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10_000), k=st.integers(270, 650))
def test_no_look_ahead(seed, k):
    """Changing any price after the signal day never changes that day's target."""
    md1 = make_md(seed=seed)
    p = md1.adj.to_numpy().copy()
    rng = np.random.default_rng(seed + 1)
    p[k + 1:] = rng.uniform(1, 500, p[k + 1:].shape)
    md2 = make_md(seed=seed, prices=p, index=md1.index["NIFTY500"])
    cfg = cfg_small()
    a = S.stock_scores(md1, k, cfg)
    b = S.stock_scores(md2, k, cfg)
    pd.testing.assert_series_equal(a, b)


def test_data_view_refuses_future_rows(md_small):
    v = md_small.view(100)
    with pytest.raises(LookAheadError):
        v.row(md_small.adj_np, 101)


# ------------------------------------------------------------------ settings change results
@pytest.mark.parametrize("change", [dict(top_n=8), dict(buffer=1.0), dict(freq="quarterly"), dict(momentum="12-1"),
                                    dict(weighting="inverse_vol"), dict(reweight="full"), dict(slippage_stock=0.005),
                                    dict(capital=1e6), dict(execution="next_open"), dict(min_price=110.0)])
def test_each_setting_changes_the_result(md_small, change):
    a = engine.run(cfg_small(tax=False), md_small).nav
    b = engine.run(cfg_small(tax=False, **change), md_small).nav
    assert not np.allclose(a.values / a.iloc[0], b.values / b.iloc[0])


def test_unrelated_setting_does_not_change_stock_result(md_small):
    a = engine.run(cfg_small(tax=False), md_small).nav
    b = engine.run(cfg_small(tax=False, etf_lookback=3, top_k=1, slippage_etf=0.01), md_small).nav
    pd.testing.assert_series_equal(a, b)


# ------------------------------------------------------------------ signal days and target list
def test_signal_days_quarterly_anchors():
    d = pd.bdate_range("2024-01-01", "2024-12-31")
    feb = sorted(t.month for t in S.signal_days(d, "quarterly", "feb"))
    mar = sorted(t.month for t in S.signal_days(d, "quarterly", "mar"))
    assert feb == [2, 5, 8, 11] and mar == [3, 6, 9, 12]
    assert sorted(t.month for t in S.signal_days(d, "half-yearly")) == [5, 11]


def test_buffer_keeps_holdings_within_n_times_buffer():
    ranked = pd.Series(np.linspace(1, 0, 10), index=list("ABCDEFGHIJ"))
    # hold H (rank 8) and J (rank 10); N = 4, buffer 2 -> keep H (8 <= 8), drop J
    assert S.build_target_list(ranked, ["H", "J"], 4, 2.0) == ["H", "A", "B", "C"]


def test_sector_cap():
    ranked = pd.Series(np.linspace(1, 0, 6), index=list("ABCDEF"))
    ind = dict(A="Banks", B="Banks", C="Banks", D="IT", E="IT", F="Auto")
    assert S.build_target_list(ranked, [], 4, 2.0, industry=ind, max_per_industry=2) == ["A", "B", "D", "E"]


# ------------------------------------------------------------------ regimes (8.1-8.3)
def _index(vals):
    return pd.Series(vals, pd.bdate_range("2015-01-01", periods=len(vals)))


def test_regime_labels_up_down_sideways():
    up = _index(np.linspace(100, 200, 400))
    assert R.labels(up).iloc[-1] == R.UP
    down = _index(np.linspace(200, 100, 400))
    assert R.labels(down).iloc[-1] == R.DOWN
    # rose for a long time, then a sharp drop below the (still rising) average -> sideways
    side = _index(np.r_[np.linspace(100, 200, 380), np.full(3, 150.0)])
    assert R.labels(side).iloc[-1] == R.SIDE
    assert R.labels(side, "price_dma").iloc[-1] == R.DOWN


def test_regime_band_and_confirmation():
    base = np.linspace(100, 101, 300)
    s = _index(np.r_[base, [100.0, 100.0]])               # a dip just below the 200-DMA
    assert R.labels(s, "price_dma").iloc[-1] == R.DOWN
    assert R.labels(s, "price_dma", band=0.02).iloc[-1] == R.UP          # inside the 2% band
    s2 = _index(np.r_[base, [95.0, 95.0, 102.0]])
    assert R.labels(s2, "price_dma", confirm=3).iloc[-2] == R.UP          # only 2 closes below: not confirmed


# ------------------------------------------------------------------ drawdown controls fire / stay silent
def test_trailing_stop_fires_on_a_crash_and_not_on_a_steady_rise():
    n = 600
    rise = 100 * np.exp(np.linspace(0, 1, n))[:, None] * np.ones((1, 6)) * np.linspace(1, 1.5, 6)
    rise = rise * np.exp(np.linspace(0, 0.3, 6))[None, :] ** np.linspace(0, 1, n)[:, None]
    md = make_md(n_days=n, n_stocks=6, prices=rise)
    cfg = default_config("A", start="2015-02-01", top_n=3, min_price=0.0,
                         controls=dict(trailing_stop=True, trailing_stop_pct=0.25))
    assert engine.run(cfg, md).control_fires["trailing_stop"] == 0
    crash = rise.copy(); crash[450:] *= 0.5
    assert engine.run(cfg, make_md(n_days=n, n_stocks=6, prices=crash)).control_fires["trailing_stop"] > 0


def test_drawdown_brake_and_vol_target_fire_only_in_a_fall():
    n = 700
    calm = 100 * np.exp(np.linspace(0, 0.8, n))[:, None] * np.linspace(1, 1.2, 8)
    md = make_md(n_days=n, n_stocks=8, prices=calm)
    cfg = default_config("A", start="2015-02-01", top_n=4, min_price=0.0,
                         controls=dict(dd_brake=True, vol_target=True))
    assert engine.run(cfg, md).control_fires["dd_brake"] == 0
    wild = calm.copy(); wild[500:] *= 0.6                 # a 40% one-day crash
    wild = wild * (1 + 0.04 * np.sin(np.arange(n) * 1.7))[:, None]
    f = engine.run(cfg, make_md(n_days=n, n_stocks=8, prices=wild)).control_fires
    assert f["dd_brake"] > 0 and f["vol_target"] > 0


# ------------------------------------------------------------------ live signal uses the same code
def test_live_signal_equals_backtest_target_on_a_past_date(md_small):
    from core import api
    d = md_small.dates
    ends = pd.Series(d, index=d).groupby(d.to_period("M")).last()
    past = ends[ends >= d[450]].iloc[0]                  # a month-end signal day
    cfg = cfg_small(end=str(past.date()))
    md_cut = make_md()
    for k in ("adj", "close", "open", "value", "series"):
        setattr(md_cut, k, getattr(md_small, k).loc[:past])
    md_cut.index = md_small.index.loc[:past]
    md_cut.etf = md_small.etf.loc[:past]
    sig = api.live_signal(cfg.with_(end=None), md_cut, 2e5)
    full = engine.run(cfg_small(end=str(md_small.dates[490].date())), md_small)
    same_day = [s for s in full.signals if s["date"] == past]
    assert same_day and list(sig["target"].symbol) == same_day[0]["target"]


# ------------------------------------------------------------------ expensive-share rule
def _expensive_market():
    """S00 is the strongest stock but one share costs about Rs 1 lakh, more than a 5-stock slot of Rs 40,000."""
    rng = np.random.default_rng(3)
    n, k = 700, 12
    drift = np.linspace(0.0002, 0.0012, k)[::-1]           # S00 strongest, S11 weakest
    r = rng.normal(drift, 0.01, (n, k))
    px = 100 * np.exp(np.cumsum(r, axis=0))
    px[:, 0] *= 1000
    return make_md(n_days=n, n_stocks=k, prices=px)


def test_expensive_share_rules():
    md = _expensive_market()
    out = {}
    for rule in ("leave_cash", "spread", "next_stock"):
        r = engine.run(cfg_small(tax=False, costs=False, expensive_rule=rule), md)
        assert "S00" not in set(r.trades.symbol)                    # never affordable
        out[rule] = r.invested.iloc[300:].mean()          # share of money in stocks
    assert out["leave_cash"] < 0.93                                 # part of the time one slot sits in cash
    assert out["spread"] > 0.98                                     # that money went to the other stocks
    assert out["next_stock"] > 0.98
    r = engine.run(cfg_small(tax=False, costs=False, expensive_rule="spread"), md)
    held = r.final_holdings
    assert len(held) == 4                                           # spread does not add a sixth name


def test_default_rule_is_spread_and_slab_is_15():
    from core.config import RunConfig
    assert RunConfig().expensive_rule == "spread"
    assert RunConfig().slab == 0.15


# ------------------------------------------------------------------ stock universe choice
def test_universe_choice_limits_the_stocks_bought():
    md = make_md(n_stocks=30)
    d = md.dates
    me = pd.Series(d, index=d).groupby(d.to_period("M")).last()
    small = [f"S{j:02d}" for j in range(10)]                       # a made-up 10-stock "index"
    md.universes = pd.DataFrame([(t, s, "NIFTY50") for t in [d[0]] + list(me.values) for s in small],
                                columns=["date", "symbol", "index_name"])
    md.universe_from = {"NIFTY50": str(d[0].date())}
    r = engine.run(cfg_small(tax=False, universe="NIFTY50"), md)
    assert set(r.trades.symbol) <= set(small)
    r_all = engine.run(cfg_small(tax=False), md)
    assert not set(r_all.trades.symbol) <= set(small)


def test_universe_start_date_is_checked():
    c = cfg_small(universe="MIDCAP150", start="2015-01-01")
    errs = c.validate(universe_from={"MIDCAP150": "2016-10-31"})
    assert any("Midcap 150" in e for e in errs)
    assert not cfg_small(universe="MIDCAP150", start="2017-01-01", end="2021-01-01").validate(
        universe_from={"MIDCAP150": "2016-10-31"})
