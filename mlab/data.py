"""Price data: download daily prices from Yahoo Finance and keep a local copy.

Prices are "adjusted": splits, bonuses and dividends are folded in, so a return
computed from them is the real return a shareholder got.
"""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

import pandas as pd
import yfinance as yf

CACHE = Path(__file__).resolve().parent.parent / ".cache"


def _key(tickers: list[str], start: str) -> Path:
    h = hashlib.md5(("|".join(sorted(tickers)) + start).encode()).hexdigest()[:12]
    return CACHE / f"prices_{h}_{pd.Timestamp.today():%Y%m%d}_v2.pkl"


def download(tickers: list[str], start: str = "2012-01-01", batch: int = 100):
    """Return (close, volume, split_fixes): one row per trading day, one column per ticker.
    Missed splits are repaired (see repair_splits). Cached on disk for the day."""
    CACHE.mkdir(exist_ok=True)
    path = _key(tickers, start)
    if path.exists():
        return pd.read_pickle(path)
    closes, vols = [], []
    for i in range(0, len(tickers), batch):
        chunk = tickers[i:i + batch]
        d = yf.download(chunk, start=start, auto_adjust=True, progress=False, threads=True)
        if d.empty:
            continue
        c, v = d["Close"], d["Volume"]
        if isinstance(c, pd.Series):  # single ticker
            c, v = c.to_frame(chunk[0]), v.to_frame(chunk[0])
        closes.append(c)
        vols.append(v)
        time.sleep(0.5)
    close = pd.concat(closes, axis=1).sort_index()
    vol = pd.concat(vols, axis=1).sort_index().reindex(close.index)
    close.index = pd.to_datetime(close.index).tz_localize(None)
    vol.index = close.index
    # drop days where (almost) nothing traded, e.g. a holiday row from one stray ticker
    good = close.notna().mean(axis=1) > 0.2
    close, vol = close[good], vol[good]
    close, fixes = repair_splits(close)
    pd.to_pickle((close, vol, fixes), path)
    return close, vol, fixes


def _split_factor(q: float, tol: float = 0.05) -> float:
    """If a one-day price ratio q looks like an unadjusted split (x2, x10, /5, /100...),
    return the split factor to undo it, else 1."""
    if not (q > 1.9 or q < 0.53) or q <= 0:
        return 1.0
    k = q if q > 1 else 1 / q
    r = round(k)
    if r >= 2 and abs(k - r) / r <= tol:
        return float(r) if q > 1 else 1 / r
    return 1.0


def repair_splits(close: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """Free data sometimes misses a split (e.g. NIFTYBEES 1:10 in Dec 2019, GOLDBEES 1:100),
    which shows up as a fake -90% day. Walk back from today and rescale older prices so the
    latest prices stay real. Returns the repaired prices and how many fixes per ticker."""
    out, fixes = close.copy(), {}
    for col in out.columns:
        s = out[col].dropna()
        if len(s) < 2:
            continue
        v = s.to_numpy(dtype=float).copy()
        f, n = 1.0, 0
        for i in range(len(v) - 1, 0, -1):
            prev = v[i - 1] * f
            k = _split_factor(v[i] / prev)
            if k != 1.0:
                f *= k
                n += 1
            v[i - 1] *= f
        if n:
            out.loc[s.index, col] = v
            fixes[col] = n
    return out, fixes


def health_report(close: pd.DataFrame) -> pd.DataFrame:
    """Data quality per ticker: missing data, stale prices, suspicious one-day jumps."""
    last = close.index[-1]
    r = close.pct_change(fill_method=None)
    rep = pd.DataFrame({
        "first_date": close.apply(lambda s: s.first_valid_index()),
        "last_date": close.apply(lambda s: s.last_valid_index()),
        "missing_days_last_year": close.iloc[-252:].isna().sum(),
        "biggest_1day_move_%": (r.abs().max() * 100).round(1),
    })
    rep["stale"] = rep["last_date"] < last - pd.Timedelta(days=7)
    rep["suspicious_jump"] = rep["biggest_1day_move_%"] > 40
    return rep.sort_values(["stale", "suspicious_jump", "missing_days_last_year"], ascending=False)
