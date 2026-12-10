"""Step 1: build every input the bias-free backtest needs.

Run:  python backtest/survivorship/build_data.py  CACHE_DIR
CACHE_DIR holds the big downloads (about 1.5 GB, not in git). Small result tables go to
data/universe/ and data/ (in git) so you can inspect them in Excel.
"""
import os, re, sys, glob, subprocess
import numpy as np, pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from pitbt import bhavcopy, symbols, universe, delisting

C = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, ".cache")
OUT = os.path.join(ROOT, "data")
os.makedirs(f"{OUT}/universe", exist_ok=True)
START, END = "2012-09-01", pd.Timestamp.today().strftime("%Y-%m-%d")


def fetch(url, path):
    if not os.path.exists(path):
        import requests
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=60); r.raise_for_status()
        open(path, "wb").write(r.content)
    return path


# ---------------------------------------------------------------- 1. raw files
symchg = fetch("https://archives.nseindia.com/content/equities/symbolchange.csv", f"{C}/symbolchange.csv")
delisted = fetch("https://archives.nseindia.com/content/equities/delisted.csv", f"{C}/delisted.csv")
n500_now = fetch("https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv", f"{C}/n500_now.csv")
if "--skip-download" not in sys.argv:
    bhavcopy.download(f"{C}/bhav", START, END)

# ---------------------------------------------------------------- 2. price panels
known = symbols.load_changes(symchg)
if not os.path.exists(f"{C}/p_close.pkl"):
    raw = bhavcopy.load_raw(f"{C}/bhav")
    extra = symbols.renames_from_isin(raw, known)
    extra.to_csv(f"{OUT}/symbol_renames_found_by_isin.csv", index=False)
    sm = symbols.SymbolMap(pd.concat([known, extra]).sort_values("date"))
    df = bhavcopy.add_canonical(raw, sm)
    for col in ["open", "close", "prevclose", "value", "series"]:
        df.pivot(index="date", columns="csym", values=col).to_pickle(f"{C}/p_{col}.pkl")
P = {k: pd.read_pickle(f"{C}/p_{k}.pkl") for k in ["open", "close", "prevclose", "value", "series"]}
if not os.path.exists(f"{C}/p_adj.pkl"):
    f, calog = bhavcopy.corporate_action_factors(P["open"], P["close"], P["prevclose"])
    f.to_pickle(f"{C}/p_factor.pkl"); calog.to_csv(f"{OUT}/corporate_actions_log.csv", index=False)
    bhavcopy.adjusted_close(P["close"], f).to_pickle(f"{C}/p_adj.pkl")

extra = pd.read_csv(f"{OUT}/symbol_renames_found_by_isin.csv", parse_dates=["date"])
sm = symbols.SymbolMap(pd.concat([known, extra]).sort_values("date"))

# ---------------------------------------------------------------- 3. Nifty 500 history
# press releases: listing page -> pdf -> text -> parsed changes (parse step in parse_press_releases.py)
raw_changes = f"{OUT}/universe/nifty500_changes_parsed.csv"
ch = universe.load_changes(raw_changes, sm, f"{OUT}/universe/manual_fixes.csv")
now = pd.read_csv(n500_now)
current = {sm.canonical(s, pd.Timestamp.today()) for s in now["Symbol"].str.strip()}
snaps, issues = universe.rebuild(current, ch)
issues.to_csv(f"{OUT}/universe/rebuild_issues.csv", index=False)
U = universe.PITUniverse(snaps)

close = P["close"]
idx = close.index
mends = pd.Series(idx, index=idx).groupby(idx.to_period("M")).last()
mends = pd.DatetimeIndex(mends[mends >= "2013-01-01"].values)
started = close.notna().cummax()
tv_med = P["value"].fillna(0).where(started).rolling(126, min_periods=100).median()

# health check per month: how many members did not trade at all that month / never existed yet
rows = []
for d in mends:
    m = U.members(d)
    month = close.loc[d - pd.offsets.MonthBegin(1):d]
    missing = [s for s in m if s not in close.columns]
    notrade = [s for s in m if s in close.columns and month[s].notna().sum() == 0]
    rows.append(dict(date=d.date(), members=len(m), not_in_bhavcopy=len(missing), no_trade_this_month=len(notrade),
                     examples=" ".join(sorted(missing + notrade)[:8])))
health = pd.DataFrame(rows)
# a month is trusted if at least 490 members traded that month
health["trusted"] = (health.members - health.not_in_bhavcopy - health.no_trade_this_month) >= 490
health["source"] = np.where(health.trusted, "Nifty 500 rebuilt from NSE notices",
                            "FALLBACK: top 500 by traded value (all stocks incl. later delisted)")
health.to_csv(f"{OUT}/universe/monthly_health.csv", index=False)
trusted = dict(zip(pd.to_datetime(health.date), health.trusted))

def members_final(d):
    d = pd.Timestamp(d)
    me = mends[mends <= d]
    key = me[-1] if len(me) else d
    if trusted.get(key, True):
        return U.members(d)
    return universe.top_by_traded_value(tv_med.loc[d])

tab = universe.to_table(mends, members_final, lambda d: "nifty500" if trusted.get(d, True) else "fallback_top500_traded_value")
tab.to_csv(f"{OUT}/universe/nifty500_point_in_time.csv", index=False)
fb = universe.to_table(mends, lambda d: universe.top_by_traded_value(tv_med.loc[d]), lambda d: "top500_traded_value")
fb.to_csv(f"{C}/top500_traded_value_point_in_time.csv", index=False)
print(health.trusted.value_counts())

# ---------------------------------------------------------------- 4. delistings
stops = delisting.detect_stops(close, P["series"])
ov_path = f"{OUT}/delisting_overrides.csv"
ov = pd.read_csv(ov_path) if os.path.exists(ov_path) else None
stops = delisting.classify(stops, delisting.load_nse_delisted(delisted), ov)
ever = set(tab.symbol)
stops["was_in_universe"] = stops.symbol.isin(ever)
stops.to_csv(f"{OUT}/stocks_that_stopped_trading.csv", index=False)
print(stops[stops.was_in_universe].treatment.value_counts())
