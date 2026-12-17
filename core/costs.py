"""Zerodha delivery charges (spec 7.1), read from a dated table: data/config/charges.csv.

When a rate changes, add a row with its start date. A trade uses the row in force on its date,
so old backtests keep the old rate. Slippage is a separate setting (it is not a charge).
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CHARGES_CSV = ROOT / "data" / "config" / "charges.csv"


@dataclass(frozen=True)
class ChargeRow:
    stt_buy: float          # fractions, e.g. 0.001 = 0.1%
    stt_sell: float
    txn: float
    sebi: float
    stamp_buy: float
    dp_sell: float          # rupees per scrip per day sold, GST included
    gst: float


# The research engine's charges (kept only to reproduce the dashboard numbers exactly).
LEGACY = ChargeRow(stt_buy=0.001, stt_sell=0.001, txn=0.0000297, sebi=0.000001, stamp_buy=0.00015,
                   dp_sell=15.34, gst=0.18)


@lru_cache(maxsize=4)
def load_table(path: str = str(CHARGES_CSV)) -> pd.DataFrame:
    t = pd.read_csv(path, parse_dates=["start_date"]).sort_values("start_date")
    return t.reset_index(drop=True)


def row_on(date, table: pd.DataFrame | None = None) -> ChargeRow:
    t = load_table() if table is None else table
    r = t[t.start_date <= pd.Timestamp(date)]
    r = (r.iloc[-1] if len(r) else t.iloc[0])
    return ChargeRow(stt_buy=r.stt_buy_pct / 100, stt_sell=r.stt_sell_pct / 100, txn=r.txn_pct / 100,
                     sebi=r.sebi_per_crore / 1e7, stamp_buy=r.stamp_buy_pct / 100, dp_sell=float(r.dp_per_scrip_sell),
                     gst=r.gst_pct / 100)


def charges(value: float, side: str, row: ChargeRow, stt_sell_override: float | None = None,
            stt_buy_override: float | None = None) -> dict[str, float]:
    """Rupee breakdown of one trade. side = 'buy' or 'sell'.
    ETFs: pass their own STT (equity ETF 0.001% sell only; gold / international 0)."""
    if value <= 0:
        return dict(stt=0.0, txn=0.0, sebi=0.0, gst=0.0, stamp=0.0, dp=0.0, total=0.0)
    if side == "buy":
        stt = value * (row.stt_buy if stt_buy_override is None else stt_buy_override)
    else:
        stt = value * (row.stt_sell if stt_sell_override is None else stt_sell_override)
    txn = value * row.txn
    sebi = value * row.sebi
    gst = row.gst * (txn + sebi)          # brokerage is zero for delivery
    stamp = value * row.stamp_buy if side == "buy" else 0.0
    dp = row.dp_sell if side == "sell" else 0.0
    out = dict(stt=stt, txn=txn, sebi=sebi, gst=gst, stamp=stamp, dp=dp)
    out["total"] = sum(out.values())
    return out
