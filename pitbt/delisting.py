"""What happens when a stock stops trading for good.

A stock 'stops' if it never trades again before the end of the data (we allow a small
buffer at the very end so last week's quiet stocks are not called delisted).

Rule (as asked):
  * merged / taken over / voluntarily delisted -> sold at its LAST traded price
  * suspended, compulsorily delisted, liquidated (bankrupt) -> worth ZERO (-100%)

How we tell them apart, using what the exchange had already published:
  1. NSE's delisted.csv says 'Compulsory Delisting' or 'Delisting - Liquidation' -> zero.
  2. The stock's last trades were in series BZ (shifted there for not following listing
     rules, the usual step before suspension) -> zero.
  3. The stock was in series BE (trade-for-trade) on its last day AND had fallen more than
     70% from its 1-year high -> treated as distressed -> zero.
  4. Everything else (normal EQ series) -> merger / takeover / buy-back delisting -> last price.
A manual override file can change any single case.
"""
import numpy as np
import pandas as pd

ZERO, LAST = "zero (-100%)", "sold at last price"


def load_nse_delisted(path):
    d = pd.read_csv(path, encoding="latin1").iloc[:, :4]
    d.columns = ["symbol", "name", "date", "type"]
    d["symbol"] = d.symbol.astype(str).str.strip(); d["type"] = d["type"].astype(str).str.strip()
    d["date"] = pd.to_datetime(d.date, format="%d-%b-%y", errors="coerce")
    return d


def detect_stops(close: pd.DataFrame, series: pd.DataFrame, end_buffer=10):
    end = close.index[-1 - end_buffer]
    last = close.apply(pd.Series.last_valid_index)
    first = close.apply(pd.Series.first_valid_index)
    rows = []
    for s, t in last.items():
        if t is None or t >= end:
            continue
        i = close.index.get_loc(t)
        win = close[s].iloc[max(0, i - 252): i + 1]
        rows.append(dict(symbol=s, first_trade=first[s], last_trade=t, last_close=close.at[t, s],
                         last_series=series.at[t, s], high_1y=win.max(),
                         fall_from_high=close.at[t, s] / win.max() - 1,
                         exit_day=close.index[i + 1]))
    return pd.DataFrame(rows)


def classify(stops: pd.DataFrame, nse_delisted: pd.DataFrame = None, overrides: pd.DataFrame = None):
    st = stops.copy()
    bad_types = {"Compulsory Delisting", "Delisting - Liquidation"}
    nse = {} if nse_delisted is None else dict(zip(nse_delisted.symbol, nse_delisted["type"]))
    how, why = [], []
    for r in st.itertuples():
        t = nse.get(r.symbol, "")
        if t in bad_types:
            how.append(ZERO); why.append(f"NSE list: {t}")
        elif r.last_series == "BZ":
            how.append(ZERO); why.append("last traded in BZ series (non-compliant, suspended)")
        elif r.last_series == "BE" and r.fall_from_high < -0.70:
            how.append(ZERO); why.append("trade-for-trade and down >70% from 1y high (distressed)")
        else:
            how.append(LAST); why.append(f"NSE list: {t}" if t else "stopped trading from normal series (merger/takeover/delisting offer)")
    st["treatment"], st["reason"] = how, why
    if overrides is not None and len(overrides):
        for r in overrides.itertuples():
            m = st.symbol == r.symbol
            st.loc[m, "treatment"] = ZERO if r.treatment.startswith("zero") else LAST
            st.loc[m, "reason"] = "manual: " + r.reason
    return st
