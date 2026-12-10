"""Ticker renames. NSE lets a company change its symbol (e.g. MOTHERSUMI -> MOTHERSON).
To follow one company through time we map every (symbol, date) to its LATEST symbol,
called the canonical symbol. Source: archives.nseindia.com/content/equities/symbolchange.csv"""
import pandas as pd


def load_changes(path):
    s = pd.read_csv(path, encoding="latin1")
    s.columns = [c.strip() for c in s.columns]
    s = pd.DataFrame({"old": s["OLD SYMBOL"].astype(str).str.strip(),
                      "new": s["NEW SYMBOL"].astype(str).str.strip(),
                      "date": pd.to_datetime(s["EFFECTIVE DATE"].astype(str).str.strip(), format="%d-%b-%Y")})
    return s.sort_values("date").reset_index(drop=True)


class SymbolMap:
    """canonical(sym, date): the symbol this company uses today.

    A rename with effective date E applies to rows dated before E. We follow the chain
    old -> new -> newer, each step only if it happened after the previous one, so a symbol
    later re-used by a different company is not mixed up with the old one."""

    def __init__(self, changes: pd.DataFrame):
        self.by_old = {}
        for r in changes.itertuples():
            self.by_old.setdefault(r.old, []).append((r.date, r.new))
        self._cache = {}

    def canonical(self, sym, date):
        date = pd.Timestamp(date)
        key = (sym, date)
        if key in self._cache:
            return self._cache[key]
        cur, t = sym, date
        for _ in range(20):                       # guard against loops
            nxt = [(d, n) for d, n in self.by_old.get(cur, []) if d > t]
            if not nxt:
                break
            d, n = min(nxt)
            cur, t = n, d - pd.Timedelta(days=1)  # after the rename the new symbol is valid from d
        self._cache[key] = cur
        return cur


def renames_from_isin(long_df: pd.DataFrame, known: pd.DataFrame = None, max_gap_days=30) -> pd.DataFrame:
    """NSE's symbolchange.csv misses some renames (e.g. PHILIPCARB -> PCBL in 2022).
    The ISIN (the share's ID number) keeps its company part when only the ticker changes, so:
    same company code (first 9 characters of the ISIN, e.g. INE172A01), the old symbol stops
    trading, the new symbol starts within 30 days, and the new symbol's first 'previous close'
    equals the old symbol's last close (within 2%) or the full ISIN is identical -> a rename."""
    d = long_df[["date", "symbol", "isin", "close", "prevclose"]].copy()
    d["co"] = d["isin"].str[:9]
    g0 = d.sort_values("date").groupby(["co", "symbol"])
    span = g0.agg(first=("date", "min"), last=("date", "max"), isin_first=("isin", "first"), isin_last=("isin", "last"),
                  first_prev=("prevclose", "first"), last_close=("close", "last")).reset_index().sort_values(["co", "first"])
    rows = []
    for co, g in span.groupby("co"):
        if len(g) < 2:
            continue
        g = g.reset_index(drop=True)
        for a, b in zip(g.index[:-1], g.index[1:]):
            gap = (g.at[b, "first"] - g.at[a, "last"]).days
            same_isin = g.at[a, "isin_last"] == g.at[b, "isin_first"]
            cont = abs(g.at[b, "first_prev"] / g.at[a, "last_close"] - 1) < 0.02
            if 0 < gap <= max_gap_days and (same_isin or cont):
                rows.append((g.at[a, "symbol"], g.at[b, "symbol"], g.at[b, "first"]))
    out = pd.DataFrame(rows, columns=["old", "new", "date"])
    if known is not None and len(out):
        k = set(zip(known.old, known.new))
        out = out[[(o, n) not in k for o, n in zip(out.old, out.new)]]
    return out.reset_index(drop=True)
