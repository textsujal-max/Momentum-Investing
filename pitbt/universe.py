"""Nifty 500 as it was on each date (point-in-time universe).

How it is rebuilt
1. Start from today's official list (niftyindices.com ind_nifty500list.csv).
2. Walk BACK through every NSE Indices press release that changed the Nifty 500
   (semi-annual reviews plus one-off replacements for mergers, delistings, suspensions).
   Going back past a change means: put back the stocks that were excluded and take out the
   stocks that were included.
3. Every symbol is turned into its canonical (latest) symbol first, so a rename is not
   mistaken for an exclusion.

Fallback for months that cannot be trusted: top 500 by 6-month median traded value from ALL
company shares that traded that month in the bhavcopy, including ones delisted since.
"""
import re
import numpy as np
import pandas as pd

MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"


def parse_eff(s):
    return pd.to_datetime(re.sub(r",\s*", ", ", str(s)), format="%B %d, %Y")


def load_changes(raw_csv, symmap, fixes_csv=None):
    """raw_csv: rows (file, side IN/OUT, symbol, name, eff) parsed from the press releases.
    fixes_csv: hand-checked corrections (drop a whole release, or add a missed row)."""
    c = pd.read_csv(raw_csv)
    if fixes_csv is not None:
        fx = pd.read_csv(fixes_csv)
        c = c[~c.file.isin(fx.loc[fx.action == "drop_file", "file"])]
        add = fx[fx.action == "add"].assign(sec="nifty500", name="(manual)")
        c = pd.concat([c, add[["file", "sec", "side", "symbol", "name", "eff"]]], ignore_index=True)
    c["eff"] = c["eff"].map(parse_eff)
    c["pr_date"] = pd.to_datetime(c.file.str.extract(r"(\d{8})")[0], format="%d%m%Y")
    c["csym"] = [symmap.canonical(s, d) for s, d in zip(c.symbol, c.pr_date)]
    return c.drop_duplicates(["eff", "side", "csym"]).sort_values("eff").reset_index(drop=True)


def rebuild(current: set, changes: pd.DataFrame):
    """Return (snapshots, issues). snapshots: list of (from_date, frozenset) sorted by date;
    the set holds from from_date until the next one. issues: rows that did not fit."""
    cur = set(current)
    snaps, issues = [], []
    for eff, g in sorted(changes.groupby("eff"), key=lambda x: x[0], reverse=True):
        snaps.append((eff, frozenset(cur)))
        ins = set(g.loc[g.side == "IN", "csym"]); outs = set(g.loc[g.side == "OUT", "csym"])
        for s in ins - cur:
            issues.append((eff, "IN", s, "was included but is not in the later list"))
        for s in outs & cur:
            issues.append((eff, "OUT", s, "was excluded but is in the later list"))
        cur = (cur - ins) | outs
    snaps.append((pd.Timestamp("1990-01-01"), frozenset(cur)))
    return sorted(snaps, key=lambda x: x[0]), pd.DataFrame(issues, columns=["eff", "side", "csym", "issue"])


class PITUniverse:
    """members(date) -> set of canonical symbols in the index on that date.
    Uses only changes whose effective date is on or before `date` (no look-ahead)."""

    def __init__(self, snapshots):
        self.dates = pd.DatetimeIndex([d for d, _ in snapshots])
        self.sets = [s for _, s in snapshots]

    def members(self, date):
        i = self.dates.searchsorted(pd.Timestamp(date), side="right") - 1
        if i < 0:
            raise ValueError("date before first snapshot")
        return self.sets[i]


def top_by_traded_value(tv_median_row: pd.Series, n=500):
    """Fallback universe: the n most traded shares on that date (point in time)."""
    return set(tv_median_row.dropna().sort_values(ascending=False).index[:n])


def to_table(month_ends, get_members, source):
    rows = []
    for d in month_ends:
        for s in sorted(get_members(d)):
            rows.append((d.date(), s, source(d)))
    return pd.DataFrame(rows, columns=["date", "symbol", "source"])
