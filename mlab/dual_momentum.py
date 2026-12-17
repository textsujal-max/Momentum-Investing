"""Dual Momentum (Gary Antonacci), adapted for an Indian investor.

The idea in two steps, checked once a month:
  1. Relative momentum: of a few risky assets (e.g. Indian stocks, US stocks, gold),
     pick the one that went up the most over the last 12 months.
  2. Absolute momentum: only hold it if it also beat the safe asset (a liquid fund /
     T-bill) over the same 12 months. If not, the market is in a downtrend: hold the
     safe asset instead.

Rules that keep the numbers honest (same as mlab/engine.py):
  * The decision at a month-end only uses prices up to that day.
  * The trade happens at the close of the NEXT trading day.
  * Every buy and sell pays a cost. Optional Indian capital-gains tax.
Every function is covered by tests in tests/test_dual_momentum.py.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from mlab.engine import rebalance_dates

SAFE = "CASH"

# Approximate average 91-day Treasury-bill yield in India by calendar year (%).
# Source to check against: RBI Handbook of Statistics on Indian Economy, table
# "Treasury bills - yields". Rounded; good enough for a cash asset, not for bond trading.
TBILL_YIELD = {
    2003: 5.0, 2004: 4.7, 2005: 5.4, 2006: 6.3, 2007: 7.2, 2008: 7.9, 2009: 3.6, 2010: 5.5,
    2011: 8.2, 2012: 8.3, 2013: 8.8, 2014: 8.7, 2015: 7.5, 2016: 6.6, 2017: 6.2, 2018: 6.7,
    2019: 6.0, 2020: 3.6, 2021: 3.5, 2022: 5.6, 2023: 6.8, 2024: 6.8, 2025: 5.8, 2026: 5.4,
}


def cash_index(dates: pd.DatetimeIndex, rates: dict[int, float] | None = None,
               constant: float | None = None, fee: float = 0.002) -> pd.Series:
    """Value of ₹1 in a liquid fund, one value per trading day, starting at 1.0.
    Earns the year's T-bill yield minus the fund's fee. `constant` (e.g. 0.065) overrides."""
    rates = rates or TBILL_YIELD
    yearly = np.array([constant if constant is not None else
                       rates.get(d.year, rates[max(k for k in rates if k <= d.year)]) / 100
                       for d in dates]) - fee
    gap = np.diff(dates.values).astype("timedelta64[D]").astype(float)   # calendar days
    growth = np.concatenate([[1.0], (1 + yearly[1:]) ** (gap / 365.0)])
    return pd.Series(np.cumprod(growth), dates, name=SAFE)


def lookback_return(s: pd.Series, t: pd.Timestamp, months: int) -> float:
    """Return from the last price on or before (t - months) to the price on t."""
    s = s.dropna()
    past = s.loc[:t - pd.DateOffset(months=months)]
    if past.empty or t not in s.index:
        return np.nan
    return s.loc[t] / past.iloc[-1] - 1


def momentum_score(s: pd.Series, t: pd.Timestamp, lookbacks: tuple[int, ...]) -> float:
    """Average of the lookback returns (Antonacci uses one lookback: 12 months)."""
    vals = [lookback_return(s, t, m) for m in lookbacks]
    return np.nan if any(np.isnan(vals)) else float(np.mean(vals))


@dataclass
class DMConfig:
    risky: list[str]                          # columns of the price table to choose from
    lookbacks: tuple[int, ...] = (12,)        # months
    top_k: int = 1                            # how many risky assets to hold (1 = classic)
    absolute: bool = True                     # off = relative momentum only, always invested
    cost_per_side: float = 0.001              # ETF: spread + stamp duty + exchange fees
    tax: bool = False
    tax_class: dict = field(default_factory=dict)  # column -> equity | other | debt


def choose(prices: pd.DataFrame, t: pd.Timestamp, cfg: DMConfig) -> tuple[dict[str, float], pd.Series]:
    """Target weights for a signal day, and the momentum scores used to choose."""
    sc = pd.Series({a: momentum_score(prices[a], t, cfg.lookbacks) for a in cfg.risky + [SAFE]})
    risky = sc[cfg.risky].dropna().sort_values(ascending=False)
    hurdle = sc[SAFE]
    w: dict[str, float] = {}
    for a in risky.index[:cfg.top_k]:
        dest = a if (not cfg.absolute or risky[a] > hurdle) else SAFE
        w[dest] = w.get(dest, 0.0) + 1.0 / cfg.top_k
    if not w:                                   # nothing has enough history yet
        w = {SAFE: 1.0}
    return w, sc


# ------------------------------------------------------------------ tax
def tax_due(st_eq: float, lt_eq: float, st_other: float, lt_other: float, debt: float,
            slab: float = 0.30, exemption: float = 125000.0) -> float:
    """One year's capital-gains tax (rules from 23 Jul 2024, simplified):
    listed equity ETFs: short-term (<=12 months) 20%, long-term 12.5% above ₹1.25 lakh;
    gold / international ETFs: short-term at your slab, long-term 12.5%;
    liquid fund: always at your slab. Losses offset gains (short-term losses offset any gain,
    long-term losses only long-term gains). Loss carry-forward is ignored."""
    st = {"eq": st_eq, "other": st_other, "debt": debt}
    lt = {"eq": lt_eq, "other": lt_other}
    st_loss = -sum(v for v in st.values() if v < 0)
    lt_loss = -sum(v for v in lt.values() if v < 0)
    st = {k: max(v, 0.0) for k, v in st.items()}
    lt = {k: max(v, 0.0) for k, v in lt.items()}
    for k in ("other", "eq"):                     # long-term losses: long-term gains only
        use = min(lt_loss, lt[k]); lt[k] -= use; lt_loss -= use
    for k in ("debt", "other", "eq"):             # short-term losses: highest-taxed gains first
        use = min(st_loss, st[k]); st[k] -= use; st_loss -= use
    for k in ("other", "eq"):
        use = min(st_loss, lt[k]); lt[k] -= use; st_loss -= use
    return (0.20 * st["eq"] + slab * (st["other"] + st["debt"])
            + 0.125 * max(0.0, lt["eq"] - exemption) + 0.125 * lt["other"])


# ------------------------------------------------------------------ backtest
@dataclass
class DMResult:
    equity: pd.Series
    log: pd.DataFrame          # one row per signal: date, scores, chosen weights, traded
    costs_paid: float
    taxes_paid: float


def backtest(prices: pd.DataFrame, cfg: DMConfig, start: str | None = None,
             end: str | None = None, capital: float = 200000.0, chooser=None) -> DMResult:
    """prices: daily values, one column per asset, including the SAFE column (cash_index).
    chooser: optional function (prices_so_far, signal_day, cfg) -> (weights, scores). Default is
    Dual Momentum's `choose`; mlab/aaa.py passes Adaptive Asset Allocation's instead."""
    chooser = chooser or choose
    prices = prices.sort_index().ffill()
    idx = prices.index
    cols = list(prices.columns)
    rets = prices.pct_change(fill_method=None).fillna(0.0).to_numpy()
    sig = rebalance_dates(idx, "M")
    need = max(cfg.lookbacks)
    sig = [t for t in sig if t >= idx[0] + pd.DateOffset(months=need)
           and (start is None or t >= pd.Timestamp(start)) and (end is None or t <= pd.Timestamp(end))
           and t < idx[-1]]
    if not sig:
        raise ValueError("Not enough data for a backtest in this date range.")
    pos = {d: i for i, d in enumerate(idx)}
    exec_at = {pos[t] + 1: t for t in sig}
    first = min(exec_at)
    last = len(idx) - 1 if end is None else max(first, idx.searchsorted(pd.Timestamp(end), "right") - 1)

    hold = np.zeros(len(cols))           # rupees in each asset
    basis = np.zeros(len(cols))          # rupees paid (incl. costs) for what is held
    since = [None] * len(cols)           # date of first purchase of the current position
    cash = float(capital)                # only before the first trade
    current: dict[str, float] = {}
    gains = {}                           # year -> [st_eq, lt_eq, st_other, lt_other, debt]
    costs = taxes = 0.0
    eq, log = [], []

    def realise(i: int, amount: float, day: pd.Timestamp):
        """Sell `amount` rupees of asset i: book the gain for tax."""
        frac = amount / hold[i] if hold[i] else 0.0
        g = amount - basis[i] * frac
        basis[i] *= (1 - frac)
        cls = cfg.tax_class.get(cols[i], "debt" if cols[i] == SAFE else "equity")
        long = since[i] is not None and (day - since[i]).days > 365
        row = gains.setdefault(day.year, [0.0] * 5)
        row[{"equity": 1 if long else 0, "other": 3 if long else 2, "debt": 4}[cls]] += g
        return g

    for d in range(first, last + 1):
        day = idx[d]
        if d > first:
            hold *= (1 + rets[d])
        if d in exec_at:
            t = exec_at[d]
            target, sc = chooser(prices.iloc[:d], t, cfg)   # only data up to the signal day
            traded = 0.0
            if target != current:
                total = hold.sum() + cash
                w = np.array([target.get(c, 0.0) for c in cols])
                want = w * total
                sells = np.clip(hold - want, 0, None)
                for i in np.nonzero(sells > 1e-9)[0]:
                    c = sells[i] * cfg.cost_per_side
                    realise(i, sells[i], day)
                    hold[i] -= sells[i]
                    if hold[i] < 1e-6:
                        hold[i] = 0.0; basis[i] = 0.0; since[i] = None
                    cash += sells[i] - c; costs += c; traded += sells[i]
                buys = np.clip(want - hold, 0, None)
                scale = min(1.0, cash / (buys.sum() * (1 + cfg.cost_per_side))) if buys.sum() else 0
                for i in np.nonzero(buys > 1e-9)[0]:
                    amt = buys[i] * scale
                    c = amt * cfg.cost_per_side
                    hold[i] += amt; basis[i] += amt + c
                    if since[i] is None:
                        since[i] = day
                    cash -= amt + c; costs += c; traded += amt
                if cash > 0 and SAFE in cols:          # crumbs from rounding go to cash fund
                    j = cols.index(SAFE)
                    if hold[j] == 0:
                        since[j] = day
                    hold[j] += cash; basis[j] += cash; cash = 0.0
                current = target
            log.append({"signal_date": t, "trade_date": day, "holding": "+".join(sorted(target)),
                        **{f"score_{k}": v for k, v in sc.items()},
                        "traded_%": traded / max(hold.sum() + cash, 1e-9)})
        # tax for the year is paid out of the portfolio on the last trading day of the year
        if cfg.tax and (d == len(idx) - 1 or idx[d + 1].year != day.year) and day.year in gains:
            due = tax_due(*gains.pop(day.year))
            if due > 0:
                tot = hold.sum()
                hold -= hold / tot * due if tot else 0
                basis -= basis / tot * due if tot else 0
                taxes += due
        eq.append(hold.sum() + cash)
    return DMResult(pd.Series(eq, idx[first:last + 1], name="equity"), pd.DataFrame(log), costs, taxes)


def switches_per_year(log: pd.DataFrame) -> float:
    h = log["holding"]
    n = (h != h.shift()).sum() - 1
    years = (log["signal_date"].iloc[-1] - log["signal_date"].iloc[0]).days / 365.25
    return n / years if years > 0 else 0.0


def time_in(log: pd.DataFrame) -> pd.Series:
    """Share of months spent in each holding."""
    return log["holding"].value_counts(normalize=True)
