"""Build point-in-time member lists for Nifty 50, 100, 200, Midcap 150 and Smallcap 250 (spec 3.1).

Same method as the Nifty 500 list (backtest/survivorship/parse_press_releases.py):
  1. read the NSE Indices press releases (PDF -> text) of every index review since 2013,
  2. take the 'being excluded' / 'being included' tables under each index's heading,
  3. start from today's official list and walk the changes back in time.
Months where the rebuilt list has the wrong size (index not launched yet, or a release the parser
misread) are marked untrusted; the app only offers each index from its first trusted month.

    python pipeline/build_universes.py CACHE_DIR
Needs: CACHE_DIR/prtxt/*.txt (press releases as text) and internet for today's lists.
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pitbt import symbols, universe  # noqa: E402

C = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / ".cache")
H = {"User-Agent": "Mozilla/5.0"}
# index -> (size, section names used in press releases over the years, today's list file)
INDEXES = {
    "NIFTY50": (50, {"nifty50", "cnxnifty", "nifty"}, "nifty50"),
    "NIFTYNEXT50": (50, {"niftynext50", "cnxniftyjunior", "niftyjunior"}, "niftynext50"),
    "NIFTY100": (100, {"nifty100", "cnx100"}, "nifty100"),
    "NIFTY200": (200, {"nifty200", "cnx200"}, "nifty200"),
    "MIDCAP150": (150, {"niftymidcap150"}, "niftymidcap150"),
    "SMALLCAP250": (250, {"niftysmallcap250"}, "niftysmallcap250"),
}
# Midcap 150 and Smallcap 250 changes only appear in press releases from 2016, so months before the
# first release cannot be checked and are not offered.
FIRST_RELEASE = {"MIDCAP150": "2016-10-31", "SMALLCAP250": "2016-10-31"}
HEAD = re.compile(r'^\s*\(?([0-9]{1,2}|[a-z])[\).]\s+(.{3,80}?)\s*:?\s*$')
ROW = re.compile(r'^\s*(\d{1,3})\.?\s+(.+?)\s{2,}([A-Z0-9][A-Z0-9&\-_.]*)\s*$')
EFF = re.compile(r'effective\s+(?:from\s+)?(?:\w+\s+)?([A-Z][a-z]+ \d{1,2}, ?\d{4})', re.S)


def norm(s):
    return re.sub(r'[^a-z0-9]', '', s.lower().replace('index', ''))


def parse(sections: set) -> pd.DataFrame:
    out = []
    for f in sorted(glob.glob(f"{C}/prtxt/*.txt")):
        txt = open(f, encoding="utf8", errors="ignore").read()
        lines = txt.splitlines()
        effs = EFF.findall(re.sub(r'\s+', ' ', txt))
        sec = None; mode = None; cur = effs[0] if effs else None
        for i, ln in enumerate(lines):
            r = ROW.match(ln)
            if not r:
                e = EFF.findall(re.sub(r'\s+', ' ', ln + ' ' + (lines[i + 1] if i + 1 < len(lines) else '')))
                if e and not re.search(r'revoked|announced|continue', ln, re.I):
                    cur = e[0]
                m = HEAD.match(ln)
                if m:
                    sec = norm(m.group(2)); mode = None; continue
                if re.search(r'being excluded|exclusions?\b\s*:?\s*$', ln, re.I):
                    mode = 'OUT'
                elif re.search(r'being included|inclusions?\b\s*:?\s*$', ln, re.I):
                    mode = 'IN'
                continue
            if sec in sections and mode:
                out.append((os.path.basename(f), sec, mode, r.group(3), r.group(2).strip(), cur, len(set(effs))))
    return pd.DataFrame(out, columns=['file', 'sec', 'side', 'symbol', 'name', 'eff', 'n_eff'])


def main():
    known = symbols.load_changes(str(C / "symbolchange.csv"))
    extra = pd.read_csv(ROOT / "data/symbol_renames_found_by_isin.csv", parse_dates=["date"])
    sm = symbols.SymbolMap(pd.concat([known, extra]).sort_values("date"))
    close = pd.read_pickle(C / "p_close.pkl")
    idx = close.index
    mends = pd.Series(idx, index=idx).groupby(idx.to_period("M")).last()
    mends = pd.DatetimeIndex(mends[mends >= "2013-01-01"].values)
    fixes = pd.read_csv(ROOT / "data/universe/manual_fixes.csv")
    drop = set(fixes.loc[fixes.action == "drop_file", "file"])
    all_tabs, health, built = [], [], {}
    for name, (size, secs, listfile) in INDEXES.items():
        raw = parse(secs)
        raw = raw[~raw.file.isin(drop)]
        raw_path = ROOT / f"data/universe/{name.lower()}_changes_parsed.csv"
        raw.to_csv(raw_path, index=False)
        ch = universe.load_changes(str(raw_path), sm)
        now = pd.read_csv(f"https://www.niftyindices.com/IndexConstituent/ind_{listfile}list.csv",
                          storage_options=H)
        current = {sm.canonical(s, pd.Timestamp.today()) for s in now["Symbol"].str.strip()}
        snaps, issues = universe.rebuild(current, ch)
        U = universe.PITUniverse(snaps)
        built[name] = {d: set(U.members(d)) for d in mends}
        print(name, len(raw), "change rows;", len(issues), "issues")
    # Consistency clean-up. By NSE's definitions: Nifty 50 sits inside Nifty 100, Nifty 100 inside
    # Nifty 200, Midcap 150 never overlaps Nifty 100 and Smallcap 250 never overlaps Nifty 200.
    # A name that breaks these rules is a missed exclusion in a press release, so it is removed.
    for d in mends:
        n50, n200 = built["NIFTY50"][d], built["NIFTY200"][d]
        built["NIFTY100"][d] = (built["NIFTY100"][d] & n200) | n50
        built["MIDCAP150"][d] -= built["NIFTY100"][d]
        built["SMALLCAP250"][d] -= n200
    for name, (size, _, _) in INDEXES.items():
        for d in mends:
            m = built[name][d]
            priced = sum(1 for s in m if s in close.columns and close.loc[:d, s].tail(25).notna().any())
            tol = max(2, round(size * 0.03))      # up to 3% of names may differ (missed press-release lines)
            ok = abs(len(m) - size) <= tol and priced >= len(m) - tol
            ok = ok and d >= pd.Timestamp(FIRST_RELEASE.get(name, "2000-01-01"))
            health.append(dict(index=name, date=d.date(), members=len(m), priced=priced, trusted=ok))
        tab = pd.DataFrame([(d, s, name) for d in mends for s in sorted(built[name][d])],
                           columns=["date", "symbol", "source"])
        tab["index_name"] = name
        all_tabs.append(tab)
    h = pd.DataFrame(health)
    # an index is offered from its first month after which every month is trusted
    first = {}
    for name, g in h.groupby("index"):
        bad = g[~g.trusted]
        first[name] = str(pd.Timestamp(bad.date.max()) + pd.offsets.MonthEnd(1))[:10] if len(bad) else str(g.date.min())
    h.to_csv(ROOT / "data/universe/other_indexes_health.csv", index=False)
    out = pd.concat(all_tabs, ignore_index=True)
    out = out.merge(pd.Series(first, name="trusted_from").rename_axis("index_name").reset_index(), on="index_name")
    # the app's copy: only the months that passed the checks (from one month before trusted_from)
    keep = pd.to_datetime(out.date) >= pd.to_datetime(out.trusted_from) - pd.DateOffset(months=1)
    app = out.loc[keep, ["date", "symbol", "index_name"]].copy()
    app["date"] = pd.to_datetime(app.date)
    app.to_parquet(ROOT / "data/market/universe_members.parquet", index=False)
    (ROOT / "data/market/universe_from.json").write_text(json.dumps(first, indent=1, sort_keys=True))
    print(first)


if __name__ == "__main__":
    main()
