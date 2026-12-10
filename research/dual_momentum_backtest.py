"""Backtest Gary Antonacci's Dual Momentum for an Indian investor, and compare it with
buy-and-hold and with the stock momentum strategy in mlab/engine.py.

Run:  python research/dual_momentum_backtest.py OUTPUT_FOLDER [--skip-stocks]
Writes summary.csv, yearly.csv, signals.csv, dual_momentum_backtest.xlsx and charts.
Education and research only.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import matplotlib
import numpy as np
import pandas as pd
import yfinance as yf

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from mlab import data as MD  # noqa: E402
from mlab import dual_momentum as DM  # noqa: E402
from mlab import engine as E  # noqa: E402
from mlab import universe as U  # noqa: E402

CAPITAL = 200000.0
SHARPE_CASH = 0.065
# Price indices leave out dividends. Add a typical dividend yield so they compare fairly
# with cash (which does earn interest). Gold pays nothing.
DIV_YIELD = {"India (Nifty 500)": 0.013, "India (Nifty 50)": 0.013, "India midcaps (Midcap 50)": 0.009,
             "US (S&P 500, in Rs)": 0.018, "US (Nasdaq 100, in Rs)": 0.008, "Gold (in Rs)": 0.0}


def yahoo(tickers: list[str], start="2003-01-01") -> pd.DataFrame:
    d = yf.download(tickers, start=start, auto_adjust=True, progress=False)["Close"]
    d.index = pd.to_datetime(d.index).tz_localize(None)
    return d


def clean_spikes(s: pd.Series, tol: float = 0.03) -> pd.Series:
    """Drop bad ticks: a price more than `tol` away from the median of the 11 days around it.
    (Yahoo's USD/INR has fake 5-6% one-day jumps in Jan 2012 that reverse straight away.)"""
    s = s.dropna()
    med = s.rolling(11, center=True, min_periods=3).median()
    return s[(s / med - 1).abs() <= tol]


def with_dividends(s: pd.Series, y: float) -> pd.Series:
    days = np.r_[0, np.diff(s.index.values).astype("timedelta64[D]").astype(float)]
    return s * np.cumprod((1 + y) ** (days / 365.0))


def index_assets() -> pd.DataFrame:
    """Long history (2005 onwards) from indices; foreign assets converted to rupees."""
    raw = yahoo(["^CRSLDX", "^NSEI", "^NSEMDCP50", "^GSPC", "^NDX", "GC=F", "INR=X"])
    ind = raw["^CRSLDX"].dropna().index                     # Indian trading days
    raw["INR=X"] = clean_spikes(raw["INR=X"])
    f = raw.ffill().reindex(ind)                           # US/gold: last known price
    px = pd.DataFrame({
        "India (Nifty 500)": f["^CRSLDX"],
        "India (Nifty 50)": f["^NSEI"],
        "India midcaps (Midcap 50)": f["^NSEMDCP50"],
        "US (S&P 500, in Rs)": f["^GSPC"] * f["INR=X"],
        "US (Nasdaq 100, in Rs)": f["^NDX"] * f["INR=X"],
        "Gold (in Rs)": f["GC=F"] * f["INR=X"],
    })
    px = px.loc["2005-10-01":]
    for c in px:
        s = px[c].dropna()
        px.loc[s.index, c] = with_dividends(s, DIV_YIELD[c])
    px[DM.SAFE] = DM.cash_index(px.index)
    return px


def etf_assets() -> tuple[pd.DataFrame, dict]:
    """Real, buyable NSE ETFs (prices include dividends). Shorter history."""
    t = {"NIFTYBEES": "NIFTYBEES.NS", "JUNIORBEES": "JUNIORBEES.NS", "MON100": "MON100.NS",
         "GOLDBEES": "GOLDBEES.NS"}
    raw = yahoo(list(t.values()), start="2009-01-01").rename(columns={v: k for k, v in t.items()})
    raw, fixes = MD.repair_splits(raw)
    raw = raw[raw.notna().mean(axis=1) > 0.5].ffill()
    raw[DM.SAFE] = DM.cash_index(raw.index)
    return raw, fixes


def sharpe_stats(eq: pd.Series) -> dict:
    s = E.stats(eq, SHARPE_CASH)
    return {k: s[k] for k in ["CAGR", "Volatility", "Sharpe", "Sortino", "Max drawdown",
                              "Longest underwater (days)", "Best year", "Worst year"] if k in s}


def run_all(out: Path, skip_stocks: bool):
    out.mkdir(parents=True, exist_ok=True)
    px = index_assets()
    IN5, IN50, MID, US, NDX, GOLD = px.columns[:6]
    TAX = {IN5: "equity", IN50: "equity", MID: "equity", US: "other", NDX: "other", GOLD: "other"}
    rows, curves, logs = {}, {}, {}

    def add(name, eq, extra=None):
        eq = eq / eq.iloc[0] * CAPITAL
        curves[name] = eq
        rows[name] = {**sharpe_stats(eq), **(extra or {})}

    def dm(name, risky, start, **kw):
        cfg = DM.DMConfig(risky=risky, tax_class=TAX, **kw)
        r = DM.backtest(px[risky + [DM.SAFE]], cfg, start=start, capital=CAPITAL)
        add(name, r.equity, {"Switches/yr": DM.switches_per_year(r.log),
                             "Months in cash": DM.time_in(r.log).get(DM.SAFE, 0.0),
                             "Costs Rs": r.costs_paid, "Tax Rs": r.taxes_paid})
        logs[name] = r.log
        return r

    # ---------- long test: Oct 2006 onwards (covers the 2008 crash)
    S = "2006-10-01"
    main = {
        "DM classic: India vs US, else cash": [IN5, US],
        "DM + gold: India, US, gold": [IN5, US, GOLD],
        "Absolute only: India or cash": [IN5],
    }
    for n, r in main.items():
        dm(n, r, S)
    dm("DM + gold, after tax", [IN5, US, GOLD], S, tax=True)
    dm("DM + gold, top 2 (50/50)", [IN5, US, GOLD], S, top_k=2)
    dm("DM + gold, blended 1-3-6-12m", [IN5, US, GOLD], S, lookbacks=(1, 3, 6, 12))
    dm("Relative only (never cash): India, US, gold", [IN5, US, GOLD], S, absolute=False)
    first = curves["DM classic: India vs US, else cash"].index
    for n in [IN5, US, GOLD]:
        add(f"Buy & hold {n}", px[n].reindex(first))
    mix = (px[[IN5, US, GOLD]].reindex(first).pct_change().fillna(0) @ np.array([0.6, 0.2, 0.2]))
    add("Buy & hold 60% India / 20% US / 20% gold (daily rebalanced, no cost)", (1 + mix).cumprod())
    long_tbl = pd.DataFrame(rows).T
    long_curves = dict(curves)

    # ---------- lookback sensitivity (is 12 months special or lucky?)
    sens = {}
    for lb in [3, 6, 9, 12, 15]:
        r = DM.backtest(px[[IN5, US, GOLD, DM.SAFE]], DM.DMConfig(risky=[IN5, US, GOLD], lookbacks=(lb,)),
                        start=S, capital=CAPITAL)
        sens[f"{lb} months"] = sharpe_stats(r.equity)
    # cash at a flat 6.5% instead of the T-bill table
    px2 = px.copy(); px2[DM.SAFE] = DM.cash_index(px.index, constant=0.065)
    r = DM.backtest(px2[[IN5, US, GOLD, DM.SAFE]], DM.DMConfig(risky=[IN5, US, GOLD]), start=S, capital=CAPITAL)
    sens["12 months, cash at flat 6.5%"] = sharpe_stats(r.equity)
    # start in a different year (does the result depend on lucky timing?)
    for st_ in ["2009-01-01", "2012-01-01", "2016-01-01", "2020-01-01"]:
        r = DM.backtest(px[[IN5, US, GOLD, DM.SAFE]], DM.DMConfig(risky=[IN5, US, GOLD]), start=st_, capital=CAPITAL)
        b = px[IN5].reindex(r.equity.index)
        sens[f"start {st_[:4]}: DM + gold"] = sharpe_stats(r.equity)
        sens[f"start {st_[:4]}: Nifty 500 buy & hold"] = sharpe_stats(b)
    sens_tbl = pd.DataFrame(sens).T

    # ---------- real ETFs (Apr 2012 onwards, MON100 needs a year of history)
    etf, fixes = etf_assets()
    ETAX = {"NIFTYBEES": "equity", "JUNIORBEES": "equity", "MON100": "other", "GOLDBEES": "other"}
    erows, ecurves = {}, {}
    for n, risky, kw in [
        ("ETF DM: NIFTYBEES vs MON100, else liquid fund", ["NIFTYBEES", "MON100"], {}),
        ("ETF DM + gold: NIFTYBEES, MON100, GOLDBEES", ["NIFTYBEES", "MON100", "GOLDBEES"], {}),
        ("ETF DM + gold, after tax", ["NIFTYBEES", "MON100", "GOLDBEES"], {"tax": True}),
        ("ETF DM 4-way: + JUNIORBEES", ["NIFTYBEES", "JUNIORBEES", "MON100", "GOLDBEES"], {}),
    ]:
        r = DM.backtest(etf[risky + [DM.SAFE]], DM.DMConfig(risky=risky, tax_class=ETAX, **kw),
                        start="2012-04-01", capital=CAPITAL)
        eq = r.equity
        ecurves[n] = eq
        erows[n] = {**sharpe_stats(eq), "Switches/yr": DM.switches_per_year(r.log),
                    "Months in cash": DM.time_in(r.log).get(DM.SAFE, 0.0), "Tax Rs": r.taxes_paid}
        logs[n] = r.log
    ei = next(iter(ecurves.values())).index
    for n in ["NIFTYBEES", "MON100", "GOLDBEES"]:
        b = etf[n].reindex(ei); b = b / b.iloc[0] * CAPITAL
        ecurves[f"Buy & hold {n}"] = b; erows[f"Buy & hold {n}"] = sharpe_stats(b)
    etf_tbl = pd.DataFrame(erows).T

    # ---------- same window as the stock strategy (2014 onwards), all on one table
    crows, ccurves = {}, {}
    S2 = "2014-01-01"
    for n, risky in [("DM classic: India vs US, else cash", [IN5, US]),
                     ("DM + gold: India, US, gold", [IN5, US, GOLD])]:
        r = DM.backtest(px[risky + [DM.SAFE]], DM.DMConfig(risky=risky), start=S2, capital=CAPITAL)
        ccurves[n] = r.equity; crows[n] = sharpe_stats(r.equity)
    ci = ccurves["DM + gold: India, US, gold"].index
    for n, s in [("Nifty 50 buy & hold", px[IN50]), ("Nifty 500 buy & hold", px[IN5])]:
        b = s.reindex(ci); b = b / b.iloc[0] * CAPITAL; ccurves[n] = b; crows[n] = sharpe_stats(b)
    if not skip_stocks:
        uni = U.load_universe("Nifty 500")
        close, volume, _ = MD.download(list(uni["Ticker"]), start="2012-01-01")
        bench = px[IN5].reindex(close.index).ffill()
        base = dict(top_n=15, rebalance="M", buffer=30, above_200dma=True, cost_per_side=0.0025,
                    min_traded_value_cr=5.0)
        for n, kw in [("Stock momentum (current app default)", {}),
                      ("Stock momentum + dual-momentum filters", dict(abs_momentum=True, trend_rule="full"))]:
            res = E.backtest(close, bench, E.Config(**base, **kw), start=S2, capital=CAPITAL, volume=volume)
            ccurves[n] = res.equity; crows[n] = sharpe_stats(res.equity)
    cmp_tbl = pd.DataFrame(crows).T

    # ---------- yearly returns
    yearly = E.yearly_returns({k: v for k, v in long_curves.items()
                               if k in list(main) + [f"Buy & hold {IN5}", f"Buy & hold {US}", f"Buy & hold {GOLD}"]})
    yearly_cmp = E.yearly_returns(ccurves)

    # ---------- latest signal (what it would hold today)
    sig = {}
    for n in ["DM + gold: India, US, gold", "ETF DM + gold: NIFTYBEES, MON100, GOLDBEES"]:
        lg = logs[n].iloc[-1]
        sig[n] = {"signal date": lg["signal_date"].date(), "holding": lg["holding"],
                  **{k.replace("score_", "12m return "): round(v * 100, 1) for k, v in lg.items()
                     if k.startswith("score_")}}

    # ---------- save
    for name, t in [("summary_long", long_tbl), ("summary_etf", etf_tbl), ("summary_vs_stocks", cmp_tbl),
                    ("sensitivity", sens_tbl), ("yearly_long", yearly), ("yearly_vs_stocks", yearly_cmp)]:
        t.to_csv(out / f"{name}.csv")
    sig_df = pd.DataFrame(sig).T
    with pd.ExcelWriter(out / "dual_momentum_backtest.xlsx") as xw:
        pd.DataFrame({"Read me": README}).to_excel(xw, sheet_name="Read me", index=False)
        long_tbl.to_excel(xw, sheet_name="2006-2026 indices")
        etf_tbl.to_excel(xw, sheet_name="2012-2026 real ETFs")
        cmp_tbl.to_excel(xw, sheet_name="2014-2026 vs stock momentum")
        sens_tbl.to_excel(xw, sheet_name="Robustness checks")
        yearly.to_excel(xw, sheet_name="Yearly 2006-2026")
        yearly_cmp.to_excel(xw, sheet_name="Yearly 2014-2026")
        sig_df.to_excel(xw, sheet_name="Signal today")
        logs["DM + gold: India, US, gold"].to_excel(xw, sheet_name="Monthly decisions (DM+gold)", index=False)
    chart(long_curves, list(main) + [f"Buy & hold {IN5}", f"Buy & hold {US}"], out / "chart_2006_2026.png",
          "Dual momentum vs buy & hold, Rs 2 lakh from Oct 2006 (log scale)")
    chart(ccurves, list(ccurves), out / "chart_vs_stock_momentum.png",
          "Dual momentum vs stock momentum vs Nifty, Rs 2 lakh from Jan 2014 (log scale)")
    pd.set_option("display.width", 250)
    fmt = lambda t: t.map(lambda v: f"{v:.3f}" if isinstance(v, float) else v)
    for nm, t in [("LONG", long_tbl), ("ETF", etf_tbl), ("VS STOCKS", cmp_tbl), ("SENS", sens_tbl)]:
        print(f"\n=== {nm}\n", fmt(t).to_string())
    print("\n", yearly.round(3).to_string(), "\n", yearly_cmp.round(3).to_string())
    print("\nsplit fixes", fixes, "\n", sig_df.to_string())


def chart(curves, names, path, title):
    fig, ax = plt.subplots(2, 1, figsize=(12, 8), sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    for n in names:
        s = curves[n]
        ax[0].plot(s.index, s / 1e5, label=f"{n}: Rs {s.iloc[-1] / 1e5:.1f} L", lw=1.6 if "DM" in n else 1.1)
        ax[1].plot(s.index, (s / s.cummax() - 1) * 100, lw=1)
    ax[0].set_yscale("log"); ax[0].set_ylabel("Value (Rs lakh)"); ax[0].legend(fontsize=8); ax[0].set_title(title)
    ax[1].set_ylabel("Fall from peak %"); ax[0].grid(alpha=.3); ax[1].grid(alpha=.3)
    fig.tight_layout(); fig.savefig(path, dpi=130); plt.close(fig)


README = [
    "Dual Momentum (Gary Antonacci) backtest for an Indian investor. Education only, not advice.",
    "Each month-end: pick the risky asset with the best 12-month return; hold it only if that return beats",
    "a liquid fund over the same 12 months, else hold the liquid fund. Trade at the next day's close.",
    "Costs: 0.10% per buy and per sell (ETF spread, stamp duty, exchange fees; Zerodha delivery brokerage is 0).",
    "Liquid fund = Indian 91-day T-bill yield by year (approx., RBI) minus 0.2% fee.",
    "Index sheets: Nifty 500, S&P 500 x USD/INR, gold x USD/INR, plus a typical dividend yield (prices only otherwise).",
    "ETF sheet: real NSE ETFs (NIFTYBEES, JUNIORBEES, MON100, GOLDBEES), prices from Yahoo incl. dividends.",
    "Tax rows: Indian capital gains rules from Jul 2024, 30% slab assumed, paid each year from the portfolio.",
    "Sharpe uses a 6.5% cash rate. Past results do not promise future results.",
]

if __name__ == "__main__":
    run_all(Path(sys.argv[1]), "--skip-stocks" in sys.argv)
