"""Momentum Lab: screener, backtester and portfolio builder for Indian stocks and ETFs.
Run locally:  streamlit run app.py
Education and research only. This app never places orders.
"""
import io
from datetime import date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

from mlab import data as D
from mlab import engine as E
from mlab import universe as U
import extra_tabs as X

st.set_page_config(page_title="Momentum Lab", page_icon="📈", layout="wide")
BENCH_TICKERS = {"Nifty 500": "^CRSLDX", "Nifty 50": "^NSEI", "Nifty 50 ETF (NIFTYBEES)": "NIFTYBEES.NS"}


# ------------------------------------------------------------------ cached loaders
@st.cache_data(ttl=6 * 3600, show_spinner="Loading the stock list...")
def get_universe(name: str, pasted: str) -> pd.DataFrame:
    return U.from_text(pasted) if name == "Paste my own symbols" else U.load_universe(name)


@st.cache_data(ttl=6 * 3600, show_spinner="Checking NSE surveillance lists...")
def get_flags(manual: str):
    return U.flagged_stocks(manual)


@st.cache_data(ttl=6 * 3600, show_spinner="Downloading prices (about 1 minute for 500 stocks)...")
def get_prices(tickers: tuple, start: str):
    return D.download(list(tickers), start=start)


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def get_bench(ticker: str, start: str) -> pd.Series:
    s = yf.download(ticker, start=start, auto_adjust=True, progress=False)["Close"]
    s = s.iloc[:, 0] if isinstance(s, pd.DataFrame) else s
    s.index = pd.to_datetime(s.index).tz_localize(None)
    return s


def pct(x, d=1):
    return "" if pd.isna(x) else f"{x * 100:.{d}f}%"


def rupees(x):
    return f"₹{x:,.0f}"


# ------------------------------------------------------------------ sidebar
st.sidebar.title("📈 Momentum Lab")
st.sidebar.caption("Learning and research tool. Not investment advice. Never places orders.")

choices = U.list_universes() + ["Paste my own symbols"]
uni_name = st.sidebar.selectbox("1. Universe (what to pick from)", choices, index=0)
is_etf = uni_name.startswith("ETF")
pasted = ""
if uni_name == "Paste my own symbols":
    pasted = st.sidebar.text_area("NSE symbols, separated by spaces or commas", "RELIANCE TCS INFY HDFCBANK ICICIBANK")

st.sidebar.markdown("**2. Strategy rules**")
top_n = st.sidebar.slider("Number of holdings", 2, 30, 3 if is_etf else 15)
weighting = st.sidebar.selectbox("How to split money across holdings", list(E.WEIGHT_SCHEMES),
                                 help="Schemes are written for 12 holdings; with a different number they are cut or stretched.")
score = st.sidebar.selectbox("Momentum measure", ["blend", "12-1", "6M", "3M"],
                             help="blend = average rank of 12-1 month, 6 month and 3 month returns")
risk_adj = st.sidebar.checkbox("Risk-adjusted (return ÷ volatility)", value=False,
                               help="Favours smooth climbers over jumpy stocks. NSE's Momentum 30 index uses this idea.")
rebal = st.sidebar.selectbox("Rebalance", ["M", "2W", "W", "Q"],
                             format_func={"M": "Monthly", "2W": "Every 2 weeks", "W": "Weekly", "Q": "Quarterly"}.get)
buffer = st.sidebar.slider("Keep a holding while its rank is within", 0, 60, 0 if is_etf else 2 * top_n,
                           help="Buffer rule. 0 = off. A bigger buffer means fewer trades and lower costs.")
above_dma = st.sidebar.checkbox("Only buy above the 200-day average", value=not is_etf)
abs_mom = st.sidebar.checkbox("Only hold if 12-month return beats cash", value=is_etf,
                              help="'Absolute momentum' (Antonacci). Moves to cash when nothing is rising.")
max_px = st.sidebar.number_input("Maximum share price (₹, 0 = no limit)", 0, 1_000_000, 0, 1000,
                                 help="Skip very expensive shares (e.g. Bosch, MRF) so each position can buy whole shares. "
                                      "A good limit is your capital divided by the number of holdings.")
min_tv = st.sidebar.number_input("Minimum daily traded value (₹ crore)", 0.0, 500.0, 0.0 if is_etf else 5.0, 1.0)

st.sidebar.markdown("**3. Market trend rule**")
bench_name = st.sidebar.selectbox("Trend and comparison index", list(BENCH_TICKERS),
                                  index=2 if is_etf else 0)
trend_rule = st.sidebar.radio("When the index is below its 200-day average",
                              ["none", "half", "full"], horizontal=True,
                              format_func={"none": "Stay invested", "half": "Half cash", "full": "Full cash"}.get)
trend_daily = st.sidebar.checkbox("Check the trend every day (not only at rebalance)", value=False)

st.sidebar.markdown("**4. Money and costs**")
capital = st.sidebar.number_input("Capital (₹)", 10000, 100_000_000, 200000, 10000)
cost = st.sidebar.number_input("Cost per buy or sell (%)", 0.0, 2.0, 0.25, 0.05,
                               help="STT 0.1% + stamp duty + exchange fees + GST + slippage. 0.25% is a fair estimate for delivery trades.") / 100
cash_rate = st.sidebar.number_input("Return on idle cash (% a year)", 0.0, 15.0, 6.5, 0.5) / 100
start = st.sidebar.date_input("Backtest from", date(2014, 1, 1), min_value=date(2008, 1, 1))

with st.sidebar.expander("Excluded stocks (surveillance)"):
    manual = st.text_area("Extra symbols to exclude", "", help="E.g. stocks you see on the NSE ASM/GSM lists")

# ------------------------------------------------------------------ data
uni = get_universe(uni_name, pasted)
if uni.empty:
    st.warning("The universe is empty. Add some symbols.")
    st.stop()
flags, flag_status = get_flags(manual)
flagged_here = uni[uni["Symbol"].isin(flags["Symbol"])].merge(flags, on="Symbol")
data_start = str(pd.Timestamp(start) - pd.DateOffset(years=2))[:10]
close, volume, split_fixes = get_prices(tuple(uni["Ticker"]), data_start)
bench = get_bench(BENCH_TICKERS[bench_name], data_start).reindex(close.index).ffill()

cfg = E.Config(top_n=top_n, score=score, risk_adjusted=risk_adj, rebalance=rebal, buffer=buffer,
               above_200dma=above_dma, min_traded_value_cr=min_tv, max_price=max_px, rank_weights=E.WEIGHT_SCHEMES[weighting], abs_momentum=abs_mom,
               trend_rule=trend_rule, trend_check_daily=trend_daily, cost_per_side=cost,
               cash_rate=cash_rate, exclude=frozenset(flagged_here["Ticker"]))

info = uni.set_index("Ticker")[["Symbol", "Name", "Category"]]
today = close.index[-1]
scored = E.score_table(E.momentum_table(close, today, volume, cash_rate), cfg)
uptrend_now = bool(E.market_uptrend(bench, cfg.trend_ma).iloc[-1])
exposure_now = E.exposure_for(uptrend_now, trend_rule)

st.title("Momentum Lab")
st.caption(f"{uni_name}: {len(uni)} names · prices up to {today:%d %b %Y} · "
           f"{len(flagged_here)} flagged names excluded · market trend: "
           f"{'🟢 UP (index above 200-day average)' if uptrend_now else '🔴 DOWN (index below 200-day average)'}")

tab_scr, tab_bt, tab_honest, tab_dm, tab_pf, tab_mkt, tab_data, tab_how = st.tabs(
    ["🔎 Screener", "🧪 Backtest", "✅ Honest backtest", "🔁 Dual Momentum", "💼 Portfolio",
     "🌡️ Market trend", "🩺 Data health", "📘 How it works"])

# ------------------------------------------------------------------ screener
with tab_scr:
    show = scored.join(info, how="left")
    show = show[["rank", "Symbol", "Name", "Category", "price", "score", "ret_12_1", "ret_6m", "ret_3m",
                 "vol_1y", "pct_from_52w_high", "above_200dma"] +
                (["traded_value_cr"] if "traded_value_cr" in show else []) + ["eligible"]]
    show = show.rename(columns={"rank": "Rank", "price": "Price", "score": "Score (0-100)",
                                "ret_12_1": "12-1M %", "ret_6m": "6M %", "ret_3m": "3M %",
                                "vol_1y": "Volatility %", "pct_from_52w_high": "From 52w high %",
                                "above_200dma": "Above 200DMA", "traded_value_cr": "Traded value ₹cr",
                                "eligible": "Passes filters"})
    for c in ["12-1M %", "6M %", "3M %", "Volatility %", "From 52w high %"]:
        show[c] = (show[c] * 100).round(1)
    show = show.round({"Price": 2, "Score (0-100)": 1, "Traded value ₹cr": 1})
    only = st.toggle("Show only stocks that pass all filters", value=True)
    view = show[show["Passes filters"]] if only else show
    st.dataframe(view, width="stretch", hide_index=True, height=560)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        show.to_excel(xl, sheet_name="Screener", index=False)
        flagged_here.to_excel(xl, sheet_name="Excluded (flagged)", index=False)
        pd.DataFrame({"Setting": list(cfg.__dict__), "Value": [str(v)[:200] for v in cfg.__dict__.values()]}).to_excel(xl, sheet_name="Settings", index=False)
    st.download_button("⬇️ Download Excel", buf.getvalue(), f"momentum_screener_{today:%Y-%m-%d}.xlsx")

# ------------------------------------------------------------------ backtest
with tab_bt:
    st.warning("**Survivorship bias:** the backtest uses *today's* index members for every past year. "
               "Stocks that crashed out of the index are missing, so results look better than reality. "
               "Compare against 'All names, equal weight' below, and see the **✅ Honest backtest** tab for the "
               "corrected result.", icon="⚠️")
    run = st.button("▶ Run backtest", type="primary")
    if run or "bt" in st.session_state:
        if run:
            with st.spinner("Backtesting..."):
                res = E.backtest(close, bench, cfg, start=str(start), capital=capital, volume=volume)
                eq_cfg = E.Config(top_n=10_000, buffer=0, above_200dma=False, cost_per_side=cost,
                                  cash_rate=cash_rate, rebalance="M", exclude=cfg.exclude)
                ew = E.backtest(close, bench, eq_cfg, start=str(start), capital=capital)
                st.session_state.bt = (res, ew)
        res, ew = st.session_state.bt
        bm = E.benchmark_equity(bench, res.equity.index, capital)
        curves = {"Strategy": res.equity, f"{bench_name} (price index)": bm, "All names, equal weight": ew.equity}
        stt = pd.DataFrame({k: E.stats(v, cash_rate) for k, v in curves.items()}).T
        s = stt.loc["Strategy"]
        c = st.columns(6)
        c[0].metric("₹ at the end", rupees(s["End value"]), f"from {rupees(capital)}")
        c[1].metric("Yearly return (CAGR)", pct(s["CAGR"]), f"{(s['CAGR'] - stt.iloc[1]['CAGR']) * 100:+.1f} pts vs index")
        c[2].metric("Worst fall (max drawdown)", pct(s["Max drawdown"]), f"index {pct(stt.iloc[1]['Max drawdown'])}", delta_color="off")
        c[3].metric("Sharpe ratio", f"{s['Sharpe']:.2f}", f"index {stt.iloc[1]['Sharpe']:.2f}", delta_color="off")
        c[4].metric("Time in stocks", pct(res.exposure.mean(), 0))
        c[5].metric("Costs paid", rupees(res.costs_paid))

        fig = go.Figure()
        for k, v in curves.items():
            fig.add_scatter(x=v.index, y=v, name=k, line=dict(width=2.5 if k == "Strategy" else 1.5))
        fig.update_layout(title="Growth of your capital (log scale)", yaxis_type="log", height=420,
                          legend=dict(orientation="h"), margin=dict(t=40, b=10))
        st.plotly_chart(fig, width="stretch")
        fig2 = go.Figure()
        for k in list(curves)[:2]:
            fig2.add_scatter(x=curves[k].index, y=E.drawdown(curves[k]) * 100, name=k, fill="tozeroy")
        fig2.update_layout(title="Drawdown: % below the previous peak", height=260, margin=dict(t=40, b=10))
        st.plotly_chart(fig2, width="stretch")

        fmt = stt.copy()
        for col in ["Total return", "CAGR", "Volatility", "Max drawdown", "Best year", "Worst year", "% months positive"]:
            fmt[col] = fmt[col].map(pct)
        for col in ["Start value", "End value"]:
            fmt[col] = fmt[col].map(rupees)
        for col in ["Sharpe", "Sortino", "Calmar"]:
            fmt[col] = fmt[col].map(lambda x: f"{x:.2f}")
        fmt["Max drawdown date"] = pd.to_datetime(fmt["Max drawdown date"]).dt.date
        st.subheader("Key numbers")
        st.dataframe(fmt.T, width="stretch")
        st.subheader("Year by year")
        st.dataframe((E.yearly_returns(curves) * 100).round(1).style.background_gradient(cmap="RdYlGn", vmin=-40, vmax=60, axis=None),
                     width="stretch")
        st.subheader("Every rebalance")
        h = res.holdings.copy()
        h["picks"] = h["picks"].map(lambda p: ", ".join(x.replace(".NS", "") for x in p))
        h["turnover"] = (h["turnover"] * 100).round(0)
        st.dataframe(h, width="stretch", hide_index=True)
    else:
        st.info("Pick your rules in the sidebar, then press **Run backtest**. Try the trend rule set to "
                "'Stay invested', 'Half cash' and 'Full cash' to see what cashing out in a downtrend does.")

# ------------------------------------------------------------------ portfolio
with tab_pf:
    picks = sorted(E.pick(scored, cfg), key=lambda p: scored.at[p, "rank"])
    st.subheader(f"Today's model portfolio for {rupees(capital)}")
    if not uptrend_now and trend_rule != "none":
        st.error(f"Market is in a downtrend, so your rule puts only {exposure_now:.0%} in stocks.")
    st.caption("Paste what you hold now to get the exact buy and sell list. Format: SYMBOL quantity, one per line.")
    held_txt = st.text_area("Current holdings (optional)", "", placeholder="TCS 5\nINFY 10")
    current = {}
    for line in held_txt.splitlines():
        parts = line.replace(",", " ").split()
        if len(parts) == 2 and parts[1].isdigit():
            current[parts[0].upper().replace(".NS", "") + ".NS"] = int(parts[1])
    prices_now = close.ffill().iloc[-1]
    orders = E.build_orders(picks, prices_now, capital, exposure_now, current, cfg.rank_weights)
    if orders.empty:
        st.info("No names pass the filters right now. The rules say: stay in cash.")
    else:
        orders = orders.merge(info, left_on="Ticker", right_index=True, how="left")
        orders = orders[["Action", "Symbol", "Name", "Price", "Current qty", "Target qty", "Trade qty", "Target value", "Weight %"]]
        st.dataframe(orders.round(2), width="stretch", hide_index=True)
        invested = orders["Target value"].sum()
        c = st.columns(3)
        c[0].metric("Invested", rupees(invested))
        c[1].metric("Left in cash", rupees(capital - invested))
        c[2].metric("Next rebalance", {"M": "End of month", "2W": "In 2 weeks", "W": "End of week", "Q": "End of quarter"}[rebal])
        st.download_button("⬇️ Download order list (CSV)", orders.to_csv(index=False), "orders.csv")
    st.info("🔒 Broker connection (Zerodha Kite) is not switched on. When it is, this list becomes a "
            "basket you approve order by order. Nothing is ever placed automatically.")

# ------------------------------------------------------------------ market trend
with tab_mkt:
    ma = bench.rolling(200).mean()
    last5y = bench.index >= bench.index[-1] - pd.DateOffset(years=5)
    fig = go.Figure()
    fig.add_scatter(x=bench.index[last5y], y=bench[last5y], name=bench_name)
    fig.add_scatter(x=ma.index[last5y], y=ma[last5y], name="200-day average", line=dict(dash="dash"))
    fig.update_layout(title=f"{bench_name} and its 200-day average", height=380, margin=dict(t=40, b=10))
    st.plotly_chart(fig, width="stretch")
    p = close.ffill()
    breadth = (p > p.rolling(200, min_periods=200).mean()).where(p.rolling(200).count() == 200).mean(axis=1) * 100
    c = st.columns(3)
    c[0].metric("Index vs 200-day average", pct(bench.iloc[-1] / ma.iloc[-1] - 1))
    c[1].metric("Names above their 200-day average", f"{breadth.iloc[-1]:.0f}%")
    c[2].metric("Trend signal", "UP 🟢" if uptrend_now else "DOWN 🔴")
    figb = go.Figure(go.Scatter(x=breadth.index[last5y], y=breadth[last5y], name="Breadth"))
    figb.add_hline(y=50, line_dash="dot")
    figb.update_layout(title="Market breadth: % of names above their 200-day average", height=280, margin=dict(t=40, b=10))
    st.plotly_chart(figb, width="stretch")
    st.caption("Rule of thumb used by many momentum investors: buy new momentum names only when the index is "
               "above its 200-day average. Breadth below ~40% often comes with weak momentum returns.")

# ------------------------------------------------------------------ data health
with tab_data:
    st.subheader("Data sources")
    st.write({"Prices": "Yahoo Finance (free, adjusted for splits and dividends)", **flag_status})
    rep = D.health_report(close)
    c = st.columns(3)
    c[0].metric("Names with prices", f"{close.notna().any().sum()} / {len(uni)}")
    c[1].metric("Stale (no price for 7+ days)", int(rep["stale"].sum()))
    c[2].metric("Suspicious one-day jumps (>40%)", int(rep["suspicious_jump"].sum()))
    if split_fixes:
        st.info("Repaired missed stock splits in the free data (older prices rescaled): " +
                ", ".join(f"{k.replace('.NS', '')} ({v})" for k, v in split_fixes.items()))
    st.dataframe(rep, width="stretch")
    st.subheader("Excluded because flagged")
    st.dataframe(flagged_here, width="stretch", hide_index=True)

# ------------------------------------------------------------------ extra tabs
with tab_honest:
    X.render_honest_backtest()
with tab_dm:
    X.render_dual_momentum(capital)

# ------------------------------------------------------------------ explainer
with tab_how:
    st.markdown(open("HOW_IT_WORKS.md", encoding="utf-8").read())
