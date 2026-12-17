"""Data health: can the numbers be trusted?"""
import pandas as pd
import streamlit as st

import ui
from core import checks
from core.data import ROOT

md = ui.market()
st.title("Data health")
st.caption(f"Data version {md.version} · last trading day {ui.day(md.last_date)} · "
           f"{md.adj.shape[1]} stocks that were ever in the Nifty 500 (including later delisted ones)")


@st.cache_data(show_spinner="Running data checks...")
def _checks(version):
    return pd.DataFrame(checks.run_checks(ui.market())), checks.review_list(ui.market())


tab, review = _checks(md.version)
icon = {"PASS": "✅", "WARN": "⚠️", "FAIL": "❌", "NOT RUN": "⏸️"}
tab.insert(0, "", tab.result.map(icon))
st.dataframe(tab, hide_index=True, width="stretch")

c1, c2 = st.columns(2)
with c1:
    st.subheader("Stocks that stopped trading")
    st.caption("Mergers and buy-outs: sold at the last price. Suspension or insolvency: written to zero.")
    st.dataframe(md.stops[["symbol", "last_trade", "exit_day", "treatment", "reason"]], hide_index=True, height=300)
with c2:
    st.subheader("Corporate actions log")
    st.caption("Splits and bonuses found in the NSE files (every adjustment is logged).")
    ca = pd.read_csv(ROOT / "data" / "corporate_actions_log.csv")
    st.dataframe(ca, hide_index=True, height=300)
st.subheader("Big moves listed for review")
st.dataframe(review, hide_index=True, height=250)
st.caption("Survivorship: the universe on each date is the Nifty 500 as it was then (rebuilt from NSE index notices). "
           "Dividends are not in the NSE price files, so stock strategies are about 1% a year understated; "
           "benchmarks are labelled 'TRI (approx)'.")
ui.footer(md)
