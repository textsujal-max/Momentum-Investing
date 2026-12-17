"""Turn the downloaded NSE bhavcopy files + Yahoo ETF/index prices into the compact Parquet
files the app reads (data/market/). Run offline; the app itself never downloads.

    python backtest/survivorship/build_data.py CACHE          # bhavcopy -> price tables (pickles)
    python pipeline/build_market.py CACHE [--yahoo-refresh]

Only stocks that were ever in the point-in-time Nifty 500 are kept, which keeps the files small
enough for GitHub and Streamlit Cloud.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mlab import data as MD                               # noqa: E402

C = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / ".cache")
OUT = ROOT / "data" / "market"
OUT.mkdir(parents=True, exist_ok=True)
DIV = {"^NSEI": 0.013, "^CRSLDX": 0.013, "^NSEMDCP50": 0.009}
YAHOO = ["^NSEI", "^CRSLDX", "^NSEMDCP50", "NIFTYBEES.NS", "JUNIORBEES.NS", "BANKBEES.NS", "MON100.NS",
         "GOLDBEES.NS"]


def yahoo() -> pd.DataFrame:
    f = C / "dash_yahoo.pkl"
    if f.exists() and "--yahoo-refresh" not in sys.argv:
        return pd.read_pickle(f)
    import yfinance as yf
    d = yf.download(YAHOO, start="2011-01-01", auto_adjust=True, progress=False)["Close"]
    d.index = pd.to_datetime(d.index).tz_localize(None)
    d.to_pickle(f)
    return d


def with_div(s: pd.Series, y: float) -> pd.Series:
    s = s.dropna()
    days = np.r_[0, np.diff(s.index.values).astype("timedelta64[D]").astype(float)]
    return s * np.cumprod((1 + y) ** (days / 365.0))


def write_by_year(df: pd.DataFrame, folder: Path):
    """One file per calendar year: a weekly update only rewrites the current year's file,
    so the repository grows slowly. Columns with no data in a year are dropped from that file."""
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.parquet"):
        old.unlink()
    for y, part in df.groupby(df.index.year):
        keep = part.columns[(part.notna() & (part != -1)).any()] if part.dtypes.iloc[0] == "int8" else \
            part.columns[part.notna().any()]
        part[keep].to_parquet(folder / f"{y}.parquet", compression="zstd")


def main():
    P = {k: pd.read_pickle(C / f"p_{k}.pkl") for k in ["adj", "close", "open", "value", "series"]}
    pit = pd.read_csv(ROOT / "data/universe/nifty500_point_in_time.csv", parse_dates=["date"])
    ever = sorted(set(pit.symbol) & set(P["adj"].columns))
    start = pd.Timestamp("2012-09-01")
    for k in P:
        P[k] = P[k].loc[start:, ever]
        P[k].index = pd.DatetimeIndex(P[k].index).as_unit("ns")
    adj = P["adj"].astype("float64")
    codes = P["series"].map(lambda v: {"EQ": 0, "BE": 1, "BZ": 2}.get(v, -1)).astype("int8")
    tables = {"stocks_adj": adj, "stocks_close": P["close"].astype("float64"),
              "stocks_open": P["open"].astype("float32"), "stocks_value": P["value"].astype("float32"),
              "stocks_series": codes}
    for name, df in tables.items():
        write_by_year(df, OUT / name)
    pit[["date", "symbol", "source"]].to_parquet(OUT / "index_members.parquet")
    stops = pd.read_csv(ROOT / "data/stocks_that_stopped_trading.csv", parse_dates=["last_trade", "exit_day"])
    stops[stops.symbol.isin(ever)].to_parquet(OUT / "stops.parquet")

    raw = yahoo()
    raw.index = pd.DatetimeIndex(raw.index).as_unit("ns").normalize()
    days = raw["^NSEI"].dropna().index
    y = raw.reindex(days).ffill()
    etf = y[["NIFTYBEES.NS", "JUNIORBEES.NS", "BANKBEES.NS", "MON100.NS", "GOLDBEES.NS"]].rename(columns=lambda c: c[:-3])
    etf, fixes = MD.repair_splits(etf)
    etf["MIDCAP(index)"] = with_div(y["^NSEMDCP50"], DIV["^NSEMDCP50"] - 0.002)
    etf = etf.ffill()
    etf.to_parquet(OUT / "etf_prices.parquet")
    idx = pd.DataFrame({"NIFTY50": y["^NSEI"], "NIFTY500": y["^CRSLDX"], "MIDCAP50": y["^NSEMDCP50"]})
    idx.to_parquet(OUT / "index_levels.parquet")
    last = min(adj.index[-1], idx.dropna().index[-1])
    (OUT / "DATA_VERSION").write_text(f"{last:%Y-%m-%d}")
    print("symbols", len(ever), "days", len(adj), "last", last.date(), "split fixes", fixes)
    for f in sorted(OUT.rglob("*.parquet")):
        print(f.relative_to(OUT), round(f.stat().st_size / 1e6, 2), "MB")


if __name__ == "__main__":
    main()
