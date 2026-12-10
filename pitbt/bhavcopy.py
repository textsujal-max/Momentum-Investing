"""NSE bhavcopy = the exchange's official end-of-day file for every traded share.
Unlike Yahoo Finance it still has companies that were later delisted, merged or went bust.

Two formats:
  * up to 5 Jul 2024: content/historical/EQUITIES/YYYY/MON/cmDDMONYYYYbhav.csv.zip
  * from 8 Jul 2024:  content/cm/BhavCopy_NSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip  (UDiFF)
Host: nsearchives.nseindia.com
"""
import datetime as dt
import glob
import os
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

HOST = "https://nsearchives.nseindia.com"
SERIES = ("EQ", "BE", "BZ")      # normal, trade-for-trade (T2T), non-compliant trade-for-trade


def url(d: dt.date) -> str:
    if d < dt.date(2024, 7, 8):
        m = d.strftime("%b").upper()
        return f"{HOST}/content/historical/EQUITIES/{d.year}/{m}/cm{d:%d}{m}{d.year}bhav.csv.zip"
    return f"{HOST}/content/cm/BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"


def download(out_dir, start, end, workers=6, days=None):
    """Fetch every weekday's file. Holidays answer 404 and are remembered as <date>.zip.none."""
    import requests
    os.makedirs(out_dir, exist_ok=True)
    hdr = {"User-Agent": "Mozilla/5.0"}

    def get(d):
        f = f"{out_dir}/{d:%Y%m%d}.zip"
        if os.path.exists(f) or os.path.exists(f + ".none"):
            return
        for a in range(4):
            try:
                r = requests.get(url(d), headers=hdr, timeout=30)
                if r.status_code == 200 and r.content[:2] == b"PK":
                    open(f, "wb").write(r.content); return
                if r.status_code == 404:
                    open(f + ".none", "w").close(); return
            except Exception:
                pass
            time.sleep(2 * (a + 1))
    # weekdays, plus any extra days given (NSE sometimes trades on a Saturday/Sunday:
    # budget day, Muhurat trading, special sessions)
    days = list(pd.bdate_range(start, end).date) + [pd.Timestamp(d).date() for d in (days or [])]
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(get, days))


def read_one(path) -> pd.DataFrame:
    """One day's file -> columns date, symbol, series, isin, open, close, prevclose, volume, value."""
    day = pd.Timestamp(os.path.basename(path)[:8])      # files are saved as YYYYMMDD.zip
    with zipfile.ZipFile(path) as z:
        df = pd.read_csv(z.open(z.namelist()[0]))
    df.columns = [c.strip() for c in df.columns]
    if "TckrSymb" in df.columns:          # new UDiFF format
        df = df[df["FinInstrmTp"].astype(str).str.strip() == "STK"]
        out = pd.DataFrame({"date": day, "symbol": df["TckrSymb"], "series": df["SctySrs"],
                            "isin": df["ISIN"], "open": df["OpnPric"], "close": df["ClsPric"], "prevclose": df["PrvsClsgPric"],
                            "volume": df["TtlTradgVol"], "value": df["TtlTrfVal"]})
    else:
        out = pd.DataFrame({"date": day, "symbol": df["SYMBOL"],
                            "series": df["SERIES"], "isin": df.get("ISIN"), "open": df["OPEN"], "close": df["CLOSE"],
                            "prevclose": df["PREVCLOSE"], "volume": df["TOTTRDQTY"], "value": df["TOTTRDVAL"]})
    for c in ("symbol", "series", "isin"):
        out[c] = out[c].astype(str).str.strip()
    return out


def load_raw(folder) -> pd.DataFrame:
    """All days stacked. Keeps only company shares (ISIN starting INE, series EQ/BE/BZ),
    so ETFs, bonds and SME stocks drop out."""
    files = sorted(glob.glob(f"{folder}/*.zip"))
    with ThreadPoolExecutor(8) as ex:
        parts = list(ex.map(read_one, files))
    df = pd.concat(parts, ignore_index=True)
    df = df[df.series.isin(SERIES) & df["isin"].str.startswith("INE")]
    # if a share shows in two series on one day keep EQ first
    df["_o"] = df.series.map({"EQ": 0, "BE": 1, "BZ": 2})
    df = df.sort_values(["date", "symbol", "_o"]).drop_duplicates(["date", "symbol"]).drop(columns="_o")
    return df.reset_index(drop=True)


def add_canonical(df, symmap) -> pd.DataFrame:
    """Adds 'csym' = canonical symbol (after renames) so one company has one column."""
    pairs = df[["symbol", "date"]].drop_duplicates()
    pairs["csym"] = [symmap.canonical(s, d) for s, d in zip(pairs.symbol, pairs.date)]
    df = df.merge(pairs, on=["symbol", "date"], how="left")
    # rare clash: two old symbols mapping to one canonical on the same day -> keep the more traded one
    df = df.sort_values(["date", "csym", "value"], ascending=[True, True, False]).drop_duplicates(["date", "csym"])
    return df.reset_index(drop=True)


def load_all(folder, symmap=None) -> pd.DataFrame:
    df = load_raw(folder)
    if symmap is None:
        df["csym"] = df["symbol"]
        return df
    return add_canonical(df, symmap)


# Price ratios that a split or bonus produces (new price / old price).
# split 10->5 = 0.5, 10->2 = 0.2, 10->1 = 0.1, 5->2 = 0.4; bonus 1:1 = 0.5, 2:1 = 0.333, 3:1 = 0.25,
# 4:1 = 0.2, 1:2 = 0.667, 3:2 = 0.4, 2:3 = 0.6; split plus bonus = 0.25, 0.1, 0.05 ...
NICE = np.array([0.5, 0.2, 0.1, 0.4, 1 / 3, 0.25, 2 / 3, 0.6, 0.125, 0.05, 1 / 6, 0.02, 0.01,
                 2.0, 5.0, 10.0])      # last three: reverse splits (consolidation)


def corporate_action_factors(open_, close, prevclose, max_gap=10):
    """Find splits/bonuses using only the day's own data (no look-ahead).

    Returns (factor table, log). factor < 1 means each old share became 1/factor new shares.
    Two cases:
      1. NSE already adjusted PREVCLOSE on the ex-date: factor = prevclose / last close.
      2. NSE did not (it skipped this in some years): the price gaps down by a 'nice' ratio
         at the open, far beyond the 20% daily price band. factor = nearest nice ratio (within 12%) to
         open / last close. Real crashes that are not near a nice ratio are left alone.
    """
    C = close.to_numpy(float); O = open_.to_numpy(float); PC = prevclose.to_numpy(float)
    T, N = C.shape
    last = close.ffill().shift(1).to_numpy(float)
    pos = np.where(~np.isnan(C), np.arange(T)[:, None], np.nan)
    lastpos = pd.DataFrame(pos).ffill().shift(1).to_numpy(float)
    since = np.arange(T)[:, None] - lastpos                 # sessions since the previous trade
    with np.errstate(invalid="ignore", divide="ignore"):
        ok = ~np.isnan(C) & ~np.isnan(last) & (since <= max_gap)
        nse = PC / last
        case1 = ok & ((nse < 0.92) | (nse > 1.10))
        r_open = np.where(O > 0, O, C) / last
        r_close = C / last
        cand = ok & ~case1 & (((r_open < 0.75) & (r_close < 0.75)) | ((r_open > 1.6) & (r_close > 1.6)))
    F = np.full((T, N), np.nan)
    rows = []
    dates, syms = close.index, close.columns
    for i, j in zip(*np.nonzero(case1)):
        F[i, j] = nse[i, j]
        rows.append((dates[i], syms[j], last[i, j], PC[i, j], O[i, j], C[i, j], nse[i, j], "NSE prevclose"))
    for i, j in zip(*np.nonzero(cand)):
        ro = r_open[i, j]
        k = np.argmin(np.abs(np.log(NICE / ro)))
        if abs(np.log(NICE[k] / ro)) < np.log(1.12) and abs(np.log(r_close[i, j] / NICE[k])) < np.log(1.25):
            F[i, j] = NICE[k]
            rows.append((dates[i], syms[j], last[i, j], PC[i, j], O[i, j], C[i, j], NICE[k], "inferred from price gap"))
        else:
            rows.append((dates[i], syms[j], last[i, j], PC[i, j], O[i, j], C[i, j], np.nan, "big move kept as real"))
    f = pd.DataFrame(F, index=dates, columns=syms)
    log = pd.DataFrame(rows, columns=["date", "symbol", "last_close", "prevclose", "open", "close", "factor", "how"])
    return f, log.sort_values(["date", "symbol"]).reset_index(drop=True)


def adjusted_close(close: pd.DataFrame, factors: pd.DataFrame) -> pd.DataFrame:
    """Split/bonus-adjusted price built only from the past.

    Daily return = close_t / (previous close x factor_t) - 1, where factor_t is 1 on normal
    days and e.g. 0.5 on a 1:1 bonus ex-date. Chaining those returns gives a price series that
    never needs future information. Dividends are NOT added back (price return)."""
    last = close.ffill().shift(1)
    ret = close / (last * factors.fillna(1.0)) - 1
    ret = ret.where(close.notna())
    level = (1 + ret.fillna(0)).cumprod()
    # start each stock's series at its first real close so levels look like rupees
    first_close = close.bfill().iloc[0]
    first_level = level.where(close.notna()).bfill().iloc[0]
    out = level / first_level * first_close
    return out.where(close.notna())
