"""Multi-strategy comparison for the dashboard: 5 strategies + 1 blend vs Nifty 50 / Nifty 500.

Run (after backtest/survivorship/build_data.py has filled CACHE_DIR):
    python research/dashboard/build.py CACHE_DIR OUT_DIR

Strategies (all start with Rs 2 lakh on the first trading day of 2014):
  A  Stock momentum: point-in-time Nifty 500, 15 stocks, monthly (the PR #4 engine)
  B  A + trend filter: hold only half when Nifty 50 is below its 200-day average
  C  Momentum + low volatility: 30 stocks ranked on both, monthly
  D  ETF dual momentum: NIFTYBEES / MON100 / GOLDBEES, best 2 of 3 on 12 months, else liquid fund
  E  Adaptive asset allocation: 6 ETFs, best 3 on 6 months, inverse-volatility weights, else liquid fund
  F  Core-satellite blend: 50% B + 50% E, reset to 50/50 every month
Main numbers are after costs and before personal tax (how funds report). A second run of each
strategy pays Indian capital-gains tax so the tax drag is shown separately.
Education and research only.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from pitbt import engine as PE                      # noqa: E402
from mlab import dual_momentum as DM, aaa, data as MD   # noqa: E402

C = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / ".cache")
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else ROOT / "results" / "dashboard")
OUT.mkdir(parents=True, exist_ok=True)
START = "2014-01-01"
CAP = 200000.0
QUICK = "--quick" in sys.argv          # skip the sensitivity grid

# --------------------------------------------------------------------------- market data (Yahoo)
DIV = {"^NSEI": 0.013, "^CRSLDX": 0.013, "^NSEMDCP50": 0.009}   # dividend yield added to price indices


def yahoo():
    f = C / "dash_yahoo.pkl"
    if f.exists():
        return pd.read_pickle(f)
    import yfinance as yf
    t = ["^NSEI", "^CRSLDX", "^NSEMDCP50", "NIFTYBEES.NS", "JUNIORBEES.NS", "BANKBEES.NS",
         "MON100.NS", "GOLDBEES.NS"]
    d = yf.download(t, start="2011-01-01", auto_adjust=True, progress=False)["Close"]
    d.index = pd.to_datetime(d.index).tz_localize(None)
    d.to_pickle(f)
    return d


def with_div(s, y):
    s = s.dropna()
    days = np.r_[0, np.diff(s.index.values).astype("timedelta64[D]").astype(float)]
    return s * np.cumprod((1 + y) ** (days / 365.0))


raw = yahoo()
raw.index = pd.DatetimeIndex(raw.index).as_unit("ns").normalize()
ind_days = raw["^NSEI"].dropna().index
y = raw.reindex(ind_days).ffill()
etf = y[["NIFTYBEES.NS", "JUNIORBEES.NS", "BANKBEES.NS", "MON100.NS", "GOLDBEES.NS"]].rename(columns=lambda c: c[:-3])
etf, split_fixes = MD.repair_splits(etf)
# Midcap ETFs only exist from 2019: use the Nifty Midcap 50 index + dividends - 0.2% fee as a stand-in
etf["MIDCAP(index)"] = with_div(y["^NSEMDCP50"], DIV["^NSEMDCP50"] - 0.002)
etf = etf.ffill()
etf[DM.SAFE] = DM.cash_index(etf.index)
bench = pd.DataFrame({
    "Nifty 50 TRI (approx)": with_div(y["^NSEI"], DIV["^NSEI"]),
    "Nifty 500 TRI (approx)": with_div(y["^CRSLDX"], DIV["^CRSLDX"]),
})
nifty50 = y["^NSEI"]

# --------------------------------------------------------------------------- stock data (NSE bhavcopy)
P = {k: pd.read_pickle(C / f"p_{k}.pkl") for k in ["adj", "close", "series", "value"]}
for k in P:      # one time resolution everywhere, or reindexing between tables silently gives NaN
    P[k].index = pd.DatetimeIndex(P[k].index).as_unit("ns")
stops = pd.read_csv(ROOT / "data/stocks_that_stopped_trading.csv", parse_dates=["last_trade", "exit_day"])
pit = pd.read_csv(ROOT / "data/universe/nifty500_point_in_time.csv", parse_dates=["date"])
pit_sets = {d: frozenset(g.symbol) for d, g in pit.groupby("date")}
pit_dates = pd.DatetimeIndex(sorted(pit_sets))


def members(t):
    return pit_sets[pit_dates[pit_dates.searchsorted(t, side="right") - 1]]


class LowVolMomentum(PE.PITData):
    """Score = average of (momentum score rank) and (low 1-year volatility rank)."""

    def scores(self, t, uni):
        mom = super().scores(t, uni)
        if mom.empty:
            return mom
        i = self.adj.index.get_loc(t)
        vol = self.vol.iloc[i][mom.index]
        s = (mom.rank(pct=True) + (-vol).rank(pct=True)) / 2
        return s.sort_index().sort_values(ascending=False, kind="mergesort")


class PureLowVol(PE.PITData):
    """Factor sleeve: the 30 calmest stocks (lowest 1-year volatility), no momentum filter."""

    def scores(self, t, uni):
        i = self.adj.index.get_loc(t)
        if i < 260 or len(uni) == 0:
            return pd.Series(dtype=float)
        ok = self.close_sig.iloc[i][uni].notna() & (self.raw.iloc[i][uni] > 20) & self.traded.iloc[i][uni]
        vol = self.vol.iloc[i][uni]
        s = (-vol).rank(pct=True)[ok & vol.notna()]
        return s.sort_index().sort_values(ascending=False, kind="mergesort")


kw = dict(members=members, stops=stops, nifty=nifty50)
D_mom = PE.PITData(P["adj"], P["close"], P["series"], P["value"], **kw)
D_lv = LowVolMomentum(P["adj"], P["close"], P["series"], P["value"], **kw)
D_plv = PureLowVol(P["adj"], P["close"], P["series"], P["value"], **kw)


def equal_weight_n500():
    """Every point-in-time Nifty 500 member, equal weight, reset daily, before costs.
    A member that goes bust (zero treatment) books -100% on its exit day."""
    adj = P["adj"].loc["2012-12-01":]
    r = adj.ffill().pct_change(fill_method=None).where(adj.notna()).clip(-0.5, 1.0)
    zero = stops[stops.treatment == "zero (-100%)"]
    for z in zero.itertuples():
        if z.symbol in r.columns and pd.Timestamp(z.exit_day) in r.index:
            r.at[pd.Timestamp(z.exit_day), z.symbol] = -1.0
    out = []
    for t in r.index:
        m = [c for c in members(t - pd.Timedelta(days=1)) if c in r.columns]
        v = r.loc[t, m].dropna()
        out.append(v.mean() if len(v) else 0.0)
    return pd.Series(np.cumprod(1 + np.array(out)), r.index)


def run_stock(D, tax, **k):
    r = PE.run(D, start=START, tax=tax, **k)
    return r["nav"], dict(turnover=r["turnover"], costs=r["costs"], taxes=r["taxes"],
                         delist_events=len(r["events"]))


def run_etf(kind, tax):
    tax_class = {"NIFTYBEES": "equity", "JUNIORBEES": "equity", "BANKBEES": "equity", "MIDCAP(index)": "equity",
                 "MON100": "other", "GOLDBEES": "other"}
    if kind == "DM":
        risky = ["NIFTYBEES", "MON100", "GOLDBEES"]
        cfg = DM.DMConfig(risky=risky, lookbacks=(12,), top_k=2, tax=tax, tax_class=tax_class)
        r = DM.backtest(etf[risky + [DM.SAFE]], cfg, start="2013-12-31", capital=CAP)
    else:
        risky = ["NIFTYBEES", "JUNIORBEES", "MIDCAP(index)", "BANKBEES", "MON100", "GOLDBEES"]
        cfg = aaa.AAAConfig(risky=risky, top_k=3, mom_months=6, vol_days=60, tax=tax, tax_class=tax_class)
        r = aaa.backtest(etf[risky + [DM.SAFE]], cfg, start="2013-12-31", capital=CAP)
    nav = r.equity.loc[START:]
    trades_pa = DM.switches_per_year(r.log)
    return nav, dict(costs=r.costs_paid, taxes=r.taxes_paid, switches_pa=trades_pa), r.log


def run_factor_rotation(sleeves, tax):
    """AAA on factor sleeves: momentum 30, low-vol 30, equal-weight Nifty 500, US tech, gold, cash.
    Best 2 on 6 months that beat cash, inverse-volatility weights. Switching a 30-stock basket
    costs more than an ETF, so 0.25% per side is charged on top of each sleeve's own costs."""
    px = pd.DataFrame(sleeves).join(etf[["MON100", "GOLDBEES"]], how="left").ffill()
    px[DM.SAFE] = DM.cash_index(px.index)
    risky = list(sleeves) + ["MON100", "GOLDBEES"]
    tc = {k: "equity" for k in sleeves}; tc.update(MON100="other", GOLDBEES="other")
    cfg = aaa.AAAConfig(risky=risky, top_k=2, mom_months=6, vol_days=60, cost_per_side=0.0025,
                        tax=tax, tax_class=tc)
    r = aaa.backtest(px.loc["2013-01-01":], cfg, start="2013-12-31", capital=CAP)
    return r.equity.loc[START:], dict(costs=r.costs_paid, taxes=r.taxes_paid,
                                      switches_pa=DM.switches_per_year(r.log)), r.log


# factor sleeves (before personal tax, after their own trading costs), start 2013 so 6-month
# momentum is ready by Jan 2014
SLV_START = "2013-01-01"
sleeves = {
    "Momentum 30": PE.run(D_mom, start=SLV_START, topn=30, buffer=1.5, tax=False)["nav"],
    "Low-vol 30": PE.run(D_plv, start=SLV_START, topn=30, buffer=1.5, tax=False)["nav"],
    "Equal-weight N500": equal_weight_n500().loc[SLV_START:],
}
print("sleeves ready", flush=True)

NAMES = {
    "A": "A. Stock momentum (15 stocks)",
    "B": "B. Momentum + trend filter",
    "C": "C. Momentum + low volatility (30)",
    "D": "D. ETF dual momentum",
    "E": "E. Adaptive asset allocation",
    "F": "F. Factor rotation (AAA on factors)",
    "G": "G. Core-satellite 50% B + 50% E",
}
navs, navs_tax, info, logs = {}, {}, {}, {}
for tax in (False, True):
    tgt = navs_tax if tax else navs
    tgt["A"], i1 = run_stock(D_mom, tax)
    tgt["B"], i2 = run_stock(D_mom, tax, trend="half_cash")
    tgt["C"], i3 = run_stock(D_lv, tax, topn=30, buffer=1.5)
    tgt["D"], i4, logs["D"] = run_etf("DM", tax)
    tgt["E"], i5, logs["E"] = run_etf("AAA", tax)
    tgt["F"], i6, logs["F"] = run_factor_rotation(sleeves, tax)
    if not tax:
        info.update(A=i1, B=i2, C=i3, D=i4, E=i5, F=i6)
    else:
        for k, ii in zip("ABCDEF", [i1, i2, i3, i4, i5, i6]):
            info[k]["taxes_when_taxed"] = ii["taxes"]
    print("ran", "with tax" if tax else "pre-tax", flush=True)

days = navs["A"].index
for d in (navs, navs_tax):
    for k in list(d):
        d[k] = d[k].reindex(days, method="ffill").fillna(CAP)   # D/E start one day later
    rb = (d["B"].pct_change().fillna(0), d["E"].pct_change().fillna(0))
    # 50/50 blend, reset to 50/50 on each month's first trading day (sleeve switch costs ignored: tiny)
    month = days.to_period("M")
    w_b = []
    vb = ve = 0.5
    out = []
    for i, t in enumerate(days):
        if i > 0 and month[i] != month[i - 1]:
            tot = vb + ve; vb = ve = tot / 2
        vb *= 1 + rb[0].iloc[i]; ve *= 1 + rb[1].iloc[i]
        out.append(vb + ve)
    d["G"] = pd.Series(out, days) * CAP
info["G"] = dict(note="50% B + 50% E, monthly reset")
for b in bench:
    s = bench[b].dropna().reindex(days, method="ffill"); navs[b] = s / s.iloc[0] * CAP
# reference assets (single ETFs / sleeves), shown for context, not strategies
REF = {"GOLDBEES (gold ETF)": etf["GOLDBEES"], "MON100 (Nasdaq 100 ETF)": etf["MON100"],
       "Momentum 30 sleeve": sleeves["Momentum 30"], "Low-vol 30 sleeve": sleeves["Low-vol 30"],
       "Equal-weight Nifty 500": sleeves["Equal-weight N500"]}
for nm, ser in REF.items():
    s_ = ser.dropna().reindex(days, method="ffill"); navs[nm] = s_ / s_.iloc[0] * CAP

# real ETF cross-check: NIFTYBEES (actual fund, dividends included, after fees)
nb = etf["NIFTYBEES"].dropna().reindex(days, method="ffill"); nb = nb / nb.iloc[0] * CAP
cash = etf[DM.SAFE].reindex(days, method="ffill")

# --------------------------------------------------------------------------- metrics
BM = "Nifty 500 TRI (approx)"
keys = list(NAMES) + list(bench.columns) + list(REF)
label = {**NAMES, **{b: b for b in bench}, **{r: r for r in REF}}
M = {k: navs[k].resample("ME").last() for k in keys}
mret = pd.DataFrame({k: v.pct_change() for k, v in M.items()}).iloc[1:]
first_m = pd.DataFrame({k: [M[k].iloc[0] / CAP - 1] for k in keys}, index=[M[keys[0]].index[0]])
mret = pd.concat([first_m, mret])
cash_m = cash.resample("ME").last().pct_change().reindex(mret.index).fillna(cash.resample("ME").last().iloc[0] / cash.iloc[0] - 1)


def metrics(k):
    nav = navs[k]
    yrs = (nav.index[-1] - nav.index[0]).days / 365.25
    cagr = (nav.iloc[-1] / nav.iloc[0]) ** (1 / yrs) - 1
    r = mret[k]; ex = r - cash_m
    vol = r.std() * np.sqrt(12)
    sharpe = ex.mean() * 12 / vol
    dd_dev = np.sqrt((np.minimum(ex, 0) ** 2).mean()) * np.sqrt(12)
    sortino = ex.mean() * 12 / dd_dev
    dd = nav / nav.cummax() - 1
    mdd = dd.min()
    # longest time under water (calendar days)
    under = dd < -1e-9; longest = cur = 0; start = None
    for t, u in under.items():
        if u and start is None: start = t
        if not u and start is not None:
            longest = max(longest, (t - start).days); start = None
    if start is not None: longest = max(longest, (nav.index[-1] - start).days)
    b = mret[BM]; bex = b - cash_m
    beta = np.cov(ex, bex)[0, 1] / bex.var()
    alpha = (ex.mean() - beta * bex.mean()) * 12
    te = (r - b).std() * np.sqrt(12)
    ir = (r - b).mean() * 12 / te if te > 0 else np.nan
    up, dn = b > 0, b < 0
    upcap = ((1 + r[up]).prod() ** (12 / up.sum()) - 1) / ((1 + b[up]).prod() ** (12 / up.sum()) - 1)
    dncap = ((1 + r[dn]).prod() ** (12 / dn.sum()) - 1) / ((1 + b[dn]).prod() ** (12 / dn.sum()) - 1)
    # probabilistic Sharpe ratio (Bailey & Lopez de Prado): chance the true Sharpe is > 0
    from scipy.stats import norm, skew, kurtosis
    sr_m = ex.mean() / ex.std(); n = len(ex)
    psr = norm.cdf(sr_m * np.sqrt(n - 1) / np.sqrt(1 - skew(ex) * sr_m + (kurtosis(ex, fisher=False) - 1) / 4 * sr_m ** 2))
    yr = nav.groupby(nav.index.year).last(); yr_r = yr.pct_change(); yr_r.iloc[0] = yr.iloc[0] / CAP - 1
    roll36 = (1 + r).rolling(36).apply(np.prod, raw=True) ** (12 / 36) - 1
    dr = nav.pct_change().dropna()
    var95 = float(np.percentile(dr, 5))                      # 1 day in 20 is worse than this
    cvar95 = float(dr[dr <= var95].mean())
    roll = {}
    for yrs_ in (3, 5, 7):
        n_ = 12 * yrs_
        rr = ((1 + r).rolling(n_).apply(np.prod, raw=True) ** (1 / yrs_) - 1).dropna()
        roll[yrs_] = rr
    # Newey-West t-stat of monthly return over the benchmark (overlap-free, autocorrelation-robust)
    diff = (r - b).values; nmo = len(diff); mu = diff.mean(); e = diff - mu; L = 6
    s2 = (e @ e) / nmo + 2 * sum((1 - l / (L + 1)) * (e[l:] @ e[:-l]) / nmo for l in range(1, L + 1))
    t_nw = mu / np.sqrt(s2 / nmo) if s2 > 0 else np.nan
    out = dict(CAGR=cagr, Volatility=vol, Sharpe=sharpe, Sortino=sortino, MaxDD=mdd,
               Calmar=cagr / abs(mdd) if mdd < 0 else np.nan, LongestUnderwaterDays=longest,
               Beta=beta, Alpha=alpha, TrackingError=te, InfoRatio=ir, UpCapture=upcap, DownCapture=dncap,
               BestMonth=r.max(), WorstMonth=r.min(), PctPositiveMonths=(r > 0).mean(),
               BestYear=yr_r.max(), WorstYear=yr_r.min(), PctYearsBeatBM=np.nan,
               Worst3yCAGR=roll36.min(), PSR=psr, FinalValue=nav.iloc[-1], Skew=float(skew(r)),
               VaR95=var95, CVaR95=cvar95, CurrentDD=float(dd.iloc[-1]),
               Roll3Avg=roll[3].mean(), Roll5Avg=roll[5].mean(), Roll7Avg=roll[7].mean(),
               Roll3Min=roll[3].min(), Roll5Min=roll[5].min(), Roll7Min=roll[7].min(),
               Pct3yBeatBM=np.nan, ExcessVsBM=(r - b).mean() * 12, TstatVsBM=t_nw)
    if k != BM:
        b3 = ((1 + b).rolling(36).apply(np.prod, raw=True) ** (1 / 3) - 1).dropna()
        out["Pct3yBeatBM"] = float((roll[3] > b3.reindex(roll[3].index)).mean())
    ROLLDIST[k] = {str(y_): [float(x) for x in np.percentile(v, [0, 25, 50, 75, 100])] + [float(v.mean())] for y_, v in roll.items()}
    if k != BM:
        bmy = navs[BM].groupby(navs[BM].index.year).last(); bmy_r = bmy.pct_change(); bmy_r.iloc[0] = bmy.iloc[0] / CAP - 1
        out["PctYearsBeatBM"] = float((yr_r > bmy_r).mean())
    return out, yr_r


pd.to_pickle((navs, navs_tax, logs, sleeves), C / "dash_navs.pkl")
print({k: int(navs[k].notna().sum()) for k in keys}, flush=True)
summary, yearly, ROLLDIST = {}, {}, {}
for k in keys:
    summary[k], yearly[k] = metrics(k)
summary_df = pd.DataFrame(summary).T
yearly_df = pd.DataFrame(yearly)

# tax drag
tax_rows = {}
for k in list(NAMES):
    n0, n1 = navs[k], navs_tax[k]
    yrs = (n0.index[-1] - n0.index[0]).days / 365.25
    c0 = (n0.iloc[-1] / n0.iloc[0]) ** (1 / yrs) - 1; c1 = (n1.iloc[-1] / n1.iloc[0]) ** (1 / yrs) - 1
    tax_rows[k] = dict(pre_tax=c0, after_tax=c1, drag=c0 - c1, final_after_tax=n1.iloc[-1])
# benchmark held 13 years pays only LTCG at the end on gains above Rs 1.25 lakh
for b in bench:
    n0 = navs[b]; g = n0.iloc[-1] - CAP; after = n0.iloc[-1] - 0.125 * max(0, g - 125000)
    yrs = (n0.index[-1] - n0.index[0]).days / 365.25
    tax_rows[b] = dict(pre_tax=(n0.iloc[-1] / CAP) ** (1 / yrs) - 1, after_tax=(after / CAP) ** (1 / yrs) - 1,
                       final_after_tax=after)
    tax_rows[b]["drag"] = tax_rows[b]["pre_tax"] - tax_rows[b]["after_tax"]
tax_df = pd.DataFrame(tax_rows).T

# correlations (monthly)
corr = mret[keys].corr()

# regimes, decided at each month-end from Nifty 500 vs its 200-day average (known in advance)
n500 = y["^CRSLDX"].dropna().reindex(days, method="ffill")
full = y["^CRSLDX"].dropna()
dma = full.rolling(200).mean(); slope = dma - dma.shift(21)
st = pd.Series(np.where((full > dma) & (slope > 0), "Bull", np.where((full < dma) & (slope < 0), "Bear", "Sideways")), full.index)
reg_at_me = st.resample("ME").last()
reg_next = reg_at_me.shift(1).reindex(mret.index)        # regime known at the start of each month
reg_next.iloc[0] = reg_at_me.loc[:"2013-12-31"].iloc[-1]
regime = {}
for g in ["Bull", "Sideways", "Bear"]:
    m = reg_next == g
    regime[g] = {k: dict(months=int(m.sum()), ann_return=float((1 + mret.loc[m, k]).prod() ** (12 / m.sum()) - 1),
                         hit=float((mret.loc[m, k] > 0).mean()),
                         vs_bm=float((mret.loc[m, k] > mret.loc[m, BM]).mean())) for k in keys}

# stress and rally episodes
EPIS = [
    ("2015-16 correction", "2015-03-03", "2016-02-29", "bear"),
    ("2017 small/midcap boom", "2016-12-26", "2018-01-24", "bull"),
    ("2018 midcap crash", "2018-01-24", "2018-10-26", "bear"),
    ("COVID crash", "2020-01-17", "2020-03-23", "bear"),
    ("COVID recovery", "2020-03-23", "2021-10-18", "bull"),
    ("2022 sideways/bear", "2021-10-18", "2023-03-28", "sideways"),
    ("2023-24 bull run", "2023-03-28", "2024-09-26", "bull"),
    ("2024-25 correction", "2024-09-26", "2025-03-03", "bear"),
    ("2025-26 recovery", "2025-03-03", str(days[-1].date()), "sideways"),
]
episodes = []
for nm, a, b, kind in EPIS:
    row = dict(name=nm, start=a, end=b, kind=kind)
    for k in keys:
        s = navs[k]; row[k] = float(s.asof(pd.Timestamp(b)) / s.asof(pd.Timestamp(a)) - 1)
    episodes.append(row)

# sub-period consistency (a simple out-of-sample style split)
def cagr_between(s, a, b):
    s = s.loc[a:b]; yrs = (s.index[-1] - s.index[0]).days / 365.25
    return float((s.iloc[-1] / s.iloc[0]) ** (1 / yrs) - 1)
periods = {"2014-2019": ("2014-01-01", "2019-12-31"), "2020-2026": ("2019-12-31", str(days[-1].date()))}
subp = {p: {k: cagr_between(navs[k], a, b) for k in keys} for p, (a, b) in periods.items()}

# sensitivity grid for the stock momentum engine (pre-tax, after costs)
grid = []
if not QUICK:
    for topn in (10, 15, 20, 30):
        for freq in ("monthly", "quarterly"):
            for trend in ("none", "half_cash"):
                r = PE.run(D_mom, start=START, topn=topn, freq=freq, trend=trend, tax=False)
                s = PE.stats(r["nav"])
                grid.append(dict(topn=topn, freq=freq, trend=trend, CAGR=s["CAGR"], MaxDD=s["MaxDD"],
                                 Sharpe=s["Sharpe"], Vol=s["Vol"], turnover=r["turnover"]))
                print("grid", topn, freq, trend, round(s["CAGR"], 3), flush=True)
    pd.DataFrame(grid).to_csv(OUT / "sensitivity_stock_momentum.csv", index=False)

# current holdings / signals
cur = {}
cur["D"] = logs["D"].iloc[-1]["holding"]
cur["E"] = logs["E"].iloc[-1]["holding"]
cur["F"] = logs["F"].iloc[-1]["holding"]
for k in ("D", "E", "F"):
    lg = logs[k]
    w_cols = [c for c in lg.columns if c.startswith("score_")]
    cur[k + "_scores"] = {c[6:]: float(lg.iloc[-1][c]) for c in w_cols if pd.notna(lg.iloc[-1][c])}
    cur[k + "_date"] = str(pd.Timestamp(lg.iloc[-1]["signal_date"]).date())

# --------------------------------------------------------------------------- write
summary_df.to_csv(OUT / "summary.csv"); yearly_df.to_csv(OUT / "yearly.csv"); corr.to_csv(OUT / "correlation.csv")
tax_df.to_csv(OUT / "tax_drag.csv"); mret.to_csv(OUT / "monthly_returns.csv")
pd.DataFrame(episodes).to_csv(OUT / "episodes.csv", index=False)
logs["E"].to_csv(OUT / "aaa_signals.csv", index=False); logs["D"].to_csv(OUT / "dual_momentum_signals.csv", index=False)

wk = pd.DataFrame({k: navs[k] for k in keys}).resample("W-FRI").last()
dd = wk / wk.cummax() - 1
roll12 = (1 + mret[keys]).rolling(12).apply(np.prod, raw=True) - 1
roll36 = (1 + mret[keys]).rolling(36).apply(np.prod, raw=True) ** (1 / 3) - 1
nbc = (nb.iloc[-1] / CAP) ** (365.25 / (days[-1] - days[0]).days) - 1


dvol = pd.DataFrame({k: navs[k].pct_change() for k in keys}).rolling(252).std() * np.sqrt(252)
vol1y = dvol.resample("W-FRI").last().dropna(how="all")
monthly_tbl = {k: {str(t.strftime("%Y-%m")): float(v) for t, v in mret[k].items()} for k in keys}


def segments(log, start_cut=START):
    """Turn a monthly signal log into holding periods per asset."""
    seg, open_ = [], {}
    rows = log[log.trade_date >= pd.Timestamp(start_cut)]
    end = str(days[-1].date())
    for r_ in rows.itertuples():
        now = set(r_.holding.split("+"))
        d0 = str(pd.Timestamp(r_.trade_date).date())
        for a in list(open_):
            if a not in now:
                seg.append(dict(asset=a, start=open_.pop(a), end=d0))
        for a in now:
            open_.setdefault(a, d0)
    for a, d0 in open_.items():
        seg.append(dict(asset=a, start=d0, end=end))
    return seg


timeline = {k: segments(logs[k]) for k in ("D", "E", "F")}


def clean(o):
    if isinstance(o, dict): return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)): return [clean(v) for v in o]
    if isinstance(o, (np.floating, float)): return None if not np.isfinite(o) else round(float(o), 6)
    if isinstance(o, (np.integer,)): return int(o)
    return o


js = dict(
    asof=str(days[-1].date()), start=str(days[0].date()), keys=keys, labels=label, benchmark=BM,
    summary=summary_df.to_dict(orient="index"), info=info, tax=tax_df.to_dict(orient="index"),
    yearly={str(i): r for i, r in yearly_df.to_dict(orient="index").items()},
    corr=corr.to_dict(orient="index"), regime=regime, episodes=episodes, subperiods=subp, grid=grid,
    weekly=dict(dates=[str(d.date()) for d in wk.index], **{k: wk[k].round(0).tolist() for k in keys}),
    drawdown=dict(dates=[str(d.date()) for d in dd.index], **{k: dd[k].round(4).tolist() for k in keys}),
    roll12=dict(dates=[str(d.date()) for d in roll12.index], **{k: roll12[k].round(4).tolist() for k in keys}),
    roll36=dict(dates=[str(d.date()) for d in roll36.index], **{k: roll36[k].round(4).tolist() for k in keys}),
    monthly_regime=[None if pd.isna(v) else v for v in reg_next.tolist()],
    current=cur, niftybees_cagr=nbc, split_fixes=split_fixes, rolldist=ROLLDIST,
    vol1y=dict(dates=[str(d.date()) for d in vol1y.index], **{k: vol1y[k].round(4).tolist() for k in keys}),
    monthly=monthly_tbl, timeline=timeline, strategies=list(NAMES), benchmarks=list(bench.columns), refs=list(REF),
)
(OUT / "data.json").write_text(json.dumps(clean(js)))
pd.set_option("display.width", 250)
print(summary_df[["CAGR", "Volatility", "Sharpe", "Sortino", "MaxDD", "Calmar", "Beta", "Alpha", "UpCapture", "DownCapture", "PSR"]].round(3))
print(tax_df.round(3)); print(corr.round(2)); print(pd.DataFrame(subp).round(3)); print("NIFTYBEES actual CAGR", round(nbc, 4))
