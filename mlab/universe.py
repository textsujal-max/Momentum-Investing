"""Stock universes and the flagged-stock filter.

A "universe" is simply the list of stocks (or ETFs) the strategy is allowed to pick from.
To add your own universe, either:
  * add a line to INDEX_UNIVERSES below (any NSE index list CSV works), or
  * drop a CSV with a "Symbol" column into the universes/ folder (it appears in the app), or
  * paste symbols into the "Custom" box in the app.
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd
import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (momentum-lab research app)"}
NSE_ARCHIVE = "https://archives.nseindia.com/content"
UNIVERSE_DIR = Path(__file__).resolve().parent.parent / "universes"

# name -> official NSE constituents file
INDEX_UNIVERSES = {
    "Nifty 500": f"{NSE_ARCHIVE}/indices/ind_nifty500list.csv",
    "Nifty 200": f"{NSE_ARCHIVE}/indices/ind_nifty200list.csv",
    "Nifty 100": f"{NSE_ARCHIVE}/indices/ind_nifty100list.csv",
    "Nifty Midcap 150": f"{NSE_ARCHIVE}/indices/ind_niftymidcap150list.csv",
    "Nifty Smallcap 250": f"{NSE_ARCHIVE}/indices/ind_niftysmallcap250list.csv",
}

# Benchmark used for each kind of universe (Yahoo tickers)
BENCHMARKS = {"Nifty 50": "^NSEI", "Nifty 500": "^CRSLDX", "Nifty Midcap 100": "^NSEMDCP50"}


def _get_csv(url: str) -> pd.DataFrame:
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return pd.read_csv(io.StringIO(r.text))


def list_universes() -> list[str]:
    files = sorted(p.stem for p in UNIVERSE_DIR.glob("*.csv"))
    nice = {"etfs": "ETFs (momentum rotation)", "custom": "Custom list (universes/custom.csv)"}
    return list(INDEX_UNIVERSES) + [nice.get(f, f) for f in files]


def load_universe(name: str) -> pd.DataFrame:
    """Return a table with at least: Symbol, Name, Category."""
    if name in INDEX_UNIVERSES:
        df = _get_csv(INDEX_UNIVERSES[name])
        df = df.rename(columns={"Company Name": "Name", "Industry": "Category"})
    else:
        stem = {"ETFs (momentum rotation)": "etfs",
                "Custom list (universes/custom.csv)": "custom"}.get(name, name)
        df = pd.read_csv(UNIVERSE_DIR / f"{stem}.csv")
    return clean_symbols(df)


def from_text(text: str) -> pd.DataFrame:
    """Turn pasted text like 'TCS, INFY RELIANCE' into a universe table."""
    syms = [s.strip().upper() for s in text.replace(",", " ").split() if s.strip()]
    return clean_symbols(pd.DataFrame({"Symbol": syms}))


def clean_symbols(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["Symbol"] = df["Symbol"].astype(str).str.strip().str.upper().str.replace(".NS", "", regex=False)
    for c in ("Name", "Category"):
        if c not in df:
            df[c] = ""
    df = df[df["Symbol"] != ""].drop_duplicates("Symbol")
    df["Ticker"] = df["Symbol"] + ".NS"
    return df[["Symbol", "Name", "Category", "Ticker"]].reset_index(drop=True)


# ---------------------------------------------------------------- flagged stocks
def _nse_api(path: str) -> dict | list | None:
    """Best effort call to the nseindia.com JSON API (needs a cookie from the home page).
    Often blocked from cloud servers; returns None on any failure."""
    try:
        s = requests.Session()
        s.headers.update({"User-Agent": "Mozilla/5.0", "Accept": "application/json",
                          "Referer": "https://www.nseindia.com/"})
        s.get("https://www.nseindia.com/", timeout=10)
        r = s.get(f"https://www.nseindia.com/api/{path}", timeout=15)
        r.raise_for_status()
        return r.json()
    except Exception:
        return None


def _symbols_in(obj) -> set[str]:
    """Pull every 'symbol' value out of a nested JSON answer."""
    out: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() == "symbol" and isinstance(v, str):
                out.add(v.strip().upper())
            else:
                out |= _symbols_in(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= _symbols_in(v)
    return out


def flagged_stocks(manual: str = "") -> tuple[pd.DataFrame, dict]:
    """Stocks to exclude because they are under exchange surveillance or restrictions.

    Sources (each is optional; the status dict says which ones worked):
      1. NSE securities list (archives): series BE/BZ = trade-to-trade, price band 2% or 5%.
      2. NSE ASM (additional surveillance) and GSM (graded surveillance) lists, via nseindia.com API.
      3. Your own manual list.
    """
    rows, status = [], {}
    try:
        sec = _get_csv(f"{NSE_ARCHIVE}/equities/sec_list.csv")
        sec["Symbol"] = sec["Symbol"].str.strip().str.upper()
        t2t = sec[sec["Series"].isin(["BE", "BZ"])]
        rows += [(s, "Trade-to-trade segment (BE/BZ)") for s in t2t["Symbol"]]
        band = sec[sec["Band"].astype(str).str.strip().isin(["2", "5"])]
        rows += [(s, "Tight price band (2% or 5%)") for s in band["Symbol"]]
        status["NSE securities list"] = "ok"
    except Exception as e:  # noqa: BLE001
        status["NSE securities list"] = f"failed: {e.__class__.__name__}"
    for label, path in [("ASM list", "reportASM"), ("GSM list", "reportGSM")]:
        data = _nse_api(path)
        if data is None:
            status[label] = "not reachable (add symbols manually if needed)"
        else:
            syms = _symbols_in(data)
            rows += [(s, label) for s in syms]
            status[label] = f"ok ({len(syms)} stocks)"
    for s in from_text(manual)["Symbol"]:
        rows.append((s, "Manual exclusion"))
    df = pd.DataFrame(rows, columns=["Symbol", "Reason"])
    df = df.groupby("Symbol")["Reason"].apply(lambda r: "; ".join(sorted(set(r)))).reset_index()
    return df, status
