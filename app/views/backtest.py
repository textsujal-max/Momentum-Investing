"""Backtest: settings on the left, results on the right (spec 12.2)."""
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import ui
from core import api, metrics as M
from core.config import STOCK, STRATEGIES

md = ui.market()
ui.stale_banner(md)
st.title("Backtest a strategy")
left, right = st.columns([1, 2.6], gap="large")
with left:
    sid = ui.strategy_picker("bt_strategy")
    cfg = ui.settings_form(sid, md)

with right:
    if cfg is None:
        st.info("Pick a strategy and press **Run backtest**.")
        ui.footer(md); st.stop()
    with st.spinner(f"Running {STRATEGIES[cfg.strategy]}: before costs, after costs and after tax..."):
        out = ui.cached_three(cfg.to_json(), md.version)
    runs, S = out["runs"], out["summary"]
    m = S["metrics"]
    main = runs["taxed"]
    base = None
    if cfg.changed_from_default() and set(cfg.changed_from_default()) - {"start", "end", "capital", "benchmark"}:
        d0 = ui.default_config(cfg.strategy).with_(start=cfg.start, end=cfg.end, capital=cfg.capital,
                                                   benchmark=cfg.benchmark)
        base = ui.cached_three(d0.to_json(), md.version)["summary"]["metrics"]
    st.caption(cfg.describe(md.version))
    ch = cfg.changed_from_default()
    if ch:
        st.caption("Changed from default: " + ", ".join(f"**{k}** = {v}" for k, v in ch.items()))

    def delta(key, fmt):
        if base is None:
            return None
        return fmt(m[key] - base[key]) + " vs default"

    c = st.columns(5)
    c[0].metric("Final value (L = lakh)", ui.lakh(m["final"]), delta(("final"), lambda x: ui.lakh(x)), help="After costs and tax.")
    c[1].metric("Yearly return after tax (CAGR)", ui.pct(m["cagr_tax"]), delta("cagr_tax", lambda x: ui.pct(x, sign=True)),
                help="Compound annual growth of what you keep, after Zerodha charges and capital-gains tax.")
    c[2].metric("Worst fall (drawdown)", ui.pct(m["max_dd"]), delta("max_dd", lambda x: ui.pct(x, sign=True)),
                help=f"Peak {ui.day(m['dd_peak'])}, bottom {ui.day(m['dd_bottom'])}, recovered {ui.day(m['dd_recovery'])}.")
    c[3].metric("Sharpe ratio", f"{m['sharpe']:.2f}", delta("sharpe", lambda x: f"{x:+.2f}"),
                help="(Average monthly return above the liquid fund × 12) ÷ (monthly volatility × √12).")
    c[4].metric(f"vs {cfg.benchmark}", ui.pct(m["cagr_tax"] - m["bench_cagr"], sign=True),
                help=f"Benchmark {ui.pct(m['bench_cagr'])} a year, before any tax on the benchmark.")
    st.caption(f"Before costs {ui.pct(m['cagr_gross'])} → after costs {ui.pct(m['cagr_net'])} → after costs and tax "
               f"**{ui.pct(m['cagr_tax'])}** a year · {m['trades_per_year']:.0f} trades a year · "
               f"{ui.inr(m['charges'])} charges · {ui.inr(m['tax'])} tax")
    if st.button("➕ Save this run to Compare"):
        saved = st.session_state.setdefault("compare", [])
        name = f"{cfg.strategy} {STRATEGIES[cfg.strategy]}" + (" (changed)" if ch else "")
        saved.append(dict(name=f"{len(saved) + 1}. {name}", cfg=cfg.to_json()))
        st.session_state["compare"] = saved[-4:]
        st.success("Saved. Open the Compare page to see up to 4 runs side by side.")

    tabs = st.tabs(["Growth", "Drawdown", "Year by year", "Rolling", "Regimes", "Drawdown controls",
                    "Trades and holdings", "Costs and tax", "Downloads"])
    color = ui.COLORS.get(cfg.strategy, "#0072B2")
    bench = S["bench"]
    with tabs[0]:
        log = st.toggle("Log scale", True, help="Log scale shows equal % moves as equal heights.")
        lines = {f"{cfg.strategy} after tax": (main.nav, color),
                 f"{cfg.strategy} before tax": (runs["net"].nav, color + "88"),
                 cfg.benchmark: (bench, ui.COLORS["bench"])}
        st.plotly_chart(ui.growth_chart(lines, main.regime, log), width="stretch")
        st.caption("Background: light green = uptrend, grey = sideways, light red = downtrend (label known that day).")
        if cfg.tranches > 1 or cfg.strategy == "G":
            st.write("**Parts of this run** (each with its share of capital)")
            subs = pd.DataFrame({k: v for k, v in main.sub_navs.items()})
            st.line_chart(subs)
            if cfg.tranches > 1:
                cg = {k: M.cagr(v) for k, v in main.sub_navs.items()}
                st.caption("Spread across start months (timing luck): " +
                           ", ".join(f"{k} {ui.pct(v)}" for k, v in cg.items()))
    with tabs[1]:
        st.plotly_chart(ui.drawdown_chart({cfg.strategy: (main.nav, color), cfg.benchmark: (bench, ui.COLORS["bench"])}),
                        width="stretch")
        r1, r2 = st.columns(2)
        r1.write(pd.DataFrame({
            "Measure": ["Worst fall", "Longest time underwater", "Current fall from peak", "Worst 12 months",
                        "Best 12 months", "Sortino ratio", "Calmar ratio (CAGR ÷ worst fall)", "Volatility"],
            "Value": [ui.pct(m["max_dd"]), f"{m['longest_underwater_days']} days", ui.pct(m["current_dd"]),
                      ui.pct(m["worst_12m"]), ui.pct(m["best_12m"]), f"{m['sortino']:.2f}", f"{m['calmar']:.2f}",
                      ui.pct(m["volatility"])]}).set_index("Measure"))
        eps = pd.DataFrame(M.episodes(main.nav, 5))
        if len(eps):
            eps["depth"] = eps.depth.map(ui.pct)
            for k in ("peak", "bottom", "recovery"):
                eps[k] = eps[k].map(ui.day)
            r2.write("**Worst falls**"); r2.dataframe(eps, hide_index=True)
    with tabs[2]:
        yr = pd.DataFrame({cfg.strategy: M.calendar_years(main.nav), cfg.benchmark: M.calendar_years(bench)})
        fig = go.Figure([go.Bar(x=yr.index, y=yr[c_] * 100, name=c_, marker_color=col)
                         for c_, col in ((cfg.strategy, color), (cfg.benchmark, ui.COLORS["bench"]))])
        fig.update_layout(barmode="group", height=320, margin=dict(t=20, b=10), yaxis_ticksuffix="%")
        st.plotly_chart(fig, width="stretch")
        mr = M.monthly(main.nav)
        hm = pd.DataFrame({"year": mr.index.year, "month": mr.index.strftime("%b"), "r": mr.values * 100})
        hm = hm.pivot(index="year", columns="month", values="r")[
            ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]]
        st.plotly_chart(px.imshow(hm, color_continuous_scale="RdYlGn", color_continuous_midpoint=0, text_auto=".1f",
                                  aspect="auto", labels=dict(color="%")).update_layout(height=420, margin=dict(t=10)),
                        width="stretch")
        st.caption(f"{ui.pct(m['pct_positive_months'], 0)} of months were positive. Best year {ui.pct(m['best_year'])}, "
                   f"worst year {ui.pct(m['worst_year'])}.")
    with tabs[3]:
        r3 = M.rolling_cagr(M.monthly(main.nav), 3); b3 = M.rolling_cagr(M.monthly(bench), 3)
        fig = go.Figure([go.Scatter(x=r3.index, y=r3 * 100, name=cfg.strategy, line_color=color),
                         go.Scatter(x=b3.index, y=b3 * 100, name=cfg.benchmark, line_color=ui.COLORS["bench"])])
        fig.add_hline(y=0); fig.update_layout(height=340, yaxis_ticksuffix="%", margin=dict(t=20))
        st.plotly_chart(fig, width="stretch")
        st.write(f"Rolling 3-year return: worst {ui.pct(m['roll3_min'])}, average {ui.pct(m['roll3_avg'])}. "
                 f"Beat the benchmark in {ui.pct(m['pct_3y_beat'], 0)} of 3-year windows.")
        st.write(f"Beta {m['beta']:.2f} · alpha {ui.pct(m['alpha'])} a year · up capture {m['up_capture']:.2f} · "
                 f"down capture {m['down_capture']:.2f} · information ratio {m['info_ratio']:.2f} · "
                 f"t-stat {m['t_stat']:.2f} (below 2 the edge may be luck) · probabilistic Sharpe {ui.pct(m['psr'], 0)}")
        split = st.date_input("Out-of-sample check: split the test at", pd.Timestamp("2020-01-01"))
        st.dataframe(api.split_metrics(main.nav, S["cash"], str(split)).style.format(
            {"cagr": "{:.1%}", "max_dd": "{:.1%}", "sharpe": "{:.2f}"}), hide_index=True)
    with tabs[4]:
        rt = S["regimes"].copy(); bt = S["bench_regimes"]
        rt["benchmark"] = bt.ann_return.values
        fig = go.Figure([go.Bar(x=[f"{r} ({n} months)" for r, n in zip(rt.regime, rt.months)], y=rt.ann_return * 100,
                                name=cfg.strategy, marker_color=color),
                         go.Bar(x=[f"{r} ({n} months)" for r, n in zip(rt.regime, rt.months)], y=rt.benchmark * 100,
                                name=cfg.benchmark, marker_color=ui.COLORS["bench"])])
        fig.update_layout(barmode="group", height=320, yaxis_ticksuffix="%", margin=dict(t=20))
        st.plotly_chart(fig, width="stretch")
        st.caption("Annualised return in months that STARTED in each regime (label known at the start). "
                   "Few downtrend months = small sample; read with care. In 2014-2026 downtrend months were often "
                   "followed by rebounds, so cutting exposure lowered drawdowns but also returns.")
        inv = main.invested.resample("W-FRI").last() * 100
        st.plotly_chart(px.area(inv, labels={"value": "% invested", "index": ""}).update_layout(
            height=250, showlegend=False, margin=dict(t=10)), width="stretch")
        st.caption(f"Average invested share {ui.pct(m['invested_avg'], 0)}.")
    with tabs[5]:
        opts = api.controls_for(cfg.strategy)
        chosen = st.multiselect("Controls to test (each alone, then all together)", opts, opts[:2])
        if st.button("Run drawdown report", disabled=not chosen):
            with st.spinner(f"Running {len(chosen) + 2} backtests..."):
                rep = ui.cached_dd_report(cfg.to_json(), md.version, tuple(chosen))
            best = rep["Calmar"].idxmax()
            show = rep.drop(columns="_nav")
            st.dataframe(show.style.format({"CAGR after tax": "{:.1%}", "Worst drawdown": "{:.1%}", "Calmar": "{:.2f}",
                                            "Worst 12 months": "{:.1%}", "Trades per year": "{:.0f}",
                                            "Charges paid (Rs)": "₹{:,.0f}"})
                         .apply(lambda r: ["background-color: #e8f4ea" if r.name == best else "" for _ in r], axis=1),
                         hide_index=True)
            st.caption("Green row = best Calmar ratio (return per unit of worst fall), not the best return. "
                       "Controls 3 and 4 depend on the path of prices and can lock in losses; see 'Times fired'.")
            st.plotly_chart(px.scatter(show, x="Worst drawdown", y="CAGR after tax", text="Run").update_traces(
                textposition="top center").update_layout(height=380, xaxis_tickformat=".0%", yaxis_tickformat=".0%"),
                width="stretch")
    with tabs[6]:
        tr = main.trades.copy()
        q = st.text_input("Search trades (symbol or action)")
        if q:
            tr = tr[tr.symbol.str.contains(q.upper(), na=False) | tr.action.str.contains(q.upper(), na=False)]
        st.dataframe(tr, hide_index=True, height=320)
        if len(main.events):
            st.write("**Stocks that stopped trading while held**"); st.dataframe(main.events, hide_index=True)
        st.write("**Holdings at the end**")
        st.dataframe(main.final_holdings, hide_index=True)
        hc = pd.DataFrame({"Holdings": main.holdings_count, "Cash %": main.cash / main.nav * 100}).resample("W-FRI").last()
        st.line_chart(hc)
    with tabs[7]:
        g, n, t = m["cagr_gross"], m["cagr_net"], m["cagr_tax"]
        fig = go.Figure(go.Waterfall(x=["Before costs", "Charges & slippage", "After costs", "Tax", "After tax"],
                                     measure=["absolute", "relative", "total", "relative", "total"],
                                     y=[g * 100, (n - g) * 100, 0, (t - n) * 100, 0],
                                     text=[ui.pct(g), ui.pct(n - g), ui.pct(n), ui.pct(t - n), ui.pct(t)]))
        fig.update_layout(height=320, yaxis_ticksuffix="%", margin=dict(t=20))
        st.plotly_chart(fig, width="stretch")
        st.write(f"Charges paid {ui.inr(m['charges'])} ({ui.pct(m['charges_pct_pa'], 2)} a year) · tax paid "
                 f"{ui.inr(m['tax'])} · tax drag {ui.pct(m['tax_drag'])} a year · turnover {m['turnover']:.1f}× a year. "
                 f"Tax if everything were sold on the last day: {ui.inr(main.unrealised_tax)} (a note; not in CAGR).")
        if len(main.tax_years):
            st.write("**Tax by financial year** (gain buckets after FIFO; losses set off and carried forward by law)")
            st.dataframe(main.tax_years.fillna(0).round(0), hide_index=True)
    with tabs[8]:
        desc = cfg.describe(md.version)
        sheets = {"daily_value": pd.DataFrame({"after_tax": main.nav, "after_costs": runs["net"].nav,
                                               "before_costs": runs["gross"].nav, "benchmark": bench}),
                  "trades": main.trades, "tax_years": main.tax_years,
                  "metrics": pd.DataFrame({"value": {k: str(v) for k, v in m.items()}})}
        st.download_button("Download Excel", ui.to_excel(sheets, desc), f"backtest_{cfg.strategy}.xlsx")
        st.download_button("Download daily values (CSV)", ("# " + desc + "\n" + sheets["daily_value"].to_csv()).encode(),
                           f"backtest_{cfg.strategy}.csv")
        st.download_button("Download settings preset (JSON)", cfg.to_json(), f"preset_{cfg.strategy}.json")
        up = st.file_uploader("Load a preset (JSON)", type="json")
        if up is not None:
            loaded = ui.RunConfig.from_json(up.read().decode())
            st.session_state[f"bt_cfg_{loaded.strategy}"] = loaded.to_json()
            st.success(f"Loaded a preset for strategy {loaded.strategy}. Pick it on the left and press Run.")
        with st.expander("Sensitivity grid (two settings at once)"):
            st.warning("The best cell is likely luck. Prefer settings where the neighbours are also good.")
            if cfg.strategy in STOCK:
                p1, v1, p2, v2 = "top_n", (10, 15, 20, 30), "buffer", (1.0, 1.5, 2.0, 3.0)
            else:
                p1, v1, p2, v2 = "top_k", (1, 2, 3), "etf_lookback", (3, 6, 12)
            st.write(f"Grid: **{p1}** {v1} × **{p2}** {v2} = {len(v1) * len(v2)} runs (after tax).")
            if st.button("Run grid"):
                with st.spinner("Running the grid..."):
                    gdf = ui.cached_grid(cfg.to_json(), md.version, p1, v1, p2, v2)
                for col_ in ("CAGR after tax", "Worst drawdown"):
                    pv = gdf.pivot(index=p1, columns=p2, values=col_) * 100
                    st.plotly_chart(px.imshow(pv, text_auto=".1f", color_continuous_scale="RdYlGn", aspect="auto",
                                              title=col_ + " (%)").update_layout(height=320), width="stretch")
                st.caption(f"{len(gdf)} combinations tried.")
ui.footer(md)
