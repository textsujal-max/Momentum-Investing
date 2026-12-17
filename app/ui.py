"""Shared helpers for the Streamlit pages: data loading, caching, formatting, settings form, charts."""
from __future__ import annotations

import hmac
import io
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import api, engine, metrics as M          # noqa: E402
from core.config import (ETF, ONE_LINERS, STOCK, STRATEGIES, UNIVERSES, Controls, RunConfig,  # noqa: E402
                         default_config)
from core.data import MarketData                     # noqa: E402

# one colour per line, the same on every page (colour-blind-safe Okabe-Ito order)
COLORS = {"A": "#0072B2", "B": "#E69F00", "C": "#009E73", "D": "#CC79A7", "E": "#56B4E9", "F": "#D55E00",
          "G": "#7F3C8D", "bench": "#555555"}
REGIME_SHADE = {"Uptrend": "rgba(0,158,115,0.07)", "Sideways": "rgba(120,120,120,0.07)",
                "Downtrend": "rgba(213,94,0,0.10)"}
DISCLAIMER = "Research tool. Past results do not predict future returns. Not investment advice."
# default results (16 Dec 2026 dashboard, research rules) shown on the strategy cards
CARD_NUMBERS = {"A": (22.2, -40.7), "B": (20.3, -30.5), "C": (18.6, -26.9), "D": (14.3, -27.7),
                "E": (15.9, -28.0), "F": (19.1, -30.9), "G": (18.5, -28.4)}


# ------------------------------------------------------------------ access
def password_gate():
    """Second lock on top of Streamlit's private-app sharing. Set app_password in Secrets."""
    try:
        pw = st.secrets.get("app_password", None)
    except Exception:
        pw = None
    if not pw or st.session_state.get("auth_ok"):
        return
    st.title("Momentum Lab")
    entered = st.text_input("Password", type="password")
    if entered and hmac.compare_digest(str(entered), str(pw)):
        st.session_state["auth_ok"] = True
        st.rerun()
    elif entered:
        st.error("Wrong password.")
    st.stop()


# ------------------------------------------------------------------ data and runs (cached)
@st.cache_resource(show_spinner="Loading 13 years of NSE prices (once per server start)...")
def market() -> MarketData:
    md = MarketData.load()
    _ = md.vol_np, md.tv_med_np, md.adj_sig_np, md.adj_ffill_np    # precompute once
    return md


@st.cache_data(show_spinner=False, max_entries=40)
def cached_three(cfg_json: str, version: str) -> dict:
    md = market()
    cfg = RunConfig.from_json(cfg_json)
    runs = api.run_three(cfg, md)
    s = api.summarise(runs, md)
    return dict(runs=runs, summary=s)


@st.cache_data(show_spinner=False, max_entries=20)
def cached_dd_report(cfg_json: str, version: str, chosen: tuple) -> pd.DataFrame:
    return api.drawdown_report(RunConfig.from_json(cfg_json), market(), list(chosen))


@st.cache_data(show_spinner=False, max_entries=20)
def cached_live(cfg_json: str, version: str, capital: float, holdings_json: str) -> dict:
    return api.live_signal(RunConfig.from_json(cfg_json), market(), capital, json.loads(holdings_json))


@st.cache_data(show_spinner=False, max_entries=10)
def cached_grid(cfg_json, version, p1, v1, p2, v2):
    return api.sensitivity(RunConfig.from_json(cfg_json), market(), p1, list(v1), p2, list(v2))


# ------------------------------------------------------------------ formatting
def inr(x: float, decimals: int = 0) -> str:
    """Indian grouping: 200000 -> Rs 2,00,000."""
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "–"
    neg = x < 0; x = abs(x)
    s = f"{x:.{decimals}f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:]); head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return ("-" if neg else "") + "₹" + whole + ("." + frac if frac else "")


def lakh(x: float) -> str:
    """Short Indian amount for cards: 2172000 -> ₹21.7 L; 1.2 crore -> ₹1.20 Cr."""
    if abs(x) >= 1e7:
        return f"₹{x / 1e7:.2f} Cr"
    return f"₹{x / 1e5:.1f} L"


def pct(x, d: int = 1, sign: bool = False) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "–"
    return f"{x * 100:+.{d}f}%" if sign else f"{x * 100:.{d}f}%"


def day(t) -> str:
    return pd.Timestamp(t).strftime("%d %b %Y").lstrip("0") if t is not None and not pd.isna(t) else "–"


def footer(md: MarketData | None = None):
    st.divider()
    v = f" · Data to {md.version}" if md is not None else ""
    st.caption(f"{DISCLAIMER}{v}")


def stale_banner(md: MarketData):
    age = (pd.Timestamp.today().normalize() - md.last_date).days
    if age > 7:
        st.warning(f"The data is {age} days old (last day {day(md.last_date)}). Run the weekly data update.")


# ------------------------------------------------------------------ settings form
def strategy_picker(key="strategy") -> str:
    labels = [f"{k}. {STRATEGIES[k]}" for k in STRATEGIES]
    choice = st.radio("Strategy", labels, key=key,
                      captions=[f"{ONE_LINERS[k]} (research result: {CARD_NUMBERS[k][0]}% a year, worst fall "
                                f"{CARD_NUMBERS[k][1]}%)" for k in STRATEGIES])
    return choice[0]


def settings_form(sid: str, md: MarketData, prefix: str = "bt") -> RunConfig | None:
    """All settings in one form so moving a slider does not start a run."""
    d = default_config(sid)
    stored = st.session_state.get(f"{prefix}_cfg_{sid}")
    c = RunConfig.from_json(stored) if stored else d
    first = md.dates[0]; last = md.last_date
    with st.form(f"{prefix}_form_{sid}"):
        with st.expander("Basics", expanded=True):
            start = st.date_input("Start date", pd.Timestamp(c.start), min_value=(first + pd.DateOffset(months=13)).date(),
                                  max_value=last.date(), help="First rebalance is on or after this day.")
            end = st.date_input("End date", pd.Timestamp(c.end or last).date(), min_value=first.date(), max_value=last.date())
            capital = st.number_input("Starting capital (₹)", 10_000, 10_00_00_000, int(c.capital), step=10_000,
                                      help="Changes share counts, rounding, the ₹15.34 DP charge drag and the tax exemption effect.")
            bench = st.selectbox("Benchmark", api.BENCHMARKS, api.BENCHMARKS.index(c.benchmark) if c.benchmark in api.BENCHMARKS else 0,
                                 help="TRI (approx) = price index plus 1.3% a year dividends. Strategy prices exclude stock dividends (~1%/yr understated).")
        kw = {}
        if sid in STOCK:
            with st.expander("Stock selection"):
                uopts = ["NIFTY500"] + [u for u in UNIVERSES if u in md.universe_from]
                ulabel = {u: UNIVERSES[u] + ("" if u == "NIFTY500" else f" (from {md.universe_from[u][:7]})")
                          for u in uopts}
                kw["universe"] = st.selectbox("Stock list to pick from", uopts,
                                              uopts.index(c.universe) if c.universe in uopts else 0,
                                              format_func=ulabel.get,
                                              help="The list as it was on each date (point in time). Lists other "
                                                   "than Nifty 500 are rebuilt from NSE press releases; before 2021 "
                                                   "up to 3% of names may differ.")
                kw["top_n"] = st.slider("Number of stocks (N)", 5, 50, c.top_n, help="Slot size = invested money ÷ N.")
                kw["buffer"] = st.slider("Buffer (keep while rank ≤ N × this)", 1.0, 3.0, float(c.buffer), 0.1,
                                         help="1.0 = no buffer. Bigger = fewer trades.")
                mopts = ["blend", "nse", "12-1", "6-1", "3m"]
                mlabel = {"blend": "Blend of 12-1 and 6-1 (default)", "nse": "NSE style (z-scores)", "12-1": "Plain 12-1",
                          "6-1": "Plain 6-1", "3m": "Plain 3-month"}
                kw["momentum"] = st.selectbox("Momentum measure", mopts, mopts.index(c.momentum), format_func=mlabel.get)
                kw["risk_adjusted"] = st.checkbox("Divide by volatility (risk-adjusted)", c.risk_adjusted)
                kw["min_price"] = st.number_input("Minimum share price (₹)", 0.0, 500.0, float(c.min_price))
                kw["max_price"] = st.number_input("Maximum share price (₹, 0 = none)", 0.0, 100000.0, float(c.max_price))
                kw["min_traded_value_cr"] = st.number_input("Minimum daily traded value (₹ crore, 6-month median)", 0.0,
                                                            100.0, float(c.min_traded_value_cr),
                                                            help="5 is a sensible floor for live use.")
                wopts = ["equal", "inverse_vol", "score_capped"]
                kw["weighting"] = st.selectbox("Weighting", wopts, wopts.index(c.weighting),
                                               format_func={"equal": "Equal", "inverse_vol": "Inverse volatility",
                                                            "score_capped": "By rank, 10% cap"}.get)
                ropts = ["off", "trim", "full"]
                kw["reweight"] = st.selectbox("Reweight kept holdings", ropts, ropts.index(c.reweight),
                                              format_func={"off": "Off (winners can grow)", "trim": "Trim winners above 1.5 × slot",
                                                           "full": "Full reweight every rebalance"}.get)
                kw["expensive_rule"] = st.selectbox("If one share costs more than a slot", ["spread", "leave_cash", "next_stock"],
                                                    ["spread", "leave_cash", "next_stock"].index(c.expensive_rule),
                                                    format_func={"spread": "Spread that money over my other stocks",
                                                                 "leave_cash": "Leave that slot in cash",
                                                                 "next_stock": "Take the next affordable stock"}.get)
        if sid in ETF:
            with st.expander("ETF selection"):
                all_etfs = list(md.etf.columns) if sid != "F" else list(default_config("F").etfs)
                kw["etfs"] = st.multiselect("Assets to choose from", all_etfs, [e for e in c.etfs if e in all_etfs])
                kw["top_k"] = st.slider("Hold the best k", 1, max(1, len(all_etfs)), c.top_k)
                lb = st.selectbox("Lookback", [1, 3, 6, 9, 12, 0], [1, 3, 6, 9, 12, 0].index(c.etf_lookback)
                                  if c.etf_lookback in (1, 3, 6, 9, 12, 0) else 2,
                                  format_func=lambda m: "Blend of 1, 3, 6, 12 months" if m == 0 else f"{m} months")
                kw["etf_lookback"] = lb
                if sid != "D":
                    kw["vol_days"] = st.slider("Volatility window (days)", 20, 252, c.vol_days)
        if sid == "G":
            with st.expander("Core-satellite"):
                kw["core"] = st.selectbox("Core", list("ABCDEF"), list("ABCDEF").index(c.core))
                kw["satellite"] = st.selectbox("Satellite", list("ABCDEF"), list("ABCDEF").index(c.satellite))
                kw["core_weight"] = st.slider("Core share", 0.0, 1.0, float(c.core_weight), 0.05)
        with st.expander("Rebalancing"):
            fopts = ["weekly", "monthly", "quarterly", "half-yearly"]
            kw["freq"] = st.selectbox("How often", fopts, fopts.index(c.freq), help="Weekly costs a lot; for comparison only.")
            kw["quarter_anchor"] = st.selectbox("Quarter months", ["feb", "mar"], ["feb", "mar"].index(c.quarter_anchor),
                                                format_func={"feb": "Feb, May, Aug, Nov", "mar": "Mar, Jun, Sep, Dec"}.get)
            kw["tranches"] = st.slider("Staggered tranches", 1, 4, c.tranches,
                                       help="Split money into parts that rebalance in different months of the quarter "
                                            "(cuts 'which day you trade' luck).")
        with st.expander("Market trend"):
            rdefs = list(__import__("core.regime", fromlist=["DEFINITIONS"]).DEFINITIONS.items())
            keys = [k for k, _ in rdefs]
            kw["regime_def"] = st.selectbox("Trend rule", keys, keys.index(c.regime_def), format_func=dict(rdefs).get)
            kw["regime_index"] = st.selectbox("Index", ["NIFTY500", "NIFTY50"], ["NIFTY500", "NIFTY50"].index(c.regime_index))
            kw["dma"] = st.slider("Moving average length (days)", 50, 300, c.dma, 10)
            kw["band"] = st.slider("Band (whipsaw protection)", 0.0, 0.05, float(c.band), 0.005, format="%.3f")
            kw["confirm_days"] = st.slider("Confirmation days", 1, 10, c.confirm_days)
            kw["regime_check"] = st.selectbox("Check the trend", ["rebalance", "daily"],
                                              ["rebalance", "daily"].index(c.regime_check),
                                              format_func={"rebalance": "At rebalance only (cheapest)",
                                                           "daily": "Every day for exits (more trades)"}.get)
            if sid in STOCK or sid == "G":
                down = {"invest": "Stay invested", "50": "50% invested", "0": "0% (all to liquid fund)",
                        "gold": "50%, cut share to GOLDBEES", "lowvol": "Switch to low-volatility score",
                        "own_trend": "Only stocks above their own 200-DMA"}
                side = {"invest": "Rules as written", "75": "75% invested", "fewer": "Fewer holdings (N × 0.67)",
                        "wide_buffer": "Buffer × 1.5"}
            else:
                down = {"invest": "Rules as written", "0": "0% (all cash)"}
                side = {"invest": "Rules as written", "hurdle": "Raise the cash hurdle by 2% a year"}
            kw["action_down"] = st.selectbox("In a downtrend", list(down), list(down).index(c.action_down)
                                             if c.action_down in down else 0, format_func=down.get)
            kw["action_side"] = st.selectbox("Sideways", list(side), list(side).index(c.action_side)
                                             if c.action_side in side else 0, format_func=side.get)
            if sid in STOCK:
                kw["action_up"] = st.selectbox("In an uptrend", ["invest", "wide_buffer"],
                                               ["invest", "wide_buffer"].index(c.action_up),
                                               format_func={"invest": "Fully invested", "wide_buffer": "Wider buffer (fewer trades)"}.get)
        with st.expander("Drawdown controls"):
            ctl = {}
            ctl["vol_target"] = st.checkbox("2 · Volatility target", c.controls.vol_target,
                                            help="Exposure = target ÷ the portfolio's own 63-day volatility (max 100%, min 30%).")
            ctl["vol_target_level"] = st.slider("Target volatility", 0.05, 0.40, float(c.controls.vol_target_level), 0.01)
            ctl["dd_brake"] = st.checkbox("3 · Drawdown brake (50% invested after a 20% fall)", c.controls.dd_brake)
            ctl["dd_brake_pct"] = st.slider("Brake after a fall of", 0.05, 0.50, float(c.controls.dd_brake_pct), 0.05)
            if sid in STOCK:
                ctl["trailing_stop"] = st.checkbox("4 · Trailing stop per stock", c.controls.trailing_stop)
                ctl["trailing_stop_pct"] = st.slider("Stop distance", 0.05, 0.50, float(c.controls.trailing_stop_pct), 0.05)
                ctl["own_trend_exit"] = st.checkbox("5 · Sell holdings below their own 100-DMA", c.controls.own_trend_exit)
                ctl["sector_cap"] = st.checkbox("6 · Sector cap (max 4 stocks / 30% per industry; today's industries)",
                                                c.controls.sector_cap)
                ctl["lowvol_tilt"] = st.slider("8 · Low-volatility tilt", 0.0, 0.5 if sid != "C" else 1.0,
                                               float(c.controls.lowvol_tilt), 0.05)
                ctl["gold_cash_sleeve"] = st.slider("9 · Gold and cash sleeve", 0.0, 0.5, float(c.controls.gold_cash_sleeve), 0.05)
            kw["controls"] = Controls(**{**c.controls.__dict__, **ctl})
        with st.expander("Costs and tax"):
            kw["costs"] = st.checkbox("Zerodha charges and slippage", c.costs)
            kw["slippage_stock"] = st.slider("Slippage per side, stocks", 0.0, 0.01, float(c.slippage_stock), 0.0005, format="%.4f")
            kw["slippage_etf"] = st.slider("Slippage per side, ETFs", 0.0, 0.01, float(c.slippage_etf), 0.0005, format="%.4f")
            kw["execution"] = st.selectbox("Trade at", ["next_close", "next_open"], ["next_close", "next_open"].index(c.execution),
                                           format_func={"next_close": "Next day's close", "next_open": "Next day's open"}.get)
            kw["tax"] = st.checkbox("Capital-gains tax", c.tax)
            kw["slab"] = st.select_slider("Your income-tax slab", [0.0, 0.05, 0.10, 0.15, 0.20, 0.30], float(c.slab),
                                          format_func=lambda x: f"{x:.0%}",
                                          help="Used for gold / international ETFs held under 12 months and liquid-fund interest.")
            fixed = st.number_input("Liquid fund return (% a year, 0 = use T-bill table)", 0.0, 10.0,
                                    float((c.cash_fixed_rate or 0) * 100), 0.25)
            kw["cash_fixed_rate"] = fixed / 100 if fixed > 0 else None
        with st.expander("Advanced"):
            kw["min_trade_rs"] = st.number_input("Skip trades smaller than (₹)", 0.0, 50_000.0, float(c.min_trade_rs), 500.0)
            kw["legacy"] = st.checkbox("Research rules of 16 Dec 2026 (old tax and charges, to compare)", c.legacy)
        b1, b2 = st.columns(2)
        go_ = b1.form_submit_button("Run backtest", type="primary", width="stretch")
        reset = b2.form_submit_button("Reset to defaults", width="stretch")
    if reset:
        st.session_state.pop(f"{prefix}_cfg_{sid}", None)
        st.rerun()
    cfg = c.with_(start=str(start), end=None if pd.Timestamp(end) >= last else str(end), capital=float(capital),
                  benchmark=bench, **kw)
    if go_:
        errs = cfg.validate(first, last, md.universe_from)
        if errs:
            for e in errs:
                st.error(e)
            return None
        st.session_state[f"{prefix}_cfg_{sid}"] = cfg.to_json()
        return cfg
    return RunConfig.from_json(stored) if stored else d     # first visit: show the default run


# ------------------------------------------------------------------ charts
def regime_shapes(labels: pd.Series) -> list:
    shapes = []
    lab = labels.copy()
    blocks = (lab != lab.shift()).cumsum()
    for _, g in lab.groupby(blocks):
        shapes.append(dict(type="rect", xref="x", yref="paper", x0=g.index[0], x1=g.index[-1], y0=0, y1=1,
                           fillcolor=REGIME_SHADE.get(g.iloc[0], "rgba(0,0,0,0)"), line_width=0, layer="below"))
    return shapes


def growth_chart(lines: dict, labels: pd.Series | None = None, log: bool = True, height=420) -> go.Figure:
    fig = go.Figure()
    for name, (s, color) in lines.items():
        dd = s / s.cummax() - 1
        fig.add_trace(go.Scatter(x=s.index, y=s.values, name=name, line=dict(color=color, width=2),
                                 customdata=np.c_[dd.values * 100],
                                 hovertemplate="%{x|%d %b %Y}<br>₹%{y:,.0f}<br>fall from peak %{customdata[0]:.1f}%<extra>"
                                               + name + "</extra>"))
    if labels is not None:
        fig.update_layout(shapes=regime_shapes(labels))
    fig.update_yaxes(type="log" if log else "linear", tickprefix="₹", tickformat=",.0f")
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=1.08),
                      hovermode="x unified")
    return fig


def drawdown_chart(lines: dict, label_worst: int = 3, height=320) -> go.Figure:
    fig = go.Figure()
    first = True
    for name, (s, color) in lines.items():
        dd = (s / s.cummax() - 1) * 100
        fig.add_trace(go.Scatter(x=dd.index, y=dd.values, name=name, fill="tozeroy" if first else None,
                                 line=dict(color=color, width=1.5), hovertemplate="%{x|%d %b %Y}: %{y:.1f}%<extra>" + name + "</extra>"))
        if first:
            for e in M.episodes(s, label_worst):
                fig.add_annotation(x=e["bottom"], y=e["depth"] * 100, text=f"{e['depth'] * 100:.0f}%, {e['days']} days",
                                   showarrow=True, arrowhead=2, ay=30)
        first = False
    fig.update_yaxes(ticksuffix="%")
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=1.1))
    return fig


def to_excel(sheets: dict, description: str) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        pd.DataFrame({"Run description": [description, DISCLAIMER]}).to_excel(xw, sheet_name="About", index=False)
        for name, df in sheets.items():
            df.to_excel(xw, sheet_name=name[:31])
    return buf.getvalue()


__all__ = ["engine", "STRATEGIES", "STOCK", "ETF", "default_config"]
