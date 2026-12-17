"""Indian capital-gains tax for a resident individual (spec section 7.2 and 7.3).

How it works, in plain words:
  * Every purchase is a "lot" (date, units, cost including buy charges). Sales use the oldest
    lots first (FIFO), as Indian depositories do.
  * Gain = sale value - sell charges - lot cost. STT is not deductible (it is in the charges
    but the law does not let you deduct it; we follow the common practice of treating sell
    charges other than STT as deductible - see `deductible` in TaxBook.sell).
  * Gains are grouped by financial year (1 April to 31 March), by short/long term and by asset.
  * Set-off: a short-term loss can reduce short- or long-term gains; a long-term loss can reduce
    only long-term gains. Left-over losses carry forward for 8 financial years in their bucket.
  * Listed shares / equity ETFs: long term after 12 months.
      sold before 23 Jul 2024: STCG 15%, LTCG 10% above Rs 1 lakh (LTCG exempt before 1 Apr 2018)
      sold on/after 23 Jul 2024: STCG 20%, LTCG 12.5% above Rs 1.25 lakh (the higher exemption
      applies to the whole FY 2024-25)
    Shares bought before 1 Feb 2018 use the 31 Jan 2018 price rule (grandfathering) when a
    price for that day is given.
  * Gold ETFs and international ETFs ("other"):
      sold on/after 23 Jul 2024: long term after 12 months at 12.5%, else slab rate
      sold before: long term after 36 months at 20% (indexation ignored - slightly too high),
      else slab rate
  * Liquid fund interest ("debt"): slab rate (taxed each year as it accrues - a simplification).
  * 4% health and education cess on the tax. Surcharge ignored (only above Rs 50 lakh income).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import pandas as pd

RATE_SWITCH = pd.Timestamp("2024-07-23")
LTCG_START = pd.Timestamp("2018-04-01")
GRANDFATHER_BUY_BEFORE = pd.Timestamp("2018-02-01")
CESS = 0.04
CARRY_YEARS = 8


def fy_of(d) -> int:
    """Financial year label = the year it starts. 15 Mar 2025 -> 2024 (FY 2024-25)."""
    d = pd.Timestamp(d)
    return d.year if d.month >= 4 else d.year - 1


def fy_name(fy: int) -> str:
    return f"FY {fy}-{str(fy + 1)[2:]}"


def is_long_term(buy, sell, months: int = 12) -> bool:
    """Held MORE than `months` months. Bought 1 Jan 2024: sold 1 Jan 2025 is short term,
    sold 2 Jan 2025 is long term."""
    return pd.Timestamp(sell) > pd.Timestamp(buy) + pd.DateOffset(months=months)


def bucket_for(asset_class: str, buy, sell) -> str:
    """Which tax bucket one piece of gain falls in. Buckets carry their rate in the name."""
    sell = pd.Timestamp(sell)
    if asset_class == "debt":
        return "st_slab"
    if asset_class == "equity":
        if is_long_term(buy, sell):
            if sell < LTCG_START:
                return "lt_exempt"
            return "lt_eq_10" if sell < RATE_SWITCH else "lt_eq_125"
        return "st_eq_15" if sell < RATE_SWITCH else "st_eq_20"
    # gold / international ETF
    if sell >= RATE_SWITCH:
        return "lt_oth_125" if is_long_term(buy, sell) else "st_slab"
    return "lt_oth_20" if is_long_term(buy, sell, 36) else "st_slab"


def bucket_rate(b: str, slab: float) -> float:
    return {"st_slab": slab, "st_eq_15": 0.15, "st_eq_20": 0.20, "lt_exempt": 0.0, "lt_eq_10": 0.10,
            "lt_eq_125": 0.125, "lt_oth_125": 0.125, "lt_oth_20": 0.20}[b]


def ltcg_exemption(fy: int) -> float:
    return 125000.0 if fy >= 2024 else 100000.0


@dataclass
class FYResult:
    fy: int
    buckets: dict
    tax: float
    exemption_used: float
    st_loss_cf: float
    lt_loss_cf: float


def settle_year(buckets: dict[str, float], fy: int, slab: float, carried: list | None = None,
                cess: float = CESS) -> tuple[float, dict, list, float]:
    """Tax for one financial year.

    buckets: net gain per bucket (may be negative). carried: list of [origin_fy, 'st'|'lt', amount]
    losses from earlier years (amount > 0). Returns (tax, taxable buckets after set-off,
    new carry-forward list, exemption used)."""
    carried = [list(c) for c in (carried or []) if fy - c[0] <= CARRY_YEARS and c[2] > 1e-9]
    pos = {b: max(v, 0.0) for b, v in buckets.items()}
    st_loss = -sum(min(v, 0.0) for b, v in buckets.items() if b.startswith("st"))
    lt_loss = -sum(min(v, 0.0) for b, v in buckets.items() if b.startswith("lt"))
    by_rate = sorted(pos, key=lambda b: -bucket_rate(b, slab))
    st_b = [b for b in by_rate if b.startswith("st")]
    lt_b = [b for b in by_rate if b.startswith("lt") and b != "lt_exempt"]

    def use(loss, targets):
        for b in targets:
            u = min(loss, pos[b]); pos[b] -= u; loss -= u
        return loss

    # this year's losses first, then carried losses (oldest first)
    lt_loss = use(lt_loss, lt_b)
    st_loss = use(st_loss, st_b + lt_b)
    new_cf = []
    for c in sorted(carried, key=lambda c: c[0]):
        left = use(c[2], lt_b) if c[1] == "lt" else use(c[2], st_b + lt_b)
        if left > 1e-9:
            new_cf.append([c[0], c[1], left])
    if st_loss > 1e-9:
        new_cf.append([fy, "st", st_loss])
    if lt_loss > 1e-9:
        new_cf.append([fy, "lt", lt_loss])
    # equity LTCG exemption after set-off (higher rate first)
    ex = ltcg_exemption(fy); used = 0.0
    for b in ("lt_eq_125", "lt_eq_10"):
        if b in pos:
            u = min(ex - used, pos[b]); pos[b] -= u; used += u
    tax = sum(pos[b] * bucket_rate(b, slab) for b in pos) * (1 + cess)
    return tax, pos, new_cf, used


@dataclass
class Lot:
    date: pd.Timestamp
    units: float
    cost_per_unit: float     # includes buy charges


@dataclass
class TaxBook:
    """Lots and realised gains for one investor (shared by every sub-portfolio of a run)."""
    slab: float = 0.30
    cess: float = CESS
    lots: dict = field(default_factory=dict)          # key -> deque[Lot]
    gains: dict = field(default_factory=dict)         # fy -> {bucket: amount}
    carried: list = field(default_factory=list)
    history: list = field(default_factory=list)       # FYResult per settled year
    fmv_2018: object = None                           # callable(symbol) -> price on 31 Jan 2018 or None

    def buy(self, key, date, units: float, cost_total: float):
        if units <= 0:
            return
        self.lots.setdefault(key, deque()).append(Lot(pd.Timestamp(date), units, cost_total / units))

    def units(self, key) -> float:
        return sum(l.units for l in self.lots.get(key, ()))

    def book(self, date, bucket: str, gain: float):
        self.gains.setdefault(fy_of(date), {}).setdefault(bucket, 0.0)
        self.gains[fy_of(date)][bucket] += gain

    def sell(self, key, date, units: float, net_proceeds: float, asset_class: str = "equity",
             symbol: str | None = None) -> float:
        """Sell `units` (FIFO). net_proceeds = sale value minus deductible sell charges.
        Returns the total gain booked."""
        date = pd.Timestamp(date)
        q = self.lots.get(key)
        if not q or units <= 0:
            return 0.0
        held = sum(l.units for l in q)
        units = min(units, held)
        per_unit = net_proceeds / units
        total = 0.0
        left = units
        while left > 1e-9 and q:
            lot = q[0]
            u = min(lot.units, left)
            cost = lot.cost_per_unit
            if (asset_class == "equity" and lot.date < GRANDFATHER_BUY_BEFORE and date >= LTCG_START
                    and self.fmv_2018 is not None):
                fmv = self.fmv_2018(symbol or key)
                if fmv is not None and fmv == fmv:
                    cost = max(cost, min(fmv, per_unit))
            g = u * (per_unit - cost)
            self.book(date, bucket_for(asset_class, lot.date, date), g)
            total += g
            lot.units -= u; left -= u
            if lot.units <= 1e-9:
                q.popleft()
        if not q:
            self.lots.pop(key, None)
        return total

    def write_off(self, key, date, asset_class="equity", symbol=None) -> float:
        """Stock went to zero (suspension, insolvency): book a loss of the full cost."""
        return self.sell(key, date, self.units(key), 0.0, asset_class, symbol)

    def settle(self, fy: int) -> float:
        b = self.gains.pop(fy, {})
        tax, pos, self.carried, used = settle_year(b, fy, self.slab, self.carried, self.cess)
        st_cf = sum(c[2] for c in self.carried if c[1] == "st")
        lt_cf = sum(c[2] for c in self.carried if c[1] == "lt")
        self.history.append(FYResult(fy, b, tax, used, st_cf, lt_cf))
        return tax

    def unrealised_tax(self, prices: dict, date, classes: dict) -> float:
        """'Tax if sold today' on open lots (a note only; not deducted from CAGR).
        prices / classes are keyed like the lots: key -> price, key -> (asset class, symbol)."""
        tmp = TaxBook(slab=self.slab, cess=self.cess, fmv_2018=self.fmv_2018,
                      lots={k: deque(Lot(l.date, l.units, l.cost_per_unit) for l in q) for k, q in self.lots.items()},
                      carried=[list(c) for c in self.carried])
        fy = fy_of(date)
        tmp.gains = {fy: dict(self.gains.get(fy, {}))}
        for k in list(tmp.lots):
            px = prices.get(k)
            if px is None:
                continue
            cls, sym = classes.get(k, ("equity", k))
            tmp.sell(k, date, tmp.units(k), tmp.units(k) * px, cls, sym)
        full = tmp.settle(fy)
        base = TaxBook(slab=self.slab, cess=self.cess, carried=[list(c) for c in self.carried])
        base.gains = {fy: dict(self.gains.get(fy, {}))}
        return full - base.settle(fy)


# ------------------------------------------------------------------ the research engine's rule
def legacy_calendar_tax(st: float, lt: float) -> float:
    """The OLD rule kept only to reproduce dashboard numbers: calendar year, 20% / 12.5% in every
    year, and a long-term loss allowed to reduce short-term gains (not allowed by law)."""
    if st < 0:
        lt += st; st = 0
    if lt < 0:
        st = max(0, st + lt); lt = 0
    return 0.20 * st + 0.125 * max(0, lt - 125000)
