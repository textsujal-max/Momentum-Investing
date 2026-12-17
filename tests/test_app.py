"""Streamlit AppTest: every page opens and the default backtest shows numbers (spec 14.5)."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core.data import MARKET

APP = Path(__file__).resolve().parents[1] / "app"
pytestmark = [pytest.mark.slow, pytest.mark.skipif(not (MARKET / "stocks_adj").exists(),
                                                   reason="data snapshot missing")]


@pytest.mark.parametrize("page", ["this_month", "backtest", "compare", "data_health", "how_it_works"])
def test_page_runs(page, monkeypatch):
    monkeypatch.syspath_prepend(str(APP))
    at = AppTest.from_file(str(APP / "views" / f"{page}.py"), default_timeout=300)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    if page == "backtest":
        vals = [m.value for m in at.metric]
        assert len(vals) == 5 and all(v and v != "–" for v in vals)


@pytest.mark.parametrize("sid", list("ABCDEFG"))
def test_backtest_page_each_strategy(sid, monkeypatch):
    monkeypatch.syspath_prepend(str(APP))
    at = AppTest.from_file(str(APP / "views" / "backtest.py"), default_timeout=300)
    at.run()
    radio = at.radio(key="bt_strategy")
    radio.set_value([o for o in radio.options if o.startswith(sid)][0]).run()
    assert not at.exception, [e.value for e in at.exception]
    assert len(at.metric) == 5
