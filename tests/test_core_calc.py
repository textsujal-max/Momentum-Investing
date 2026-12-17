"""Hand-checked formula tests (spec 14.1). Expected answers are worked out in the comments."""
import numpy as np
import pandas as pd
import pytest

from core import calc, costs


def test_lookback_with_and_without_skip():
    p = np.arange(1, 301, dtype=float)[:, None]          # price on row k = k + 1
    # 12-1 on row 299: P[278] / P[47] - 1 = 279 / 48 - 1
    assert calc.lookback_return(p, 299, 252, 21)[0] == pytest.approx(279 / 48 - 1)
    # no skip: P[299] / P[47] - 1 = 300 / 48 - 1
    assert calc.lookback_return(p, 299, 252, 0)[0] == pytest.approx(300 / 48 - 1)
    assert np.isnan(calc.lookback_return(p, 100, 252, 0)[0])        # not enough history


def test_calendar_month_lookback_across_holiday():
    # 31 Mar 2024 is a Sunday; 6 months before 30 Sep 2024 -> the last price on/before 31 Mar = 28 Mar
    d = pd.to_datetime(["2024-03-27", "2024-03-28", "2024-04-01", "2024-09-30"])
    s = pd.Series([90.0, 100.0, 105.0, 120.0], d)
    assert calc.lookback_return_months(s, pd.Timestamp("2024-09-30"), 6) == pytest.approx(0.20)


def test_volatility_known_series_and_min_history():
    # alternating +1% / -1% daily returns: stdev ~ 1.0% -> x sqrt(252)
    r = np.tile([0.01, -0.01], 150)
    p = 100 * np.cumprod(1 + r)[:, None]
    v = calc.rolling_vol(p, 252, 200)
    assert v[-1, 0] == pytest.approx(np.std(r[-252:], ddof=1) * np.sqrt(252), rel=1e-9)
    assert np.isnan(v[150, 0])                          # fewer than 200 valid days


def test_percentile_ranks_ties_and_alphabetical_tiebreak():
    x = pd.Series({"B": 1.0, "A": 1.0, "C": 3.0, "D": 0.5})
    r = calc.pct_rank(x)
    assert r["A"] == r["B"] == pytest.approx(2.5 / 4)   # ties share the average of ranks 2 and 3
    assert list(calc.order_by_score(x).index) == ["C", "A", "B", "D"]


def test_blend_score_drops_negative_12_1():
    r12 = pd.Series({"X": 0.5, "Y": -0.1, "Z": 0.2}); r6 = pd.Series({"X": 0.1, "Y": 0.3, "Z": 0.2})
    vol = pd.Series({"X": 0.25, "Y": 0.2, "Z": 0.2})
    s = calc.score_risk_adjusted_blend(r12, r6, vol)
    assert "Y" not in s.index
    # X: r12/vol 2.0 (rank 1.0), r6/vol 0.4 (rank 1/3 among X,Y,Z: 0.4 < 1.0 < 1.5) -> (1 + 1/3) / 2
    assert s["X"] == pytest.approx((1 + 1 / 3) / 2)


def test_nse_normalisation_above_and_below_zero():
    assert calc.nse_normalise(0.5) == pytest.approx(1.5)
    assert calc.nse_normalise(-1.0) == pytest.approx(0.5)
    assert calc.nse_normalise(0.0) == pytest.approx(1.0)


def test_inverse_vol_weights_failed_slots_go_to_cash():
    w = calc.inverse_vol_weights(pd.Series({"A": 0.1, "B": 0.2}), k=3)     # 2 of 3 passed
    # 1/0.1 : 1/0.2 = 2 : 1, scaled to 2/3 -> 4/9 and 2/9
    assert w["A"] == pytest.approx(4 / 9) and w["B"] == pytest.approx(2 / 9)


def test_round_weights_crumbs_to_largest_not_cash():
    out = calc.round_weights({"A": 0.4444, "B": 0.2222}, 0.05)
    # cash intended 1/3 -> 0.35; A 0.45, B 0.20; sum 1.0 already
    assert out == {"A": 0.45, "B": 0.2, "CASH": 0.35}
    out = calc.round_weights({"A": 0.34, "B": 0.33, "C": 0.33}, 0.05)
    # 0.35 + 0.35 + 0.35 = 1.05 -> crumb -0.05 to the largest (A, alphabetically first of equals)
    assert sum(out.values()) == pytest.approx(1.0) and "CASH" not in out


def test_cash_index_grows_by_calendar_days():
    d = pd.to_datetime(["2024-01-05", "2024-01-08"])          # Friday -> Monday = 3 days
    c = calc.cash_index(d, {2024: 6.2}, fee=0.002)
    assert c.iloc[1] == pytest.approx((1.06) ** (3 / 365))


def test_zerodha_charges_on_10000_buy_and_sell():
    row = costs.row_on("2026-12-01")
    b = costs.charges(10_000, "buy", row)
    # STT 10.00, NSE 0.307, SEBI 0.01, GST 18% of 0.317 = 0.05706, stamp 1.50
    assert b["stt"] == pytest.approx(10.0) and b["txn"] == pytest.approx(0.307) and b["stamp"] == pytest.approx(1.5)
    assert b["total"] == pytest.approx(11.87406)
    s = costs.charges(10_000, "sell", row)
    # STT 10.00, NSE 0.307, SEBI 0.01, GST 0.05706, DP 15.34 (no stamp)
    assert s["total"] == pytest.approx(25.71406)
    # equity ETF: STT 0.001% on sell only
    e = costs.charges(10_000, "sell", row, stt_sell_override=0.00001)
    assert e["stt"] == pytest.approx(0.1)


def test_charges_table_is_dated():
    assert costs.row_on("2024-09-30").txn == pytest.approx(0.0000325)
    assert costs.row_on("2024-10-01").txn == pytest.approx(0.0000297)
    assert costs.row_on("2016-01-01").gst == pytest.approx(0.15)
