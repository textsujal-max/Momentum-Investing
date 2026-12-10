"""Step 2: run OLD (biased) and NEW (fixed) side by side, plus the steps in between.

Run:  python backtest/survivorship/compare.py CACHE_DIR OLD_YAHOO_DIR OUT_DIR
"""
import os, sys, json
import numpy as np, pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "backtest", "v2_2lakh"))
import engine as OLD                                   # the original engine, unchanged
from pitbt import engine as NEW, universe
from pitbt.delisting import LAST

C, Y, OUTD = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(OUTD, exist_ok=True)
START = "2014-01-01"

# ------------------------------------------------------------------ OLD exactly as before
eq = pd.read_csv(f"{Y}/equity_l.csv"); eq.columns = [c.strip() for c in eq.columns]
flag_today = set(eq.loc[eq["SERIES"].str.strip().isin(["BE", "BZ"]), "SYMBOL"])
n500_today = pd.read_csv(f"{Y}/n500.csv")["Symbol"].tolist()
Dold = OLD.Data(Y, n500_today, flag_today)
old = OLD.run(Dold, start=START, log_trades=True)
nifty = Dold.nifty; n500 = Dold.n500

# ------------------------------------------------------------------ NSE bhavcopy data
P = {k: pd.read_pickle(f"{C}/p_{k}.pkl") for k in ["adj", "close", "series", "value"]}
stops = pd.read_csv(f"{ROOT}/data/stocks_that_stopped_trading.csv", parse_dates=["last_trade", "exit_day"])
pit = pd.read_csv(f"{ROOT}/data/universe/nifty500_point_in_time.csv", parse_dates=["date"])
pit_sets = {d: frozenset(g.symbol) for d, g in pit.groupby("date")}
pit_dates = pd.DatetimeIndex(sorted(pit_sets))

def pit_members(t):
    i = pit_dates.searchsorted(t, side="right") - 1
    return pit_sets[pit_dates[i]]

started = P["close"].notna().cummax()
tv_med = P["value"].fillna(0).where(started).rolling(126, min_periods=100).median()
alive_today = set(P["close"].columns[P["close"].iloc[-11:].notna().any()])        # still trading now
tv_surv = tv_med[[c for c in tv_med.columns if c in alive_today]]

def top500_all(t):            # every stock that traded, including ones that later delisted
    return universe.top_by_traded_value(tv_med.loc[t])

def top500_survivors(t):      # OLD idea: only stocks still listed today
    return universe.top_by_traded_value(tv_surv.loc[t])

no_stops = stops.iloc[0:0]
variants = {
    "S1 OLD method on NSE data (today's survivors, today's BE/BZ list)":
        dict(members=top500_survivors, stops=no_stops, series_filter=False, exclude=flag_today),
    "S2 + stocks that later delisted, with the delisting rule":
        dict(members=top500_all, stops=stops, series_filter=False, exclude=flag_today),
    "S3 + BE/BZ filter as of each date (not today's list)":
        dict(members=top500_all, stops=stops, series_filter=True, exclude=()),
    "NEW: real Nifty 500 on each date + all fixes":
        dict(members=pit_members, stops=stops, series_filter=True, exclude=()),
}
res, navs, extra = {}, {}, {}

def summarize(name, r):
    st = NEW.stats(r["nav"])
    st.update(Turnover_pa=r["turnover"], Costs_Rs=r["costs"], Tax_Rs=r["taxes"])
    ev = r.get("events")
    st["Delisting_events"] = 0 if ev is None or len(ev) == 0 else len(ev)
    st["Delisted_to_zero"] = 0 if ev is None or len(ev) == 0 else int((ev.treatment != LAST).sum())
    res[name] = st; navs[name] = r["nav"]; extra[name] = r
    print(f"{name}: CAGR {st['CAGR']:.1%} DD {st['MaxDD']:.1%} Sharpe {st['Sharpe']:.2f} events {st['Delisting_events']}", flush=True)

summarize("OLD as reported (Yahoo, today's listed stocks)", dict(old, events=None))
for name, kw in variants.items():
    D = NEW.PITData(P["adj"], P["close"], P["series"], P["value"], nifty=nifty, **kw)
    summarize(name, NEW.run(D, start=START))

# trend-rule versions, OLD vs NEW, because Sujal compares them
D_new = NEW.PITData(P["adj"], P["close"], P["series"], P["value"], nifty=nifty, **variants["NEW: real Nifty 500 on each date + all fixes"])
for tr in ["half_cash", "full_cash"]:
    o = OLD.run(Dold, start=START, trend=tr); summarize(f"OLD, {tr.replace('_', ' ')} in downtrend", dict(o, events=None))
    summarize(f"NEW, {tr.replace('_', ' ')} in downtrend", NEW.run(D_new, start=START, trend=tr))

summarize("NEW before costs and tax (to compare with indices)", NEW.run(D_new, start=START, cost=False, tax=False))
summarize("NEW, index-like: 50 stocks, twice a year, before costs and tax",
          NEW.run(D_new, start=START, topn=50, freq="semiannual", buffer=1.0, cost=False, tax=False))
summarize("OLD before costs and tax", dict(OLD.run(Dold, start=START, cost=False, tax=False), events=None))

idx = navs["NEW: real Nifty 500 on each date + all fixes"].index
for nm, ser in [("Nifty 50 index (price)", nifty), ("Nifty 500 index (price)", n500)]:
    s = ser.reindex(idx).ffill(); s = s / s.iloc[0] * NEW.CAPITAL; navs[nm] = s
    st = NEW.stats(s); st.update(Turnover_pa=0, Costs_Rs=0, Tax_Rs=0, Delisting_events=0, Delisted_to_zero=0); res[nm] = st

tbl = pd.DataFrame(res).T
tbl.to_csv(f"{OUTD}/summary.csv")
def yearly(v):
    y = v.groupby(v.index.year).last(); r = y.pct_change(); r.iloc[0] = y.iloc[0] / v.iloc[0] - 1; return r
yr = pd.DataFrame({k: yearly(v) for k, v in navs.items()})
yr.to_csv(f"{OUTD}/yearly.csv")
ev = extra["NEW: real Nifty 500 on each date + all fixes"]["events"]
ev.to_csv(f"{OUTD}/delisting_events_hit_NEW.csv", index=False)
for k in variants:
    e = extra[k]["events"]
    if len(e): e.assign(variant=k).to_csv(f"{OUTD}/delisting_events_{k.split()[0]}.csv", index=False)
pd.DataFrame(extra["NEW: real Nifty 500 on each date + all fixes"]["trades"],
             columns=["date", "side", "stock", "shares", "price", "gain"]).to_csv(f"{OUTD}/trades_NEW.csv", index=False)
pd.DataFrame(old["trades"] if old["trades"] else [], columns=["date", "side", "stock", "shares", "price", "gain"]).to_csv(f"{OUTD}/trades_OLD.csv", index=False)
pd.DataFrame({k: v.resample("ME").last() for k, v in navs.items()}).round(0).to_csv(f"{OUTD}/monthly_value.csv")
pd.to_pickle(navs, f"{C}/navs.pkl")
# ------------------------------------------------------------------ sanity check vs NSE momentum indices
b = pd.read_csv(f"{ROOT}/data/benchmarks/nifty_momentum_tri_yearly.csv").set_index("year")
cmp_ = pd.DataFrame({
    "NEW before costs/tax": yr["NEW before costs and tax (to compare with indices)"],
    "NEW after costs/tax": yr["NEW: real Nifty 500 on each date + all fixes"],
    "NEW index-like (50 stocks, 2x/yr, gross)": yr["NEW, index-like: 50 stocks, twice a year, before costs and tax"],
    "OLD after costs/tax": yr["OLD as reported (Yahoo, today's listed stocks)"],
    "Nifty500 Momentum 50 TRI": b["Nifty500 Momentum 50 TRI"],
    "Nifty200 Momentum 30 TRI": b["Nifty200 Momentum 30 TRI"]})
cmp_["Gap NEW gross vs N500 Mom50"] = cmp_["NEW before costs/tax"] - cmp_["Nifty500 Momentum 50 TRI"]
yrs_ = (idx[-1] - idx[0]).days / 365.25
cagr = lambda col: (1 + cmp_[col]).prod() ** (1 / yrs_) - 1
cmp_.loc["CAGR 2014-2026"] = [cagr(c) for c in cmp_.columns[:6]] + [cagr("NEW before costs/tax") - cagr("Nifty500 Momentum 50 TRI")]
cmp_.to_csv(f"{OUTD}/vs_momentum_indices.csv")
print(tbl.round(3).to_string()); print(yr.round(3).to_string()); print(cmp_.round(3).to_string())
