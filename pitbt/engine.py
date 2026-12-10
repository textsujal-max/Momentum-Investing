"""Rs 2 lakh momentum backtest WITHOUT survivorship bias.

Same strategy, costs and tax as backtest/v2_2lakh/engine.py (the OLD engine):
  * Zerodha delivery costs + 0.15% slippage per side, STCG 20% / LTCG 12.5% above Rs 1.25 lakh
  * score = average percentile rank of (12-1 month return / 1y vol) and (6-1 month return / 1y vol)
  * monthly rebalance, max 15 stocks, equal weight, keep a holding while rank <= 30 (buffer)
  * optional trend rule (Nifty 50 below its 200-day average)
  * signal at a month-end close, trades at the NEXT trading day's close

What is new (the fixes):
  1. Universe = Nifty 500 as it was on the signal date (point-in-time), not today's list.
  2. Prices come from NSE bhavcopy, so stocks that later delisted are still there.
  3. If a held stock stops trading for good: sold at last price (merger) or written to zero
     (suspension / bankruptcy). Every event is logged.
  4. Only stocks in the normal EQ series that day can be bought (BE/BZ = trade-for-trade
     on that date are excluded). A stock that did not trade on a day cannot be bought or sold.
"""
import numpy as np
import pandas as pd

from .delisting import ZERO

CAPITAL = 200_000
RF = 0.06
SLIP = 0.0015
DP_CHARGE = 15.34


def trade_cost(value, side):
    """Identical to the OLD engine."""
    stt = 0.001 * value
    exch = 0.0000297 * value; sebi = 0.000001 * value
    gst = 0.18 * (exch + sebi)
    stamp = 0.00015 * value if side == "buy" else 0
    dp = DP_CHARGE if side == "sell" else 0
    return stt + exch + sebi + gst + stamp + dp + SLIP * value


class PITData:
    """Everything the engine may look at, indexed by trading day.

    adj    : split/bonus adjusted close (NaN on days with no trade)
    raw    : actual traded close in rupees (for the Rs 20 penny filter and position sizing)
    series : EQ / BE / BZ on each day
    value  : traded value in rupees
    members: function date -> set of symbols in the universe on that date
    stops  : table from delisting.classify (symbol, last_trade, exit_day, treatment, ...)
    nifty  : Nifty 50 index level (for the trend rule)
    """

    def __init__(self, adj, raw, series, value, members, stops=None, nifty=None, universe_source=None,
                 series_filter=True, exclude=()):
        self.adj = adj.sort_index()
        self.raw = raw.reindex_like(self.adj)
        self.series = series.reindex_like(self.adj)
        self.traded = self.raw.notna()
        self.close = self.adj.ffill()                      # last known price, for valuation
        self.close_sig = self.adj.ffill(limit=5)           # same staleness rule as the OLD engine
        r = self.adj.ffill().pct_change(fill_method=None).where(self.traded).clip(-0.5, 0.5)
        self.vol = r.rolling(252, min_periods=200).std() * np.sqrt(252)
        tv = value.reindex_like(self.adj)
        started = self.traded.cummax()
        self.tv_med = tv.fillna(0).where(started).rolling(126, min_periods=100).median()
        self.members = members
        self.series_filter = series_filter        # True = point-in-time EQ-only filter
        self.exclude = set(exclude)               # e.g. today's BE/BZ list (OLD style, not point-in-time)
        self.universe_source = universe_source or (lambda t: "point-in-time Nifty 500")
        self.stops = stops if stops is not None else pd.DataFrame(columns=["symbol", "exit_day"])
        self.stop_by_day = {}
        for r_ in self.stops.itertuples():
            self.stop_by_day.setdefault(pd.Timestamp(r_.exit_day), []).append(r_)
        self.nifty = nifty.reindex(self.adj.index).ffill() if nifty is not None else None
        self.dma200 = self.nifty.rolling(200).mean() if nifty is not None else None

    def universe(self, t):
        # sorted so results never depend on Python's random set order
        m = sorted(s for s in self.members(t) if s in self.adj.columns and s not in self.exclude)
        if not self.series_filter:
            return pd.Index(m)
        ser = self.series.loc[t, m]
        return pd.Index([s for s in m if ser.get(s) == "EQ"])      # point-in-time T2T/BE/BZ filter

    def scores(self, t, uni):
        """Uses rows up to and including t only (no look-ahead)."""
        i = self.adj.index.get_loc(t)
        if i < 260 or len(uni) == 0:
            return pd.Series(dtype=float)
        p = self.close_sig.iloc[[i - 252, i - 126, i - 21, i]][uni]
        ok = p.notna().all() & (self.raw.iloc[i][uni] > 20) & self.traded.iloc[i][uni]
        r12 = p.iloc[2] / p.iloc[0] - 1; r6 = p.iloc[2] / p.iloc[1] - 1
        vol = self.vol.iloc[i][uni]
        s = ((r12 / vol).rank(pct=True) + (r6 / vol).rank(pct=True)) / 2
        s = s[ok & vol.notna() & (r12 > 0)]
        # stable sort: equal scores are broken alphabetically, so every run gives the same picks
        return s.sort_index().sort_values(ascending=False, kind="mergesort")


def rebalance_dates(idx, freq="monthly"):
    """Last trading day of each period. 'semiannual' = end of May and November, the data
    cut-off months NSE uses for its momentum index reviews."""
    s = pd.Series(idx, index=idx)
    if freq == "weekly":
        return set(s.groupby(idx.to_period("W-FRI")).last().values)
    ends = s.groupby(idx.to_period("M")).last()
    if freq == "quarterly":
        ends = ends[[p.month in (2, 5, 8, 11) for p in ends.index]]
    elif freq == "semiannual":
        ends = ends[[p.month in (5, 11) for p in ends.index]]
    return set(ends.values)


def run(D: PITData, start="2014-01-01", end=None, freq="monthly", topn=15, buffer=2.0, trend="none",
        tax=True, cost=True):
    idx = D.adj.loc[start:end].index
    rdates = rebalance_dates(idx, freq)
    cash = float(CAPITAL); hold = {}            # sym -> [shares, cost_basis, entry_date]
    nav, trades, turnover, realized, events = [], [], [], {}, []
    taxes_paid = costs_total = 0.0
    pending = None
    daily_rf = (1 + RF) ** (1 / 252) - 1

    def book(t, s, g):
        lt = (t - hold_entry[s]).days > 365
        realized.setdefault(t.year, [0.0, 0.0])[1 if lt else 0] += g

    hold_entry = {}
    for k, t in enumerate(idx):
        px = D.close.loc[t]; can = D.traded.loc[t]
        cash *= (1 + daily_rf)
        # 1) delisting events known today (stock's last trade was the previous session)
        for ev in D.stop_by_day.get(t, []):
            s = ev.symbol
            if s not in hold:
                continue
            sh, cb, ed = hold[s]
            last_px = D.adj.at[pd.Timestamp(ev.last_trade), s]
            if ev.treatment == ZERO:
                val = 0.0; c_ = 0.0
            else:
                val = sh * last_px; c_ = trade_cost(val, "sell") if cost else 0
            cash += val - c_; costs_total += c_
            g = val - c_ - cb
            book(t, s, g)
            events.append(dict(date=t.date(), symbol=s, shares=sh, last_trade=pd.Timestamp(ev.last_trade).date(),
                               exit_price=round(last_px, 2) if ev.treatment != ZERO else 0.0, proceeds=round(val - c_),
                               gain=round(g), treatment=ev.treatment, reason=ev.reason))
            trades.append((t.date(), "DELIST-EXIT", s, sh, 0.0 if ev.treatment == ZERO else round(last_px, 2), round(g)))
            hold.pop(s); hold_entry.pop(s, None)
        # 2) execute yesterday's decision at today's close
        if pending is not None:
            target, invest_frac = pending; pending = None
            value_before = cash + sum(sh * px[s] for s, (sh, cb, ed) in hold.items())
            traded = 0.0
            for s in sorted(hold):
                if s not in target and can.get(s, False):
                    sh, cb, ed = hold[s]; val = sh * px[s]
                    c_ = trade_cost(val, "sell") if cost else 0; cash += val - c_; costs_total += c_; traded += val
                    book(t, s, val - c_ - cb)
                    trades.append((t.date(), "SELL", s, sh, round(px[s], 2), round(val - c_ - cb)))
                    hold.pop(s); hold_entry.pop(s, None)
            hv = sum(sh * px[s] for s, (sh, cb, ed) in hold.items())
            max_invest = invest_frac * value_before
            if hv > max_invest * 1.02 and hv > 0:
                f = 1 - max_invest / hv
                for s in list(hold):
                    sh, cb, ed = hold[s]; n = int(sh * f)
                    if n <= 0 or not can.get(s, False):
                        continue
                    val = n * px[s]; c_ = trade_cost(val, "sell") if cost else 0
                    cash += val - c_; costs_total += c_; traded += val
                    book(t, s, val - c_ - cb * n / sh)
                    hold[s] = [sh - n, cb * (sh - n) / sh, ed]
                hv = sum(sh * px[s] for s, (sh, cb, ed) in hold.items())
            new = [s for s in target if s not in hold and can.get(s, False)]
            slot = value_before * invest_frac / topn
            room = max(0.0, max_invest - hv)
            for s in new:
                amt = min(slot, room, cash)
                n = int(amt / (px[s] * 1.003))
                if n <= 0:
                    continue
                val = n * px[s]; c_ = trade_cost(val, "buy") if cost else 0
                cash -= val + c_; costs_total += c_; traded += val; room -= val
                hold[s] = [n, val + c_, t]; hold_entry[s] = t
                trades.append((t.date(), "BUY", s, n, round(px[s], 2), 0))
            turnover.append(traded / value_before / 2 if value_before else 0)
        # 3) year-end tax, same rule as the OLD engine
        if tax and k + 1 < len(idx) and idx[k + 1].year != t.year and t.year in realized:
            st, lt = realized[t.year]
            if st < 0: lt += st; st = 0
            if lt < 0: st = max(0, st + lt); lt = 0
            due = 0.20 * st + 0.125 * max(0, lt - 125000)
            cash -= due; taxes_paid += due
        hv = sum(sh * px[s] for s, (sh, cb, ed) in hold.items())
        nav.append(cash + hv)
        # 4) signal at today's close, traded tomorrow
        if t in rdates and k + 1 < len(idx):
            uni = D.universe(t); sc = D.scores(t, uni)
            ranks = pd.Series(np.arange(1, len(sc) + 1), index=sc.index)
            keep = [s for s in hold if s in ranks.index and ranks[s] <= topn * buffer]
            keep = sorted(keep, key=lambda s: ranks[s])[:topn]
            add = [s for s in sc.index if s not in keep][: topn - len(keep)]
            target = sorted(keep, key=lambda s: ranks[s]) + add
            frac = 1.0
            if trend != "none" and D.nifty is not None and D.nifty.loc[t] < D.dma200.loc[t]:
                frac = 0.0 if trend == "full_cash" else 0.5
            if frac == 0:
                target = []
            pending = (target, frac)
    nav = pd.Series(nav, index=idx)
    yrs = len(idx) / 252
    return dict(nav=nav, trades=trades, turnover=np.sum(turnover) / yrs, costs=costs_total, taxes=taxes_paid,
                holdings=hold, cash=cash, events=pd.DataFrame(events))


def stats(nav, rf=RF):
    nav = nav.dropna(); yrs = (nav.index[-1] - nav.index[0]).days / 365.25
    cagr = (nav.iloc[-1] / nav.iloc[0]) ** (1 / yrs) - 1
    dd = nav / nav.cummax() - 1
    r = nav.pct_change().dropna()
    sharpe = (r.mean() * 252 - rf) / (r.std() * np.sqrt(252))
    return dict(final=nav.iloc[-1] / nav.iloc[0] * CAPITAL, CAGR=cagr, MaxDD=dd.min(), Sharpe=sharpe,
                Vol=r.std() * np.sqrt(252))
