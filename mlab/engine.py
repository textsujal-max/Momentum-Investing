"""The calculation engine: momentum scores, portfolio picks, backtest and statistics.

Rules that keep the numbers honest:
  * A decision on day t only uses prices up to and including day t.
  * Trades happen at the close of the NEXT trading day (t+1), never on day t itself.
  * Every trade pays a cost (brokerage, STT, stamp duty, exchange fees, slippage).
  * Money not in stocks earns a cash rate (like a liquid fund).
Every function here is covered by tests in tests/test_engine.py.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

TD_YEAR, TD_MONTH = 252, 21  # trading days


@dataclass
class Config:
    top_n: int = 15                    # stocks to hold
    score: str = "blend"               # blend | 12-1 | 6M | 3M
    risk_adjusted: bool = False        # divide each return by the stock's volatility
    rebalance: str = "M"               # W (weekly) | 2W | M (monthly) | Q (quarterly)
    buffer: int = 30                   # keep a holding while its rank <= buffer (0 = off)
    above_200dma: bool = True          # only buy stocks above their 200-day average
    min_traded_value_cr: float = 0.0   # median daily traded value, Rs crore (0 = off)
    max_price: float = 0.0             # skip shares costing more than this, Rs (0 = off)
    abs_momentum: bool = False         # only hold if 12M return beats the cash rate
    trend_rule: str = "none"           # none | half | full  (cash when market < 200-day avg)
    trend_ma: int = 200
    trend_check_daily: bool = False    # check the market trend every day, not just at rebalance
    cost_per_side: float = 0.0025      # 0.25% each buy and each sell
    cash_rate: float = 0.065           # yearly return on idle cash
    exclude: frozenset = field(default_factory=frozenset)  # tickers never allowed
    rank_weights: tuple = ()           # weight per rank slot (rank 1 first); empty = equal weight


# Ready-made weighting schemes for 12 holdings (each adds up to 100%)
WEIGHT_SCHEMES = {
    "Equal weight": (),
    "Top 5 get 50%, next 7 get 50%": (0.5 / 5,) * 5 + (0.5 / 7,) * 7,
    "Top 3 get 40%, next 9 get 60%": (0.4 / 3,) * 3 + (0.6 / 9,) * 9,
    "Contrarian: last 5 get 50%, first 7 get 50%": (0.5 / 7,) * 7 + (0.5 / 5,) * 5,
}


def slot_weights(n: int, rank_weights: tuple = ()) -> np.ndarray:
    """Weights for n holdings sorted best rank first. Uses rank_weights when given
    (cut or padded to n, then rescaled to add up to 1), else equal weight."""
    if n == 0:
        return np.zeros(0)
    if not rank_weights:
        return np.full(n, 1 / n)
    w = np.array(list(rank_weights[:n]) + [rank_weights[-1]] * max(0, n - len(rank_weights)), float)
    return w / w.sum()


# ------------------------------------------------------------------ calendars
def rebalance_dates(index: pd.DatetimeIndex, freq: str) -> pd.DatetimeIndex:
    """Last trading day of each period (week, fortnight, month or quarter)."""
    s = pd.Series(index, index=index)
    if freq == "M":
        key = [index.year, index.month]
    elif freq == "Q":
        key = [index.year, index.quarter]
    elif freq in ("W", "2W"):
        iso = index.isocalendar()
        key = [iso.year.values, iso.week.values]
    else:
        raise ValueError(f"unknown rebalance frequency {freq}")
    last = pd.DatetimeIndex(s.groupby(key).max().sort_values().values)
    if freq == "2W":
        last = last[::2]
    # the final period may be incomplete (e.g. today is mid-month): still a valid signal day
    return last


# ------------------------------------------------------------------ signals
def momentum_table(close: pd.DataFrame, t: pd.Timestamp, volume: pd.DataFrame | None = None,
                   cash_rate: float = 0.065) -> pd.DataFrame:
    """All momentum measures for every ticker, using data up to day t only."""
    px = close.loc[:t]
    if len(px) <= TD_YEAR:
        return pd.DataFrame()
    p = px.ffill(limit=5)
    now, m1 = p.iloc[-1], p.iloc[-1 - TD_MONTH]
    m3, m6, m12 = p.iloc[-1 - 3 * TD_MONTH], p.iloc[-1 - 6 * TD_MONTH], p.iloc[-1 - TD_YEAR]
    dret = px.iloc[-TD_YEAR - 1:].pct_change(fill_method=None).iloc[1:]
    vol = dret.std() * np.sqrt(TD_YEAR)
    hi52 = px.iloc[-TD_YEAR:].max()
    out = pd.DataFrame({
        "price": now,
        "ret_12_1": m1 / m12 - 1,
        "ret_12m": now / m12 - 1,
        "ret_6m": now / m6 - 1,
        "ret_3m": now / m3 - 1,
        "vol_1y": vol,
        "dma200": p.iloc[-200:].mean(),
        "pct_from_52w_high": now / hi52 - 1,
        "valid_days": dret.notna().sum(),
    })
    out["above_200dma"] = out["price"] > out["dma200"]
    out["beats_cash_12m"] = out["ret_12m"] > cash_rate
    if volume is not None:
        tv = (px * volume.loc[:t].reindex(columns=px.columns)).iloc[-60:]
        out["traded_value_cr"] = tv.median() / 1e7
    out = out[(out["valid_days"] >= 200) & out[["ret_12_1", "ret_6m", "ret_3m", "price"]].notna().all(axis=1)]
    return out


def score_table(tab: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """Turn returns into one Momentum Score (0-100, higher is stronger) and apply filters."""
    if tab.empty:
        return tab.assign(score=[], rank=[], eligible=[])
    tab = tab.copy()
    cols = {"12-1": ["ret_12_1"], "6M": ["ret_6m"], "3M": ["ret_3m"],
            "blend": ["ret_12_1", "ret_6m", "ret_3m"]}[cfg.score]
    ranks = []
    for c in cols:
        x = tab[c] / tab["vol_1y"] if cfg.risk_adjusted else tab[c]
        ranks.append(x.rank(pct=True) * 100)
    tab["score"] = sum(ranks) / len(ranks)
    ok = ~tab.index.isin(list(cfg.exclude))
    if cfg.above_200dma:
        ok &= tab["above_200dma"]
    if cfg.abs_momentum:
        ok &= tab["beats_cash_12m"]
    if cfg.max_price > 0:
        ok &= tab["price"] <= cfg.max_price
    if cfg.min_traded_value_cr > 0 and "traded_value_cr" in tab:
        ok &= tab["traded_value_cr"].fillna(0) >= cfg.min_traded_value_cr
    tab["eligible"] = ok
    tab = tab.sort_values(["eligible", "score"], ascending=[False, False])
    tab["rank"] = np.where(tab["eligible"], np.arange(1, len(tab) + 1), np.nan)
    return tab


def pick(scored: pd.DataFrame, cfg: Config, held: list[str] | None = None) -> list[str]:
    """Top N eligible names. With a buffer, a current holding is kept while its rank <= buffer."""
    elig = scored[scored["eligible"]]
    held = held or []
    keep = []
    if cfg.buffer and cfg.buffer > cfg.top_n:
        keep = [h for h in held if h in elig.index and elig.at[h, "rank"] <= cfg.buffer]
        keep = sorted(keep, key=lambda h: elig.at[h, "rank"])[: cfg.top_n]
    new = [s for s in elig.index if s not in keep][: cfg.top_n - len(keep)]
    return keep + new


def market_uptrend(bench: pd.Series, ma: int = 200) -> pd.Series:
    """True on days the benchmark closes above its moving average."""
    b = bench.ffill()
    return (b > b.rolling(ma, min_periods=ma).mean()).reindex(bench.index).fillna(True)


def exposure_for(uptrend: bool, rule: str) -> float:
    if uptrend or rule == "none":
        return 1.0
    return {"half": 0.5, "full": 0.0}[rule]


# ------------------------------------------------------------------ backtest
@dataclass
class Result:
    equity: pd.Series          # daily portfolio value
    exposure: pd.Series        # daily share of money in stocks (0..1)
    holdings: pd.DataFrame     # one row per rebalance: date, picks, exposure, turnover
    costs_paid: float


def backtest(close: pd.DataFrame, bench: pd.Series, cfg: Config, start: str | None = None,
             end: str | None = None, capital: float = 200000.0,
             volume: pd.DataFrame | None = None) -> Result:
    close = close.sort_index()
    idx = close.index
    bench = bench.reindex(idx).ffill()
    trend = market_uptrend(bench, cfg.trend_ma)
    rets = close.ffill().pct_change(fill_method=None).fillna(0.0).to_numpy()
    rf_d = (1 + cfg.cash_rate) ** (1 / TD_YEAR) - 1

    sig = rebalance_dates(idx, cfg.rebalance)
    sig = sig[sig >= idx[TD_YEAR]]                      # need one year of history
    if start:
        sig = sig[sig >= pd.Timestamp(start)]
    if end:
        sig = sig[sig <= pd.Timestamp(end)]
    sig = sig[sig < idx[-1]]                           # need a next day to trade
    if len(sig) == 0:
        raise ValueError("Not enough data for a backtest in this date range.")
    pos = {d: i for i, d in enumerate(idx)}
    exec_at = {pos[d] + 1: d for d in sig}             # trade the day after the signal
    first = min(exec_at)
    last = len(idx) - 1 if end is None else max(first, idx.searchsorted(pd.Timestamp(end), "right") - 1)

    cols = list(close.columns)
    col_i = {c: i for i, c in enumerate(cols)}
    hold = np.zeros(len(cols))
    cash = capital
    picks: list[str] = []
    expo = 0.0
    eq, ex, log, costs = [], [], [], 0.0

    def trade_to(w: np.ndarray):
        nonlocal hold, cash, costs
        total = hold.sum() + cash
        traded = np.abs(w * total - hold).sum()
        c = traded * cfg.cost_per_side
        costs += c
        total -= c
        hold = w * total
        cash = total - hold.sum()
        return traded / max(total, 1e-9)

    for d in range(first, last + 1):
        if d > first:
            hold = hold * (1 + rets[d])
            cash = cash * (1 + rf_d)
        if d in exec_at:
            t = exec_at[d]
            scored = score_table(momentum_table(close, t, volume, cfg.cash_rate), cfg)
            picks = pick(scored, cfg, picks)
            picks = sorted(picks, key=lambda p: scored.at[p, "rank"])   # best rank first
            expo = exposure_for(bool(trend.iloc[d - 1]), cfg.trend_rule)
            sw = slot_weights(len(picks), cfg.rank_weights)
            w = np.zeros(len(cols))
            if picks:
                w[[col_i[p] for p in picks]] = expo * sw
            turn = trade_to(w)
            log.append({"signal_date": t, "trade_date": idx[d], "exposure": expo,
                        "picks": picks, "n": len(picks), "turnover": turn})
        elif cfg.trend_check_daily and cfg.trend_rule != "none" and picks:
            new = exposure_for(bool(trend.iloc[d - 1]), cfg.trend_rule)
            if new != expo:
                expo = new
                w = np.zeros(len(cols))
                w[[col_i[p] for p in picks]] = expo * sw
                trade_to(w)
        total = hold.sum() + cash
        eq.append(total)
        ex.append(hold.sum() / total if total else 0.0)
    dates = idx[first:last + 1]
    return Result(pd.Series(eq, dates, name="equity"), pd.Series(ex, dates, name="exposure"),
                  pd.DataFrame(log), costs)


def benchmark_equity(bench: pd.Series, dates: pd.DatetimeIndex, capital: float = 200000.0) -> pd.Series:
    b = bench.reindex(dates).ffill()
    return b / b.iloc[0] * capital


# ------------------------------------------------------------------ statistics
def drawdown(equity: pd.Series) -> pd.Series:
    return equity / equity.cummax() - 1


def stats(equity: pd.Series, cash_rate: float = 0.065) -> dict:
    """Headline numbers from a daily value series."""
    equity = equity.dropna()
    r = equity.pct_change().dropna()
    days = (equity.index[-1] - equity.index[0]).days
    years = days / 365.25
    cagr = (equity.iloc[-1] / equity.iloc[0]) ** (1 / years) - 1 if years > 0 else np.nan
    vol = r.std() * np.sqrt(TD_YEAR)
    down = r[r < 0].std() * np.sqrt(TD_YEAR)
    dd = drawdown(equity)
    # longest time spent below a previous peak
    under = dd < 0
    grp = (~under).cumsum()
    longest = 0
    if under.any():
        spans = equity.index.to_series()[under].groupby(grp[under]).agg(["first", "last"])
        longest = int((spans["last"] - spans["first"]).dt.days.max())
    yearly = equity.resample("YE").last().pct_change()
    yearly.iloc[0] = equity.resample("YE").last().iloc[0] / equity.iloc[0] - 1
    monthly = equity.resample("ME").last().pct_change().dropna()
    return {
        "Start value": equity.iloc[0],
        "End value": equity.iloc[-1],
        "Total return": equity.iloc[-1] / equity.iloc[0] - 1,
        "CAGR": cagr,
        "Volatility": vol,
        "Sharpe": (r.mean() * TD_YEAR - cash_rate) / vol if vol else np.nan,
        "Sortino": (r.mean() * TD_YEAR - cash_rate) / down if down else np.nan,
        "Max drawdown": dd.min(),
        "Max drawdown date": dd.idxmin(),
        "Longest underwater (days)": longest,
        "Calmar": cagr / abs(dd.min()) if dd.min() < 0 else np.nan,
        "Best year": yearly.max(),
        "Worst year": yearly.min(),
        "% months positive": (monthly > 0).mean(),
    }


def yearly_returns(curves: dict[str, pd.Series]) -> pd.DataFrame:
    out = {}
    for k, e in curves.items():
        ye = e.resample("YE").last()
        y = ye.pct_change()
        y.iloc[0] = ye.iloc[0] / e.iloc[0] - 1
        out[k] = y
    df = pd.DataFrame(out)
    df.index = df.index.year
    return df


# ------------------------------------------------------------------ portfolio
def build_orders(picks: list[str], prices: pd.Series, capital: float, exposure: float = 1.0,
                 current: dict[str, int] | None = None, rank_weights: tuple = ()) -> pd.DataFrame:
    """Whole-share portfolio for the given capital (picks in rank order), and the trades to get there."""
    current = current or {}
    n = len(picks)
    budget = capital * exposure
    alloc = dict(zip(picks, slot_weights(n, rank_weights) * budget))
    tgt = {}
    for p in picks:
        tgt[p] = int(alloc[p] // prices[p])
    # use leftover cash: add one share at a time to the most under-weight name that fits
    spent = sum(tgt[p] * prices[p] for p in picks)
    left = budget - spent
    while picks:
        gap = {p: alloc[p] - tgt[p] * prices[p] for p in picks if prices[p] <= left}
        if not gap:
            break
        best = max(gap, key=gap.get)
        if gap[best] < prices[best] / 2:
            break
        tgt[best] += 1
        left -= prices[best]
    names = sorted(set(picks) | set(current))
    rows = []
    for s in names:
        px = float(prices.get(s, np.nan))
        have, want = int(current.get(s, 0)), int(tgt.get(s, 0))
        rows.append({"Ticker": s, "Price": px, "Current qty": have, "Target qty": want,
                     "Trade qty": want - have, "Action": "BUY" if want > have else "SELL" if want < have else "HOLD",
                     "Target value": want * px})
    df = pd.DataFrame(rows)
    if not df.empty:
        df["Weight %"] = df["Target value"] / capital * 100
    return df
