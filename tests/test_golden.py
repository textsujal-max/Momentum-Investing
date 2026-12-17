"""Golden tests on the stored data snapshot (spec 14.3). Marked `golden`; about 40 seconds.

1. With `legacy=True` the new engine reproduces the 16 Dec 2026 dashboard numbers for A, B, C
   exactly (same trades), which proves the refactor did not change the maths by accident.
2. The new (fixed) engine's numbers for A to G are pinned in tests/golden_v2.json. Changing them
   needs a CHANGELOG.md entry explaining why.
3. An index-like setup lands within 2 points a year of the Nifty 500 Momentum 50 TRI.
"""
import json
from pathlib import Path

import pytest

from core import engine, metrics as M
from core.config import default_config
from core.data import MARKET, MarketData

pytestmark = [pytest.mark.golden, pytest.mark.skipif(not (MARKET / "stocks_adj").exists(),
                                                     reason="data snapshot missing")]
END = "2026-12-16"
# dashboard of 16 Dec 2026 (research/dashboard/build.py): pre-tax CAGR, after-tax CAGR, worst drawdown, trades
DASHBOARD = {"A": (0.2220, 0.1888, -0.4072, 1385), "B": (0.2030, 0.1720, -0.3047, 1480),
             "C": (0.1857, 0.1593, -0.2685, 2004)}
GOLD = json.loads((Path(__file__).parent / "golden_v2.json").read_text())


@pytest.fixture(scope="module")
def md():
    return MarketData.load()


@pytest.mark.parametrize("sid", list(DASHBOARD))
def test_legacy_mode_reproduces_dashboard(md, sid):
    pre, post, dd, n = DASHBOARD[sid]
    r = engine.run(default_config(sid, end=END, legacy=True, tax=False), md)
    assert M.cagr(r.nav) == pytest.approx(pre, abs=0.001)
    assert M.worst_drawdown(r.nav)["depth"] == pytest.approx(dd, abs=0.005)
    assert len(r.trades) == n
    rt = engine.run(default_config(sid, end=END, legacy=True, tax=True), md)
    assert M.cagr(rt.nav) == pytest.approx(post, abs=0.001)


@pytest.mark.parametrize("sid", list("ABCDEFG"))
def test_new_engine_golden_numbers(md, sid):
    for tax, key in ((False, "after_costs"), (True, "after_tax")):
        r = engine.run(default_config(sid, end=END, tax=tax), md)
        g = GOLD[sid][key]
        assert M.cagr(r.nav) == pytest.approx(g["cagr"], abs=0.001), key
        assert M.worst_drawdown(r.nav)["depth"] == pytest.approx(g["max_dd"], abs=0.005), key
        assert len(r.trades) == g["trades"], key


def test_index_like_setup_close_to_momentum_50_tri(md):
    r = engine.run(default_config("A", top_n=50, freq="half-yearly", momentum="nse", tax=False, end=END), md)
    assert abs(M.cagr(r.nav) - 0.207) < 0.02         # NSE Nifty500 Momentum 50 TRI 2014-2026 about 20.7%


def test_niftybees_buy_and_hold_matches_etf(md):
    """An ETF 'strategy' that always holds NIFTYBEES (cash hurdle switched off by a -100% hurdle)."""
    cfg = default_config("D", etfs=["NIFTYBEES"], top_k=1, end=END, costs=False, tax=False)
    cfg = cfg.with_(action_side="invest")
    from core import strategies as S
    orig = S.etf_weights
    S.etf_weights = lambda px, t, c, hurdle_add=0.0, legacy_equal=None: ({"NIFTYBEES": 1.0}, px.iloc[-1] * 0)
    try:
        r = engine.run(cfg, md)
    finally:
        S.etf_weights = orig
    p = md.etf["NIFTYBEES"].reindex(r.nav.index).ffill()
    first_trade = r.trades.date.iloc[0]
    nav = r.nav.loc[str(first_trade):]; p = p.loc[str(first_trade):]
    assert abs(M.cagr(nav) - M.cagr(p)) < 0.001
