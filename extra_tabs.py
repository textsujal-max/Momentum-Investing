"""Two extra dashboard tabs:
  * Dual Momentum: today's signal (live ETF prices), a backtest you can adjust, and the 20-year study.
  * Honest backtest: the survivorship-corrected results (real Nifty 500 on each date, delisted stocks kept).
Education and research only. Nothing here places orders.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

from mlab import data as D
from mlab import dual_momentum as DM
from mlab import engine as E

ROOT = Path(__file__).resolve().parent
DM_RESULTS = ROOT / "research" / "results" / "dual_momentum"
SV_RESULTS = ROOT / "results" / "survivorship"

DM_ASSETS = {
    "NIFTYBEES": "India: Nifty 50",
    "JUNIORBEES": "India: Nifty Next 50",
    "MON100": "US: Nasdaq 100",
    "GOLDBEES": "Gold",
}
TAX_CLASS = {"NIFTYBEES": "equity", "JUNIORBEES": "equity", "MON100": "other", "GOLDBEES": "other"}
LOOKBACKS = {"12 months (classic)": (12,), "6 months": (6,), "Blend of 1, 3, 6 and 12 months": (1, 3, 6, 12)}


def _pct(x, d=1):
    return "" if pd.isna(x) else f"{x * 100:.{d}f}%"


def _rs(x):
    return "" if pd.isna(x) else f"₹{x:,.0f}"


def _fmt_stats(df: pd.DataFrame) -> pd.DataFrame:
    """Make a stats table readable: % for returns, 2 decimals for ratios, ₹ for money."""
    out = df.copy()
    for c in out.columns:
        lc = c.lower()
        if any(k in lc for k in ["cagr", "drawdown", "maxdd", "volatility", "vol", "best year", "worst year",
                                 "months in cash", "total return", "% months"]):
            out[c] = out[c].map(_pct)
        elif any(k in lc for k in ["sharpe", "sortino", "calmar", "switches", "turnover"]):
            out[c] = out[c].map(lambda x: "" if pd.isna(x) else f"{x:.2f}")
        elif any(k in lc for k in ["rs", "final", "value", "₹"]):
            out[c] = out[c].map(_rs)
        elif "days" in lc or "events" in lc:
            out[c] = out[c].map(lambda x: "" if pd.isna(x) else f"{x:,.0f}")
    return out


@st.cache_data(ttl=6 * 3600, show_spinner="Downloading ETF prices...")
def _etf_prices() -> tuple[pd.DataFrame, dict]:
    raw = yf.download([f"{t}.NS" for t in DM_ASSETS], start="2010-01-01", auto_adjust=True,
                      progress=False)["Close"]
    raw.columns = [c.replace(".NS", "") for c in raw.columns]
    raw.index = pd.to_datetime(raw.index).tz_localize(None)
    raw, fixes = D.repair_splits(raw)
    raw = raw[raw.notna().mean(axis=1) > 0.5].ffill()
    return raw, fixes


# ====================================================================== Dual Momentum
def render_dual_momentum(capital: float):
    st.markdown(
        "**Dual Momentum** (Gary Antonacci) is a simple once-a-month rule for big asset classes:\n"
        "1. **Relative momentum:** of a few ETFs (Indian stocks, US stocks, gold), pick the one that rose most.\n"
        "2. **Absolute momentum:** hold it only if it also beat a liquid fund over the same period. "
        "If it didn't, the market is falling: sit in a liquid fund instead.")

    c = st.columns([2, 1.3, 1])
    assets = c[0].multiselect("ETFs to choose from", list(DM_ASSETS), ["NIFTYBEES", "MON100", "GOLDBEES"],
                              format_func=lambda t: f"{t} ({DM_ASSETS[t]})")
    look = c[1].selectbox("Look-back period", list(LOOKBACKS))
    top_k = c[2].radio("Hold", [1, 2], format_func=lambda k: "Best 1" if k == 1 else "Best 2 (50/50)",
                       help="Holding the best 2 halved the worst fall in the 20-year study.")
    c2 = st.columns(3)
    use_abs = c2[0].checkbox("Go to liquid fund when nothing beats it", value=True)
    tax = c2[1].checkbox("Deduct Indian capital-gains tax", value=False)
    cost = c2[2].number_input("Cost per buy or sell (%)", 0.0, 1.0, 0.10, 0.05, key="dm_cost") / 100
    if not assets:
        st.info("Pick at least one ETF.")
        return

    px, fixes = _etf_prices()
    px = px[assets].copy()
    px[DM.SAFE] = DM.cash_index(px.index)
    cfg = DM.DMConfig(risky=assets, lookbacks=LOOKBACKS[look], top_k=top_k, absolute=use_abs,
                                 cost_per_side=cost, tax=tax, tax_class=TAX_CLASS)

    # ---------------- today's signal
    today = px.index[-1]
    target, sc = DM.choose(px, today, cfg)
    st.subheader(f"Today's signal (prices up to {today:%d %b %Y})")
    hold_txt = " + ".join(("Liquid fund" if a == DM.SAFE else f"{a} ({DM_ASSETS[a]})") +
                          (f" {w:.0%}" if len(target) > 1 else "") for a, w in target.items())
    (st.error if DM.SAFE in target and len(target) == 1 else st.success)(f"**Hold: {hold_txt}**")
    sig = sc.rename(index={DM.SAFE: "Liquid fund (hurdle)"}).to_frame("Momentum score")
    sig["Beats liquid fund?"] = [("—" if i == "Liquid fund (hurdle)" else ("Yes" if v > sc[DM.SAFE] else "No"))
                                 for i, v in sig["Momentum score"].items()]
    sig["Momentum score"] = sig["Momentum score"].map(_pct)
    st.dataframe(sig, width="stretch")
    st.caption("The official signal is taken on the last trading day of each month, and the switch is made the next "
               "trading day. Mid-month this shows what the rule would say if the month ended today.")

    # ---------------- backtest
    st.subheader("Backtest with real NSE ETFs")
    try:
        res = DM.backtest(px, cfg, start="2013-01-01", capital=capital)
    except ValueError as e:
        st.warning(str(e))
        return
    curves = {"Dual Momentum": res.equity}
    for a in assets:
        curves[f"Buy & hold {a}"] = E.benchmark_equity(px[a], res.equity.index, capital)
    stt = pd.DataFrame({k: E.stats(v) for k, v in curves.items()}).T
    s = stt.loc["Dual Momentum"]
    m = st.columns(5)
    m[0].metric("₹ at the end", _rs(s["End value"]), f"from {_rs(capital)}")
    m[1].metric("Yearly return (CAGR)", _pct(s["CAGR"]))
    m[2].metric("Worst fall", _pct(s["Max drawdown"]))
    m[3].metric("Switches per year", f"{DM.switches_per_year(res.log):.1f}")
    m[4].metric("Costs + tax paid", _rs(res.costs_paid + res.taxes_paid))
    fig = go.Figure()
    for k, v in curves.items():
        fig.add_scatter(x=v.index, y=v, name=k, line=dict(width=2.6 if k == "Dual Momentum" else 1.3))
    fig.update_layout(title=f"Growth of {_rs(capital)} from {res.equity.index[0]:%b %Y} (log scale)",
                      yaxis_type="log", height=400, legend=dict(orientation="h"), margin=dict(t=40, b=10))
    st.plotly_chart(fig, width="stretch")
    fig2 = go.Figure()
    for k in curves:
        fig2.add_scatter(x=curves[k].index, y=E.drawdown(curves[k]) * 100, name=k)
    fig2.update_layout(title="Drawdown: % below the previous peak", height=260, margin=dict(t=40, b=10))
    st.plotly_chart(fig2, width="stretch")

    cols = ["End value", "CAGR", "Volatility", "Sharpe", "Max drawdown", "Worst year", "Best year"]
    st.dataframe(_fmt_stats(stt[cols]), width="stretch")
    left, right = st.columns(2)
    with left:
        st.markdown("**Year by year**")
        st.dataframe((E.yearly_returns(curves) * 100).round(1), width="stretch")
    with right:
        st.markdown("**Share of months in each holding**")
        t = DM.time_in(res.log).rename(index={DM.SAFE: "Liquid fund"})
        st.dataframe(t.map(_pct).to_frame("Months"), width="stretch")
        with st.expander("Every monthly decision"):
            st.dataframe(res.log[["signal_date", "holding"]].iloc[::-1], width="stretch", hide_index=True)
    if fixes:
        st.caption("Repaired missed splits in the free price data: " + ", ".join(fixes))
    st.caption("MON100 often traded above its real value (2022-2024) because of RBI limits on overseas funds; "
               "the backtest uses the market price you would actually have paid.")

    # ---------------- 20-year study
    st.subheader("20-year study, Oct 2006 to Dec 2026 (includes the 2008 crash)")
    st.caption("Built with index data (Nifty 500, S&P 500 and gold, converted to rupees) because the ETFs are younger. "
               "Full write-up: research/DUAL_MOMENTUM.md.")
    if (DM_RESULTS / "summary_long.csv").exists():
        lng = pd.read_csv(DM_RESULTS / "summary_long.csv", index_col=0)
        keep = [c for c in ["CAGR", "Max drawdown", "Sharpe", "Worst year", "Switches/yr", "Months in cash"] if c in lng]
        st.dataframe(_fmt_stats(lng[keep]), width="stretch")
    if (DM_RESULTS / "chart_2006_2026.png").exists():
        st.image(str(DM_RESULTS / "chart_2006_2026.png"))
    if (DM_RESULTS / "sensitivity.csv").exists():
        with st.expander("How much the look-back period matters"):
            sen = pd.read_csv(DM_RESULTS / "sensitivity.csv", index_col=0)
            st.dataframe(_fmt_stats(sen[["CAGR", "Max drawdown", "Sharpe"]]), width="stretch")
    st.info("**What the study found:** the classic 12-month version roughly matched simply holding the Nifty 500 "
            "(12.0% vs 12.1% a year) but with a much smaller crash (-46% vs -64%). Holding the best 2 instead of 1 "
            "cut the worst fall to -21%. Stock momentum earned more, with bigger swings.")


# ====================================================================== Honest backtest
NEW = "NEW: real Nifty 500 on each date + all fixes"
OLD = "OLD as reported (Yahoo, today's listed stocks)"


def render_honest_backtest():
    st.markdown(
        "The **Backtest** tab uses *today's* Nifty 500 list for every past year. That flatters the results: companies "
        "that crashed or delisted are missing, and stocks that joined the index *because* they rallied are included. "
        "This tab shows the corrected test: **the real Nifty 500 on each month-end since 2014**, rebuilt from 100 NSE "
        "press releases, with NSE's own daily prices for every stock (including ones that later delisted). "
        "A stock that was delisted for insolvency counts as a **total loss**.")
    if not (SV_RESULTS / "summary.csv").exists():
        st.warning("The corrected results are not in this copy of the app (results/survivorship/ is missing).")
        return
    summ = pd.read_csv(SV_RESULTS / "summary.csv", index_col=0)
    mv = pd.read_csv(SV_RESULTS / "monthly_value.csv", index_col=0, parse_dates=True)
    yr = pd.read_csv(SV_RESULTS / "yearly.csv", index_col=0)

    st.caption("Setup: ₹2 lakh, 15 stocks, monthly rebalance, equal weight, risk-adjusted 12-1 and 6-1 month momentum, "
               "keep a holding while it ranks in the top 30, Zerodha costs + 0.15% slippage, short- and long-term "
               f"capital-gains tax. Period: {mv.index[0]:%b %Y} to {mv.index[-1]:%b %Y}. Pre-computed by "
               "backtest/survivorship/ (it downloads 13 years of NSE files, so it doesn't run live).")

    n, o = summ.loc[NEW], summ.loc[OLD]
    m = st.columns(4)
    m[0].metric("₹2 lakh grew to (corrected)", _rs(n["final"]), f"biased test said {_rs(o['final'])}", delta_color="off")
    m[1].metric("Yearly return (corrected)", _pct(n["CAGR"]), f"{(n['CAGR'] - o['CAGR']) * 100:+.1f} pts vs biased test")
    m[2].metric("Worst fall", _pct(n["MaxDD"]), f"biased test {_pct(o['MaxDD'])}", delta_color="off")
    nifty = mv["Nifty 500 index (price)"]
    yrs = (nifty.index[-1] - nifty.index[0]).days / 365.25
    m[3].metric("Nifty 500 index (price)", _pct((nifty.iloc[-1] / nifty.iloc[0]) ** (1 / yrs) - 1), "yearly return",
                delta_color="off")

    default = [c for c in [NEW, "NEW, half cash in downtrend", OLD, "Nifty 500 index (price)"] if c in mv]
    pick = st.multiselect("Lines on the chart", list(mv.columns), default)
    fig = go.Figure()
    for k in pick:
        fig.add_scatter(x=mv.index, y=mv[k], name=k, line=dict(width=2.6 if k == NEW else 1.4,
                                                               dash="dot" if k.startswith("OLD") else None))
    fig.update_layout(title="Growth of ₹2 lakh, after costs and tax (log scale)", yaxis_type="log", height=440,
                      legend=dict(orientation="h"), margin=dict(t=40, b=10))
    st.plotly_chart(fig, width="stretch")

    st.subheader("Key numbers")
    show = summ.rename(columns={"final": "End value (₹)", "MaxDD": "Max drawdown", "Vol": "Volatility",
                                "Turnover_pa": "Turnover per year", "Costs_Rs": "Costs (₹)", "Tax_Rs": "Tax (₹)",
                                "Delisting_events": "Delisting events hit", "Delisted_to_zero": "Delisted to zero"})
    st.dataframe(_fmt_stats(show), width="stretch")

    st.subheader("Where the extra return in the biased test came from")
    steps = [r for r in summ.index if r.startswith(("OLD as", "S1", "S2", "S3", "NEW:"))]
    fig3 = go.Figure(go.Bar(x=[s.split(":")[0].split(" (")[0][:40] for s in steps],
                            y=summ.loc[steps, "CAGR"] * 100, text=[_pct(v) for v in summ.loc[steps, "CAGR"]],
                            textposition="outside", marker_color=["#9aa0a6"] * (len(steps) - 1) + ["#1f6feb"]))
    fig3.update_layout(yaxis_title="Yearly return %", height=320, margin=dict(t=20, b=10))
    st.plotly_chart(fig3, width="stretch")
    st.markdown(
        "- **Dead stocks** cost about 2 points a year (S1 to S2).\n"
        "- **The universe matters most** (about 11 points). Picking from \"the 500 most traded stocks\" is not the "
        "Nifty 500: in that run 45% of buys were smaller stocks outside the index that often ran up fast, many likely "
        "under NSE surveillance at the time.\n"
        "- **The trend rule still helps after the fix:** half cash in downtrends cut the worst fall from -44% to -33% "
        "for about 2 points a year less return.")

    st.subheader("Year by year")
    ycols = [c for c in [NEW, "NEW, half cash in downtrend", OLD, "Nifty 500 index (price)", "Nifty 50 index (price)"] if c in yr]
    st.dataframe((yr[ycols] * 100).round(1), width="stretch")

    if (SV_RESULTS / "vs_momentum_indices.csv").exists():
        with st.expander("Check against NSE's official momentum indices"):
            vi = pd.read_csv(SV_RESULTS / "vs_momentum_indices.csv", index_col=0)
            st.dataframe((vi * 100).round(1), width="stretch")
            st.caption("If the corrected engine is right, its before-cost returns should move with the official "
                       "Nifty 500 Momentum 50 and Nifty 200 Momentum 30 total-return indices, which they broadly do.")
    st.info("**Bottom line:** expect something closer to **19% a year after costs and tax** than the 40%+ in the "
            "Backtest tab, with falls of 30 to 45% along the way. That is still well ahead of the Nifty 500, "
            "but past results do not promise future returns.")
