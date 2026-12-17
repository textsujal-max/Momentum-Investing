"""Every number the app shows about a run (spec section 11). One function per metric.

Risk-free = the liquid fund's own monthly return (never a fixed 6%). Monthly returns come from
month-end values; the first month is measured from the starting value.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import kurtosis, norm, skew


def monthly(nav: pd.Series) -> pd.Series:
    m = nav.resample("ME").last()
    r = m.pct_change()
    r.iloc[0] = m.iloc[0] / nav.iloc[0] - 1
    return r


def cagr(nav: pd.Series) -> float:
    nav = nav.dropna()
    yrs = (nav.index[-1] - nav.index[0]).days / 365.25
    return float((nav.iloc[-1] / nav.iloc[0]) ** (1 / yrs) - 1) if yrs > 0 else np.nan


def drawdown(nav: pd.Series) -> pd.Series:
    return nav / nav.cummax() - 1


def worst_drawdown(nav: pd.Series) -> dict:
    dd = drawdown(nav)
    bottom = dd.idxmin()
    peak = nav.loc[:bottom].idxmax()
    after = nav.loc[bottom:]
    rec = after[after >= nav.loc[peak]]
    return dict(depth=float(dd.min()), peak=peak, bottom=bottom, recovery=rec.index[0] if len(rec) else None)


def longest_underwater_days(nav: pd.Series) -> int:
    peak = nav.cummax()
    under = nav < peak - 1e-9
    longest, start = 0, None
    for t, u in under.items():
        if u and start is None:
            start = t
        if not u and start is not None:
            longest = max(longest, (t - start).days); start = None
    if start is not None:
        longest = max(longest, (nav.index[-1] - start).days)
    return int(longest)


def episodes(nav: pd.Series, k: int = 3) -> list[dict]:
    """The k worst separate drawdowns: depth, peak, bottom, recovery, length in days."""
    dd = drawdown(nav)
    out, used = [], pd.Series(False, dd.index)
    for _ in range(k):
        d = dd[~used]
        if d.empty or d.min() >= -1e-9:
            break
        b = d.idxmin()
        p = nav.loc[:b].idxmax()
        rec = nav.loc[b:][nav.loc[b:] >= nav.loc[p]]
        r = rec.index[0] if len(rec) else nav.index[-1]
        used.loc[p:r] = True
        out.append(dict(depth=float(dd.loc[b]), peak=p, bottom=b, recovery=rec.index[0] if len(rec) else None,
                        days=int((r - p).days)))
    return out


def sharpe(r: pd.Series, c: pd.Series) -> float:
    ex = r - c
    v = r.std() * np.sqrt(12)
    return float(ex.mean() * 12 / v) if v > 0 else np.nan


def sortino(r: pd.Series, c: pd.Series) -> float:
    ex = r - c
    dd = np.sqrt((np.minimum(r, 0) ** 2).mean()) * np.sqrt(12)
    return float(ex.mean() * 12 / dd) if dd > 0 else np.nan


def psr(r: pd.Series, c: pd.Series) -> float:
    """Probabilistic Sharpe ratio (Bailey & Lopez de Prado): chance the true Sharpe is above 0."""
    ex = (r - c).dropna()
    if len(ex) < 12 or ex.std() == 0:
        return np.nan
    sr = ex.mean() / ex.std(); n = len(ex)
    den = 1 - skew(ex) * sr + (kurtosis(ex, fisher=False) - 1) / 4 * sr ** 2
    return float(norm.cdf(sr * np.sqrt(n - 1) / np.sqrt(max(den, 1e-12))))


def rolling_cagr(r: pd.Series, years: int = 3) -> pd.Series:
    n = 12 * years
    return ((1 + r).rolling(n).apply(np.prod, raw=True) ** (1 / years) - 1).dropna()


def calendar_years(nav: pd.Series) -> pd.Series:
    y = nav.groupby(nav.index.year).last()
    out = y.pct_change()
    out.iloc[0] = y.iloc[0] / nav.iloc[0] - 1
    return out


def all_metrics(nav: pd.Series, cash: pd.Series, bench: pd.Series | None = None) -> dict:
    """nav: daily value; cash: liquid fund index on the same days; bench: benchmark value."""
    r = monthly(nav)
    c = monthly(cash.reindex(nav.index).ffill()).reindex(r.index).fillna(0)
    wd = worst_drawdown(nav)
    roll12 = (1 + r).rolling(12).apply(np.prod, raw=True) - 1
    r3 = rolling_cagr(r, 3)
    yrs = calendar_years(nav)
    out = dict(
        final=float(nav.iloc[-1]), cagr=cagr(nav), volatility=float(r.std() * np.sqrt(12)),
        sharpe=sharpe(r, c), sortino=sortino(r, c), max_dd=wd["depth"], dd_peak=wd["peak"],
        dd_bottom=wd["bottom"], dd_recovery=wd["recovery"],
        calmar=cagr(nav) / abs(wd["depth"]) if wd["depth"] < 0 else np.nan,
        longest_underwater_days=longest_underwater_days(nav), current_dd=float(drawdown(nav).iloc[-1]),
        worst_12m=float(roll12.min()) if roll12.notna().any() else np.nan,
        best_12m=float(roll12.max()) if roll12.notna().any() else np.nan,
        roll3_min=float(r3.min()) if len(r3) else np.nan, roll3_avg=float(r3.mean()) if len(r3) else np.nan,
        pct_positive_months=float((r > 0).mean()), best_year=float(yrs.max()), worst_year=float(yrs.min()),
        psr=psr(r, c), months=int(len(r)),
    )
    if bench is not None:
        b = monthly(bench.reindex(nav.index).ffill())
        ex, bex = r - c, b - c
        beta = float(np.cov(ex, bex)[0, 1] / bex.var()) if bex.var() > 0 else np.nan
        diff = r - b
        te = float(diff.std() * np.sqrt(12))
        up, dn = b > 0, b < 0
        b3 = rolling_cagr(b, 3)
        out.update(
            beta=beta, alpha=float((ex.mean() - beta * bex.mean()) * 12),
            up_capture=float(r[up].mean() / b[up].mean()) if up.any() else np.nan,
            down_capture=float(r[dn].mean() / b[dn].mean()) if dn.any() else np.nan,
            tracking_error=te, info_ratio=float(diff.mean() * 12 / te) if te > 0 else np.nan,
            t_stat=float(diff.mean() / (diff.std() / np.sqrt(len(diff)))) if diff.std() > 0 else np.nan,
            pct_3y_beat=float((r3 > b3.reindex(r3.index)).mean()) if len(r3) else np.nan,
            bench_cagr=cagr(bench.reindex(nav.index).ffill()),
        )
    return out


def regime_table(nav: pd.Series, labels: pd.Series) -> pd.DataFrame:
    """Annualised return by the regime known at the start of each month, with month counts."""
    r = monthly(nav)
    me = labels.resample("ME").last()
    start_label = me.shift(1)
    start_label.iloc[0] = labels.iloc[0]
    start_label = start_label.reindex(r.index)
    rows = []
    for g in ("Uptrend", "Sideways", "Downtrend"):
        m = start_label == g
        n = int(m.sum())
        ann = float((1 + r[m]).prod() ** (12 / n) - 1) if n else np.nan
        rows.append(dict(regime=g, months=n, ann_return=ann, hit_rate=float((r[m] > 0).mean()) if n else np.nan))
    return pd.DataFrame(rows)
