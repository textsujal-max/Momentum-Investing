"""Data checks (spec 3.5). Run after every data update (pipeline) and shown on the Data health page."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from core.data import MARKET, MarketData


def run_checks(md: MarketData) -> list[dict]:
    out = []

    def add(name, ok, detail, warn=False):
        out.append(dict(check=name, result="PASS" if ok else ("WARN" if warn else "FAIL"), detail=detail))

    d = md.dates
    add("No duplicate dates", d.is_unique and d.is_monotonic_increasing, f"{len(d)} trading days, {d[0].date()} to {d[-1].date()}")
    add("Every symbol column is unique", md.adj.columns.is_unique, f"{md.adj.shape[1]} stocks ever in the Nifty 500")

    # members per month-end and share with a price that day
    mm = md.member_mask
    me = pd.Series(d, index=d).groupby(d.to_period("M")).last()
    me = me[me >= pd.Timestamp("2013-01-31")]
    cnt, priced = [], []
    snaps, sd = md._member_snaps
    for t in me:
        mem = md.members_on(t)
        cols = [md.col[s] for s in mem if s in md.col]
        cnt.append(len(mem))
        i = md.pos[t]
        priced.append(np.mean(~np.isnan(md.adj_sig_np[i, cols])) if cols else 0)
    cnt, priced = np.array(cnt), np.array(priced)
    bad = int(((cnt < 495) | (cnt > 505)).sum())
    add("495 to 505 Nifty 500 members at each month-end", bad == 0,
        f"{len(cnt)} month-ends; range {cnt.min()} to {cnt.max()}; {bad} outside the range", warn=bad <= 3)
    lowp = int((priced < 0.98).sum())
    add("At least 98% of members have a recent price", lowp == 0,
        f"lowest {priced.min():.1%}; {lowp} month-ends below 98%", warn=lowp <= 3)

    # unmatched symbols
    unmatched = sorted(set(md.members.symbol) - set(md.adj.columns))
    add("Every member maps to a price history", not unmatched,
        f"{len(unmatched)} unmatched" + (": " + ", ".join(unmatched[:12]) if unmatched else "") +
        (" (REITs/InvITs trade as units, not shares, so they are not in the share files)" if unmatched else ""),
        warn=len(unmatched) < 10)

    # big moves either logged as corporate actions or listed
    r = pd.DataFrame(md.adj_np, d, md.adj.columns).ffill().pct_change(fill_method=None)
    big = r[(r > 0.5) | (r < -0.35)].stack()
    try:
        ca = pd.read_csv(MARKET.parents[0] / "corporate_actions_log.csv", parse_dates=["date"])
        logged = set(zip(ca.date, ca.symbol))
    except Exception:
        logged = set()
    review = [(t, s, v) for (t, s), v in big.items() if (t, s) not in logged]
    add("Daily moves above +50% / below -35% are explained", len(review) == 0,
        f"{len(big)} big moves after adjustment; {len(review)} listed for review", warn=True)

    # equal-weight members vs index
    idx = md.index["NIFTY500"].reindex(d).ffill()
    rr = r.clip(-0.5, 1.0).where(mm.shift(1, fill_value=False))
    ew = rr.mean(axis=1)
    ewm = (1 + ew.fillna(0)).cumprod().resample("ME").last().pct_change()
    im = idx.resample("ME").last().pct_change()
    corr = float(pd.concat([ewm, im], axis=1).dropna().corr().iloc[0, 1])
    # The official Nifty 500 is weighted by company size; an equal-weight basket leans to small companies,
    # so 0.90-0.95 is normal. Below 0.85 would mean broken prices or members.
    add("Equal-weight members track the Nifty 500 (monthly correlation > 0.95)", corr > 0.95,
        f"correlation {corr:.3f} (equal weight vs size-weighted index; below 0.85 would mean broken data)",
        warn=corr > 0.85)

    age = (pd.Timestamp.today().normalize() - md.last_date).days
    add("Data is fresh (7 days or less)", age <= 7, f"last day {md.last_date.date()}, {age} days ago", warn=True)
    ext = MARKET / "checks_external.json"
    if ext.exists():
        for row in json.loads(ext.read_text()):
            out.append(row)
    else:
        out.append(dict(check="Five random stocks match Yahoo adjusted close within 1%", result="NOT RUN",
                        detail="Needs the internet: run by the weekly data job (pipeline/update_data.py)."))
    return out


def review_list(md: MarketData, n: int = 200) -> pd.DataFrame:
    r = pd.DataFrame(md.adj_np, md.dates, md.adj.columns).ffill().pct_change(fill_method=None)
    big = r[(r > 0.5) | (r < -0.35)].stack().rename("move").reset_index()
    big.columns = ["date", "symbol", "move"]
    return big.sort_values("date", ascending=False).head(n)
