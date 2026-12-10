"""Tests for the survivorship-bias fixes (pitbt). Run with:  pytest -q

Each test builds a tiny made-up market where the right answer is known by hand."""
import numpy as np
import pandas as pd
import pytest

from pitbt import bhavcopy, delisting, engine as E, symbols, universe

DAYS = pd.bdate_range("2020-01-01", periods=400)


# ------------------------------------------------------------ 1. universe lookup on a date
def toy_changes():
    # Today's list is {A, B, D}. On 2020-06-01 D replaced C. On 2020-03-02 B replaced X.
    return pd.DataFrame({"eff": pd.to_datetime(["2020-06-01", "2020-06-01", "2020-03-02", "2020-03-02"]),
                         "side": ["IN", "OUT", "IN", "OUT"], "csym": ["D", "C", "B", "X"]})


def test_universe_rebuilt_backwards_from_todays_list():
    snaps, issues = universe.rebuild({"A", "B", "D"}, toy_changes())
    U = universe.PITUniverse(snaps)
    assert U.members("2020-01-15") == {"A", "X", "C"}      # before both changes
    assert U.members("2020-03-01") == {"A", "X", "C"}      # day before the change
    assert U.members("2020-03-02") == {"A", "B", "C"}      # change applies ON its effective date
    assert U.members("2020-05-29") == {"A", "B", "C"}
    assert U.members("2020-06-01") == {"A", "B", "D"}
    assert U.members("2026-12-01") == {"A", "B", "D"}
    assert len(issues) == 0


def test_universe_flags_changes_that_do_not_fit():
    ch = toy_changes()
    ch.loc[0, "csym"] = "Z"            # says Z joined, but Z is not in today's list
    _, issues = universe.rebuild({"A", "B", "D"}, ch)
    assert ("Z" in set(issues.csym))


def test_saved_point_in_time_table_has_about_500_stocks_every_month():
    t = pd.read_csv("data/universe/nifty500_point_in_time.csv")
    n = t.groupby("date").size()
    assert n.between(495, 505).all()
    assert pd.to_datetime(n.index).min() <= pd.Timestamp("2014-01-01")


def test_yes_bank_left_nifty500_in_march_2020():
    t = pd.read_csv("data/universe/nifty500_point_in_time.csv")
    s = lambda d: set(t.loc[t.date == d, "symbol"])
    assert "YESBANK" in s("2020-02-28") and "YESBANK" not in s("2020-03-31")


# ------------------------------------------------------------ ticker renames
def test_rename_followed_to_latest_symbol_only_for_dates_before_the_change():
    ch = pd.DataFrame({"old": ["OLDCO", "MIDCO"], "new": ["MIDCO", "NEWCO"],
                       "date": pd.to_datetime(["2015-01-01", "2020-01-01"])})
    m = symbols.SymbolMap(ch)
    assert m.canonical("OLDCO", "2014-06-01") == "NEWCO"   # chain OLDCO -> MIDCO -> NEWCO
    assert m.canonical("MIDCO", "2016-06-01") == "NEWCO"
    assert m.canonical("NEWCO", "2021-01-01") == "NEWCO"
    assert m.canonical("OLDCO", "2016-06-01") == "OLDCO"   # symbol re-used later by someone else


def test_rename_found_from_isin_when_nse_list_misses_it():
    d = pd.DataFrame({"date": pd.to_datetime(["2022-01-11", "2022-01-12", "2022-01-13", "2022-01-14"]),
                      "symbol": ["PHILIPCARB", "PHILIPCARB", "PCBL", "PCBL"],
                      "isin": ["INE602A01023"] * 4, "close": [100, 101, 102, 103.0], "prevclose": [99, 100, 101, 102.0]})
    r = symbols.renames_from_isin(d)
    assert list(zip(r.old, r.new)) == [("PHILIPCARB", "PCBL")]


# ------------------------------------------------------------ 2. corporate-action adjustment
def panel(vals, col="S"):
    return pd.DataFrame({col: vals}, index=DAYS[: len(vals)])


def test_bonus_detected_from_price_gap_and_adjusted_series_has_no_jump():
    # 1:1 bonus on day 3: price halves at the open, NSE did NOT adjust prevclose
    close = panel([100.0, 102, 104, 53, 54]); open_ = panel([100.0, 101, 103, 52.5, 53])
    prev = close.shift(1).fillna(100.0)
    f, log = bhavcopy.corporate_action_factors(open_, close, prev)
    assert f["S"].iloc[3] == pytest.approx(0.5)
    assert log.how.iloc[0] == "inferred from price gap"
    adj = bhavcopy.adjusted_close(close, f)
    r = adj["S"].pct_change().iloc[3]
    assert r == pytest.approx(53 / 52 - 1)              # true return: 104 -> 52 after bonus -> 53


def test_split_when_nse_adjusted_prevclose():
    # 1:10 split: NSE shows prevclose 50 instead of 500
    close = panel([500.0, 500, 51]); open_ = panel([500.0, 500, 50]); prev = panel([500.0, 500, 50])
    f, log = bhavcopy.corporate_action_factors(open_, close, prev)
    assert f["S"].iloc[2] == pytest.approx(0.1)
    assert log.how.iloc[0] == "NSE prevclose"
    assert bhavcopy.adjusted_close(close, f)["S"].pct_change().iloc[2] == pytest.approx(0.02)


def test_real_crash_is_not_mistaken_for_a_split():
    # opens near yesterday's close, then falls 45% during the day (like Yes Bank, Mar 2020)
    close = panel([100.0, 100, 55]); open_ = panel([100.0, 100, 95]); prev = panel([100.0, 100, 100])
    f, log = bhavcopy.corporate_action_factors(open_, close, prev)
    assert f["S"].isna().all()
    assert bhavcopy.adjusted_close(close, f)["S"].pct_change().iloc[2] == pytest.approx(-0.45)


# ------------------------------------------------------------ 3. delisting exit
def make_world(stop_treatment):
    """Two stocks rising steadily. 'GONE' rises faster (so the strategy buys it) and then
    stops trading for good on day 300."""
    n = len(DAYS)
    up = 100 * 1.001 ** np.arange(n); fast = 100 * 1.003 ** np.arange(n)
    raw = pd.DataFrame({"STAY": up, "GONE": fast}, index=DAYS)
    raw.loc[DAYS[300]:, "GONE"] = np.nan
    adj = raw.copy()
    series = pd.DataFrame("EQ", index=DAYS, columns=raw.columns)
    value = raw * 1e6
    stops = delisting.detect_stops(raw, series, end_buffer=5)
    stops["treatment"] = stop_treatment; stops["reason"] = "test"
    D = E.PITData(adj, raw, series, value, members=lambda t: {"STAY", "GONE"}, stops=stops)
    return D, raw


@pytest.mark.parametrize("treatment", [delisting.LAST, delisting.ZERO])
def test_delisting_exit(treatment):
    D, raw = make_world(treatment)
    r = E.run(D, start=str(DAYS[0].date()), topn=2, tax=False)
    ev = r["events"]
    assert len(ev) == 1 and ev.symbol.iloc[0] == "GONE"
    assert pd.Timestamp(ev.date.iloc[0]) == DAYS[300]          # first session with no trade
    sh = ev.shares.iloc[0]; last = raw["GONE"].iloc[299]
    if treatment == delisting.LAST:
        expect = sh * last - E.trade_cost(sh * last, "sell")
        assert ev.proceeds.iloc[0] == pytest.approx(expect, abs=1)
    else:
        assert ev.proceeds.iloc[0] == 0 and ev.exit_price.iloc[0] == 0
    assert "GONE" not in r["holdings"]


def test_classify_rules():
    st = pd.DataFrame({"symbol": ["M", "B", "C", "D"], "last_series": ["EQ", "BZ", "EQ", "BE"],
                       "fall_from_high": [-0.1, -0.5, -0.2, -0.8]})
    nse = pd.DataFrame({"symbol": ["C"], "type": ["Compulsory Delisting"]})
    out = delisting.classify(st, nse).set_index("symbol").treatment
    assert out["M"] == delisting.LAST                      # merger
    assert out["B"] == delisting.ZERO                      # suspended (BZ)
    assert out["C"] == delisting.ZERO                      # compulsorily delisted
    assert out["D"] == delisting.ZERO                      # distressed trade-for-trade


# ------------------------------------------------------------ 4. no look-ahead
def test_scores_ignore_all_data_after_the_signal_date():
    rng = np.random.default_rng(0)
    raw = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, 0.02, (len(DAYS), 30)), axis=0)),
                       index=DAYS, columns=[f"S{i}" for i in range(30)])
    series = pd.DataFrame("EQ", index=DAYS, columns=raw.columns)
    mk = lambda r: E.PITData(r, r, series, r * 1e6, members=lambda t: set(raw.columns))
    t = DAYS[320]
    a = mk(raw).scores(t, mk(raw).universe(t))
    future = raw.copy(); future.loc[DAYS[321]:] *= rng.uniform(0.1, 10, future.loc[DAYS[321]:].shape)
    b = mk(future).scores(t, mk(future).universe(t))
    pd.testing.assert_series_equal(a, b)


def test_trades_happen_the_day_after_the_signal():
    D, raw = make_world(delisting.LAST)
    r = E.run(D, start=str(DAYS[0].date()), topn=2, tax=False)
    signal_days = sorted(E.rebalance_dates(D.adj.index))
    first_buy = pd.Timestamp(r["trades"][0][0])
    first_signal = [d for d in signal_days if D.adj.index.get_loc(d) >= 260][0]
    assert first_buy == D.adj.index[D.adj.index.get_loc(first_signal) + 1]


def test_universe_uses_series_on_that_date_not_today():
    raw = pd.DataFrame({"A": np.linspace(100, 200, len(DAYS))}, index=DAYS)
    series = pd.DataFrame("EQ", index=DAYS, columns=["A"])
    series.loc[DAYS[200]:, "A"] = "BE"          # moved to trade-for-trade later
    D = E.PITData(raw, raw, series, raw, members=lambda t: {"A"})
    assert list(D.universe(DAYS[150])) == ["A"]   # was fine back then -> allowed
    assert list(D.universe(DAYS[250])) == []      # in BE on that date -> excluded
