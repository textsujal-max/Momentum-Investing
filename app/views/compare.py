"""Compare up to four saved runs side by side."""
import pandas as pd
import streamlit as st

import ui
from core import metrics as M
from core.config import STRATEGIES, RunConfig

md = ui.market()
st.title("Compare runs")
saved = st.session_state.get("compare", [])
with st.expander("Add a strategy with default settings"):
    cols = st.columns(len(STRATEGIES))
    for col, k in zip(cols, STRATEGIES):
        if col.button(k, help=STRATEGIES[k], width="stretch"):
            saved.append(dict(name=f"{len(saved) + 1}. {k} {STRATEGIES[k]} (default)",
                              cfg=ui.default_config(k).to_json()))
            st.session_state["compare"] = saved[-4:]
            st.rerun()
if not saved:
    st.info("Save runs from the Backtest page (➕ Save this run to Compare) or add default strategies above.")
    ui.footer(md); st.stop()
if st.button("Clear all"):
    st.session_state["compare"] = []; st.rerun()

palette = ["#0072B2", "#E69F00", "#009E73", "#CC79A7"]
lines, rows, monthly = {}, [], {}
with st.spinner("Running..."):
    for k, s in enumerate(saved):
        cfg = RunConfig.from_json(s["cfg"])
        out = ui.cached_three(s["cfg"], md.version)
        m = out["summary"]["metrics"]; nav = out["runs"]["taxed"].nav
        lines[s["name"]] = (nav / nav.iloc[0] * 2e5, palette[k % 4])
        monthly[s["name"]] = M.monthly(nav)
        rows.append({"Run": s["name"], "CAGR after tax": m["cagr_tax"], "CAGR after costs": m["cagr_net"],
                     "Worst drawdown": m["max_dd"], "Sharpe": m["sharpe"], "Calmar": m["calmar"],
                     "Worst 12 months": m["worst_12m"], "Longest underwater (days)": m["longest_underwater_days"],
                     "Trades per year": m["trades_per_year"], "Charges (₹)": m["charges"], "Tax (₹)": m["tax"],
                     "Settings": cfg.describe()})
first = RunConfig.from_json(saved[0]["cfg"])
bench = ui.cached_three(saved[0]["cfg"], md.version)["summary"]["bench"]
lines[first.benchmark] = (bench / bench.iloc[0] * 2e5, ui.COLORS["bench"])
st.caption("Growth of ₹2 lakh after costs and tax (runs rescaled to the same start).")
st.plotly_chart(ui.growth_chart(lines, log=st.toggle("Log scale", True)), width="stretch")
st.plotly_chart(ui.drawdown_chart(lines, label_worst=0), width="stretch")
st.dataframe(pd.DataFrame(rows).style.format({"CAGR after tax": "{:.1%}", "CAGR after costs": "{:.1%}",
                                              "Worst drawdown": "{:.1%}", "Sharpe": "{:.2f}", "Calmar": "{:.2f}",
                                              "Worst 12 months": "{:.1%}", "Trades per year": "{:.0f}",
                                              "Charges (₹)": "₹{:,.0f}", "Tax (₹)": "₹{:,.0f}"}), hide_index=True)
if len(monthly) > 1:
    st.write("**Correlation of monthly returns** (lower = they help each other more)")
    st.dataframe(pd.DataFrame(monthly).corr().round(2))
ui.footer(md)
