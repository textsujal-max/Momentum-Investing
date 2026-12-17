"""This month: what the chosen strategy says to hold now, and the trades to get there."""
import json

import pandas as pd
import streamlit as st

import ui
from core import api
from core.config import STRATEGIES, RunConfig

md = ui.market()
ui.stale_banner(md)
st.title("This month")
st.caption("What the strategy would hold if you rebalanced at the next close. It uses exactly the same code as the "
           "backtest. Nothing is ever sent to your broker.")

c1, c2 = st.columns([1, 1])
with c1:
    sid = st.selectbox("Strategy", list(STRATEGIES), format_func=lambda k: f"{k}. {STRATEGIES[k]}", index=0)
    stored = st.session_state.get(f"bt_cfg_{sid}")
    use_bt = st.checkbox("Use my settings from the Backtest page", bool(stored), disabled=not stored)
    cfg = RunConfig.from_json(stored) if (stored and use_bt) else ui.default_config(sid)
    capital = st.number_input("Money to invest (₹)", 10_000, 10_00_00_000, 2_00_000, step=10_000)
with c2:
    st.write("**Your current holdings** (optional): one line per stock, `SYMBOL, quantity`. "
             "You can paste from Kite → Holdings → Download, or upload a CSV.")
    up = st.file_uploader("Holdings CSV", type=["csv"], label_visibility="collapsed")
    text = st.text_area("Holdings", height=140, placeholder="NIFTYBEES, 100\nTCS, 3",
                        value=up.read().decode() if up else "")
current = api.parse_holdings(text)

with st.spinner("Working out today's targets..."):
    sig = ui.cached_live(cfg.to_json(), md.version, float(capital), json.dumps(current, sort_keys=True))

badge = {"Uptrend": "🟢 Uptrend", "Sideways": "⚪ Sideways", "Downtrend": "🔴 Downtrend"}[sig["regime"]]
a, b, c = st.columns(3)
a.metric("Market trend today", badge, help=f"{cfg.regime_index} with rule '{cfg.regime_def}'.")
b.metric("Prices from", ui.day(sig["date"]))
c.metric("Cash / liquid fund left", ui.inr(sig["cash_left"]))

tgt = sig["target"].copy()
st.subheader("Target portfolio")
if tgt.empty:
    st.info("The strategy holds nothing right now: everything sits in the liquid fund.")
else:
    show = tgt.rename(columns={"part": "Part", "symbol": "Symbol", "rank": "Rank", "score": "Score", "weight": "Weight",
                               "price": "Last price (₹)", "shares": "Shares", "value": "Amount (₹)"})
    st.dataframe(show[["Part", "Symbol", "Rank", "Score", "Weight", "Last price (₹)", "Shares", "Amount (₹)"]]
                 .style.format({"Weight": "{:.1%}", "Score": "{:.3f}", "Last price (₹)": "₹{:,.2f}",
                                "Amount (₹)": "₹{:,.0f}"}, na_rep="–"), hide_index=True)
    if any("(index)" in s for s in tgt.symbol):
        st.caption("MIDCAP(index) is an index proxy: buy a Nifty Midcap ETF for that amount.")
    if (tgt.shares == 0).any():
        st.caption("A share costs more than its slot for some stocks (0 shares): with more capital they would fit.")

st.subheader("Trades to get there")
if not current:
    st.caption("No current holdings entered, so this is the full buy list.")
st.dataframe(sig["trades"].style.format({"price": "₹{:,.2f}", "value": "₹{:,.0f}"}, na_rep="–"), hide_index=True)
st.download_button("Download trade list (CSV)", ("# " + cfg.describe(md.version) + "\n" + sig["trades"].to_csv(index=False)
                                                 ).encode(), "trade_list.csv")
st.info("Check prices in Kite before placing orders. ASM/GSM surveillance lists are not available historically; "
        "check today's picks against NSE's current lists yourself.")
ui.footer(md)
