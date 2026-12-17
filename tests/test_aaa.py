"""Adaptive Asset Allocation tests with answers worked out by hand. Run with:  pytest -q"""
import numpy as np
import pandas as pd
import pytest

from mlab import aaa
from mlab.dual_momentum import SAFE


def prices(n=300, **daily):
    idx = pd.bdate_range("2020-01-01", periods=n)
    out = {}
    for name, r in daily.items():
        rr = np.array([r(i) if callable(r) else r for i in range(n)], dtype=float)
        rr[0] = 0.0
        out[name] = 100 * np.cumprod(1 + rr)
    return pd.DataFrame(out, idx)


def wiggle(mean, amp):
    """Daily return that alternates +amp/-amp around `mean`: volatility ~ amp*sqrt(252)."""
    return lambda i: mean + (amp if i % 2 else -amp)


def test_picks_top_k_and_weights_by_inverse_vol():
    p = prices(A=wiggle(0.002, 0.01), B=wiggle(0.0015, 0.02), C=wiggle(-0.001, 0.01), **{SAFE: 0.0001})
    cfg = aaa.AAAConfig(risky=["A", "B", "C"], top_k=2, step=0.0001)
    w, sc = aaa.choose(p, p.index[-1], cfg)
    assert set(w) == {"A", "B"}
    # B is twice as volatile as A, so A gets about twice B's weight; together 100%
    assert w["A"] / w["B"] == pytest.approx(2.0, rel=0.05)
    assert sum(w.values()) == pytest.approx(1.0)


def test_failed_absolute_filter_slot_goes_to_cash():
    p = prices(A=wiggle(0.002, 0.01), B=wiggle(-0.001, 0.01), **{SAFE: 0.0002})
    cfg = aaa.AAAConfig(risky=["A", "B"], top_k=2, step=0.0001)
    w, _ = aaa.choose(p, p.index[-1], cfg)
    assert w["A"] == pytest.approx(0.5)          # half the slots pass
    assert w[SAFE] == pytest.approx(0.5)


def test_all_cash_when_nothing_beats_cash():
    p = prices(A=-0.001, B=-0.0005, **{SAFE: 0.0002})
    w, _ = aaa.choose(p, p.index[-1], aaa.AAAConfig(risky=["A", "B"], top_k=2))
    assert w == {SAFE: 1.0}


def test_vol_target_scales_down():
    p = prices(A=wiggle(0.003, 0.03), **{SAFE: 0.0001})          # ~48% vol
    cfg = aaa.AAAConfig(risky=["A"], top_k=1, vol_target=0.12, step=0.0001)
    w, _ = aaa.choose(p, p.index[-1], cfg)
    assert w["A"] == pytest.approx(0.12 / (0.03 * np.sqrt(252)), rel=0.05)
    assert w["A"] + w[SAFE] == pytest.approx(1.0)


def test_rounding_to_steps():
    # two of three slots pass: one third stays in cash on purpose
    w = aaa._round_weights({"A": 0.333, "B": 0.333}, 0.05)
    assert w[SAFE] == pytest.approx(0.35)
    assert sum(w.values()) == pytest.approx(1.0)
    # all slots pass: rounding alone must not create a cash position
    w = aaa._round_weights({"A": 0.41, "B": 0.33, "C": 0.26}, 0.05)
    assert SAFE not in w and sum(w.values()) == pytest.approx(1.0)
    assert w["B"] == pytest.approx(0.35) and w["C"] == pytest.approx(0.25)


def test_backtest_uses_only_past_data_and_runs():
    p = prices(n=400, A=wiggle(0.001, 0.01), B=wiggle(0.0005, 0.005), **{SAFE: 0.0001})
    cfg = aaa.AAAConfig(risky=["A", "B"], top_k=1, cost_per_side=0.0)
    r = aaa.backtest(p, cfg)
    assert r.equity.iloc[0] == pytest.approx(200000.0, rel=1e-6)
    # changing a future price must not change any earlier decision
    p2 = p.copy(); p2.iloc[-1] *= 3
    r2 = aaa.backtest(p2, cfg)
    pd.testing.assert_frame_equal(r.log.iloc[:-1], r2.log.iloc[:-1])
