"""Read the finished, checked data files (data/market/*.parquet) and build the arrays the engine needs.

The app never downloads anything: pipeline/build_market.py writes these files offline.
Everything here is read-only and safe to cache for the life of the server.
"""
from __future__ import annotations

import json

from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import numpy as np
import pandas as pd

from core import calc

ROOT = Path(__file__).resolve().parents[1]
MARKET = ROOT / "data" / "market"
CONFIG = ROOT / "data" / "config"
SERIES_CODES = {0: "EQ", 1: "BE", 2: "BZ"}
CASH = "CASH"


class LookAheadError(RuntimeError):
    pass


def data_version(folder: Path = MARKET) -> str:
    f = folder / "DATA_VERSION"
    return f.read_text().strip() if f.exists() else "unknown"


@dataclass
class MarketData:
    """Stock panel (point-in-time Nifty 500 history incl. delisted stocks), ETF panel, indices."""
    adj: pd.DataFrame            # split/bonus adjusted close, NaN = no trade that day
    close: pd.DataFrame          # raw traded close (rupees)
    open: pd.DataFrame           # raw open
    value: pd.DataFrame          # traded value, rupees
    series: pd.DataFrame         # int8 codes 0 EQ, 1 BE, 2 BZ, -1 not traded
    members: pd.DataFrame        # date, symbol (month-end snapshots of the PIT Nifty 500)
    stops: pd.DataFrame          # delisting table
    etf: pd.DataFrame            # ETF adjusted prices (+ index proxies), trading days
    etf_info: pd.DataFrame       # symbol -> tax_class, stt_sell_pct, note
    index: pd.DataFrame          # index price levels: NIFTY50, NIFTY500, MIDCAP50
    cash_rates: dict             # year -> 91-day T-bill %
    version: str = "unknown"
    industry: dict = field(default_factory=dict)
    universes: pd.DataFrame | None = None   # date, symbol, index_name: other stock lists (Nifty 50, 100 ...)
    universe_from: dict = field(default_factory=dict)  # index_name -> first month the list is trusted

    # ----------------------------------------------------------- loading
    @classmethod
    def load(cls, folder: Path = MARKET) -> "MarketData":
        def rd(n):
            d = folder / n
            if d.is_dir():         # one file per year
                parts = [pd.read_parquet(f) for f in sorted(d.glob("*.parquet"))]
                return pd.concat(parts, axis=0, sort=False).sort_index()
            return pd.read_parquet(folder / f"{n}.parquet")
        adj = rd("stocks_adj")
        adj = adj[sorted(adj.columns)]
        close = rd("stocks_close").reindex_like(adj)
        opn = rd("stocks_open").reindex_like(adj)
        val = rd("stocks_value").reindex_like(adj)
        ser = rd("stocks_series").reindex_like(adj).fillna(-1).astype("int8")
        mem = pd.read_parquet(folder / "index_members.parquet")
        stops = pd.read_parquet(folder / "stops.parquet")
        etf = rd("etf_prices")
        idx = rd("index_levels")
        info = pd.read_csv(CONFIG / "etf_list.csv").set_index("symbol")
        cr = pd.read_csv(CONFIG / "cash_rates.csv")
        ind = {}
        f = CONFIG / "industry.csv"
        if f.exists():
            t = pd.read_csv(f)
            ind = dict(zip(t.symbol, t.industry))
        uni, ufrom = None, {}
        if (folder / "universe_members.parquet").exists():
            uni = pd.read_parquet(folder / "universe_members.parquet")
            ufrom = json.loads((folder / "universe_from.json").read_text())
        for df in (adj, close, opn, val, ser, etf, idx):
            df.index = pd.DatetimeIndex(df.index).as_unit("ns")
        return cls(adj=adj, close=close, open=opn, value=val, series=ser, members=mem, stops=stops, etf=etf,
                   etf_info=info, index=idx, cash_rates=dict(zip(cr.year, cr.tbill_91d_pct)),
                   version=data_version(folder), industry=ind, universes=uni, universe_from=ufrom)

    # ----------------------------------------------------------- derived (computed once per data version)
    @property
    def dates(self) -> pd.DatetimeIndex:
        return self.adj.index

    @property
    def last_date(self) -> pd.Timestamp:
        return self.dates[-1]

    @cached_property
    def adj_np(self) -> np.ndarray:
        return self.adj.to_numpy(np.float64)

    @cached_property
    def traded_np(self) -> np.ndarray:
        return ~np.isnan(self.adj_np)

    @cached_property
    def adj_ffill_np(self) -> np.ndarray:
        """Last known price, for valuation."""
        return self.adj.ffill().to_numpy(np.float64)

    @cached_property
    def adj_sig_np(self) -> np.ndarray:
        """Price for signals: forward-filled at most 5 sessions (stale prices are not eligible)."""
        return self.adj.ffill(limit=5).to_numpy(np.float64)

    @cached_property
    def raw_ffill_np(self) -> np.ndarray:
        return self.close.ffill().to_numpy(np.float64)

    @cached_property
    def open_np(self) -> np.ndarray:
        return self.open.to_numpy(np.float64)

    @cached_property
    def close_np(self) -> np.ndarray:
        return self.close.to_numpy(np.float64)

    @cached_property
    def series_np(self) -> np.ndarray:
        return self.series.to_numpy()

    @cached_property
    def vol_np(self) -> np.ndarray:
        return calc.rolling_vol(self.adj_np)

    @cached_property
    def tv_med_np(self) -> np.ndarray:
        tv = self.value.reindex_like(self.adj)
        started = self.adj.notna().cummax()
        return tv.fillna(0).where(started).rolling(126, min_periods=100).median().to_numpy()

    @cached_property
    def dma100_np(self) -> np.ndarray:
        return self.adj.ffill().rolling(100, min_periods=100).mean().to_numpy()

    @cached_property
    def dma200_np(self) -> np.ndarray:
        return self.adj.ffill().rolling(200, min_periods=200).mean().to_numpy()

    @cached_property
    def history_days(self) -> np.ndarray:
        """Trading days with a price so far (eligibility needs 252)."""
        return np.cumsum(self.traded_np, axis=0)

    @cached_property
    def col(self) -> dict:
        return {s: j for j, s in enumerate(self.adj.columns)}

    @cached_property
    def pos(self) -> dict:
        return {d: i for i, d in enumerate(self.dates)}

    def _snaps(self, universe: str = "NIFTY500"):
        """Month-end member snapshots of one stock list, built once and kept."""
        cache = self.__dict__.setdefault("_snap_cache", {})
        if universe not in cache:
            if universe == "NIFTY500":
                tab = self.members
            elif self.universes is not None and universe in set(self.universes.index_name):
                tab = self.universes[self.universes.index_name == universe]
            else:
                raise KeyError(f"Stock list {universe} is not in this data snapshot")
            snaps = {pd.Timestamp(d): frozenset(g.symbol) for d, g in tab.groupby("date")}
            cache[universe] = (snaps, pd.DatetimeIndex(sorted(snaps)))
        return cache[universe]

    @property
    def _member_snaps(self):
        return self._snaps("NIFTY500")

    def members_on(self, t, universe: str = "NIFTY500") -> frozenset:
        """Members of a stock list in force on t (the latest snapshot dated on or before t)."""
        snaps, ds = self._snaps(universe)
        k = ds.searchsorted(pd.Timestamp(t), side="right") - 1
        return snaps[ds[max(k, 0)]]

    @cached_property
    def member_mask(self) -> pd.DataFrame:
        """Daily True/False membership table (for breadth and equal-weight benchmark)."""
        snaps, ds = self._member_snaps
        m = np.zeros(self.adj.shape, bool)
        k = ds.searchsorted(self.dates, side="right") - 1
        for i, kk in enumerate(k):
            for s in snaps[ds[max(kk, 0)]]:
                j = self.col.get(s)
                if j is not None:
                    m[i, j] = True
        return pd.DataFrame(m, self.dates, self.adj.columns)

    @cached_property
    def fmv_2018(self) -> dict:
        """Close on 31 Jan 2018 (grandfathering rule for LTCG)."""
        t = self.adj.loc[:"2018-01-31"]
        if t.empty:
            return {}
        return t.ffill().iloc[-1].to_dict()

    def cash_index(self, dates=None, fixed: float | None = None, fee: float = 0.002) -> pd.Series:
        return calc.cash_index(self.dates if dates is None else dates, self.cash_rates, fee=fee, fixed=fixed)

    @cached_property
    def stops_by_day(self) -> dict:
        out = {}
        for r in self.stops.itertuples():
            out.setdefault(pd.Timestamp(r.exit_day), []).append(r)
        return out

    def etf_panel(self, symbols: list[str]) -> pd.DataFrame:
        """ETF prices on the stock calendar (forward-filled)."""
        return self.etf[symbols].reindex(self.dates).ffill()

    def view(self, i: int) -> "DataView":
        return DataView(self, i)


class DataView:
    """What a strategy may see on signal row i: rows 0..i only. Asking for a later row raises."""

    def __init__(self, md: MarketData, i: int):
        self.md, self.i = md, i
        self.t = md.dates[i]

    def row(self, arr: np.ndarray, i: int | None = None) -> np.ndarray:
        i = self.i if i is None else i
        if i > self.i:
            raise LookAheadError(f"row {i} is after the signal day {self.i}")
        return arr[i]

    def upto(self, df: pd.DataFrame | pd.Series):
        return df.loc[: self.t]
