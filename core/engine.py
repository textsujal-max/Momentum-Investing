"""The day-by-day simulation of a real Zerodha account (spec sections 6, 7, 8 and 9).

Whole shares, real cash, real charges, trades only on days a stock actually traded.
No vectorised shortcut: it would hide cash drag, rounding and costs.

Order of work on each trading day (6.2):
  1. liquid-fund growth on cash
  2. delisting exits (sold at last price, or written to zero)
  3. yesterday's orders are executed at today's price (sells, then trims, then buys)
     plus daily control exits (trailing stop, daily trend check)
  4. on the last trading day of the financial year: pay the year's tax
  5. record value, cash, exposure
  6. on a signal day: regime, universe, scores, target -> orders for tomorrow

`run(cfg, md)` is the only entry point the app uses. It never touches the network.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from core import calc, costs, regime as R, strategies as S, tax as T
from core.config import ETF, STOCK, RunConfig, default_config
from core.data import CASH, MarketData

LEGACY_RF = 0.06
LEGACY_SLIP = 0.0015
ZERO = "zero (-100%)"


# =============================================================================== instruments
@dataclass
class Panel:
    """Prices of everything a book may hold, on the stock trading calendar."""
    dates: pd.DatetimeIndex
    symbols: list
    adj: np.ndarray            # adjusted close, NaN = no trade
    adj_ff: np.ndarray         # last known adjusted price (valuation)
    ratio: np.ndarray          # raw / adjusted price (whole raw shares); 1 for ETFs
    open_adj: np.ndarray       # next-open execution price in adjusted terms
    tax_class: list            # equity | other
    stt_sell: list             # None = charges table; else fraction
    stt_buy: list
    is_etf: np.ndarray
    fractional: np.ndarray     # sleeves (baskets) can be bought in fractions
    n_stocks: int = 0

    @property
    def col(self):
        return {s: j for j, s in enumerate(self.symbols)}


def etf_columns(md: MarketData, names: list[str], sleeves: dict | None = None) -> dict:
    """Arrays for ETF / sleeve columns on the stock calendar."""
    sleeves = sleeves or {}
    px = {}
    for n in names:
        if n in sleeves:
            px[n] = sleeves[n].reindex(md.dates).ffill()
        else:
            px[n] = md.etf[n].reindex(md.dates).ffill()
    df = pd.DataFrame(px, index=md.dates)
    info = md.etf_info
    tc, ss, sb = [], [], []
    for n in names:
        if n in sleeves:
            tc.append("equity"); ss.append(0.0); sb.append(0.0)       # sleeve costs are inside its NAV
        else:
            tc.append(info.loc[n, "tax_class"] if n in info.index else "equity")
            ss.append(float(info.loc[n, "stt_sell_pct"]) / 100 if n in info.index else 0.00001)
            sb.append(0.0)
    return dict(df=df, tax_class=tc, stt_sell=ss, stt_buy=sb, fractional=[n in sleeves for n in names])


def make_panel(md: MarketData, cfg: RunConfig, etfs: list[str], sleeves: dict | None = None,
               with_stocks: bool = True) -> Panel:
    ecols = etf_columns(md, etfs, sleeves) if etfs else None
    parts_adj, parts_ff, parts_ratio, parts_open = [], [], [], []
    syms, tcl, ss, sb, is_etf, frac = [], [], [], [], [], []
    n_st = 0
    if with_stocks:
        n_st = md.adj.shape[1]
        a = md.adj_np
        parts_adj.append(a); parts_ff.append(md.adj_ff_np if hasattr(md, "adj_ff_np") else md.adj_ffill_np)
        if cfg.legacy:
            ratio = np.ones_like(a)
        else:
            with np.errstate(invalid="ignore", divide="ignore"):
                ratio = pd.DataFrame(md.close_np / a).ffill().bfill().to_numpy()
            ratio = np.nan_to_num(ratio, nan=1.0)
        parts_ratio.append(ratio)
        with np.errstate(invalid="ignore", divide="ignore"):
            parts_open.append(md.open_np / ratio)
        syms += list(md.adj.columns)
        tcl += ["equity"] * n_st; ss += [None] * n_st; sb += [None] * n_st
        is_etf += [False] * n_st; frac += [False] * n_st
    if ecols:
        e = ecols["df"].to_numpy(float)
        parts_adj.append(e); parts_ff.append(e); parts_ratio.append(np.ones_like(e)); parts_open.append(e)
        syms += list(ecols["df"].columns)
        tcl += ecols["tax_class"]; ss += ecols["stt_sell"]; sb += ecols["stt_buy"]
        is_etf += [True] * e.shape[1]; frac += ecols["fractional"]
    return Panel(md.dates, syms, np.hstack(parts_adj), np.hstack(parts_ff), np.hstack(parts_ratio),
                 np.hstack(parts_open), tcl, ss, sb, np.array(is_etf), np.array(frac), n_st)


# =============================================================================== results
@dataclass
class Result:
    cfg: RunConfig
    nav: pd.Series
    cash: pd.Series
    invested: pd.Series
    holdings_count: pd.Series
    trades: pd.DataFrame
    events: pd.DataFrame
    tax_years: pd.DataFrame
    charges_paid: float
    tax_paid: float
    turnover: float
    regime: pd.Series                       # label on each day (known that day)
    signals: list = field(default_factory=list)   # per signal day: date, regime, target, scores head
    final_holdings: pd.DataFrame | None = None
    unrealised_tax: float = 0.0
    sub_navs: dict = field(default_factory=dict)  # G halves / tranches
    control_fires: dict = field(default_factory=dict)
    live: list = field(default_factory=list)


# =============================================================================== one portfolio
class Book:
    def __init__(self, bid: str, cfg: RunConfig, md: MarketData, panel: Panel, capital: float,
                 taxbook: T.TaxBook, ctx: "Context", kind: str, schedule: set):
        self.bid, self.cfg, self.md, self.P = bid, cfg, md, panel
        self.cash = float(capital)
        self.units: dict[int, float] = {}
        self.peak_px: dict[int, float] = {}
        self.entry: dict[int, pd.Timestamp] = {}
        self.legacy_cb: dict[int, float] = {}
        self.taxbook, self.ctx, self.kind, self.schedule = taxbook, ctx, kind, schedule
        self.pending = None
        self.stop_sells: list[int] = []
        self.nav, self.cash_hist, self.inv_hist, self.cnt_hist = [], [], [], []
        self.trades, self.events, self.signals = [], [], []
        self.charges_paid = 0.0
        self.traded_value = 0.0
        self.last_f = 1.0
        self.brake_on = False
        self.peak_nav = capital
        self.legacy_real: dict[int, list] = {}
        self.fires = {"trailing_stop": 0, "own_trend_exit": 0, "vol_target": 0, "dd_brake": 0, "daily_trend_cut": 0,
                      "sector_cap": 0}
        self.cash_interest_fy = 0.0

    # ----------------------------------------------------------------- valuation
    def holdings_value(self, i: int) -> float:
        a = self.P.adj_ff[i]
        return float(sum(u * a[c] for c, u in self.units.items()))

    def value(self, i: int) -> float:
        return self.cash + self.holdings_value(i)

    def can_trade(self, i: int, c: int) -> bool:
        return not np.isnan(self.P.adj[i, c])

    def _exec_px(self, i: int, c: int) -> float:
        if self.cfg.execution == "next_open" and not self.P.is_etf[c]:
            o = self.P.open_adj[i, c]
            if o > 0 and np.isfinite(o):
                return float(o)
        return float(self.P.adj[i, c])

    def _slip(self, c):
        if self.cfg.legacy or not self.cfg.costs:
            return 0.0
        return self.cfg.slippage_etf if self.P.is_etf[c] else self.cfg.slippage_stock

    def _charges(self, i, c, value, side) -> tuple[float, float]:
        """(total charges, STT part)."""
        if not self.cfg.costs or value <= 0:
            return 0.0, 0.0
        if self.cfg.legacy:
            ch = costs.charges(value, side, costs.LEGACY)
            return ch["total"] + LEGACY_SLIP * value, ch["stt"]
        row = self.ctx.charge_row(i)
        if self.P.fractional[c]:            # factor sleeve switch: flat extra cost per side
            v = value * self.cfg.sleeve_extra_cost
            return v, 0.0
        ch = costs.charges(value, side, row, stt_sell_override=self.P.stt_sell[c], stt_buy_override=self.P.stt_buy[c])
        return ch["total"], ch["stt"]

    # ----------------------------------------------------------------- trading primitives
    def sell(self, i: int, c: int, units: float | None = None, why: str = "SELL") -> float:
        """Sell `units` (adjusted units; None = all). Returns cash raised."""
        held = self.units.get(c, 0.0)
        if held <= 0 or not self.can_trade(i, c):
            return 0.0
        units = held if units is None else min(units, held)
        if not self.P.fractional[c]:
            r = self.P.ratio[i, c]
            n_raw = np.floor(units / r + 1e-9) if units < held - 1e-9 else round(held / r)
            units = held if units >= held - 1e-9 else n_raw * r
        if units <= 1e-12:
            return 0.0
        px = self._exec_px(i, c) * (1 - self._slip(c))
        val = units * px
        ch, stt = self._charges(i, c, val, "sell")
        self.cash += val - ch
        self.charges_paid += ch
        self.traded_value += val
        gain = self._book_gain(i, c, units, held, val, ch, stt)
        self.units[c] = held - units
        if self.units[c] <= 1e-9:
            self._close(c)
        self.trades.append((self.P.dates[i], self.bid, why, self.P.symbols[c], round(units / self.P.ratio[i, c], 4),
                            round(px * self.P.ratio[i, c], 2), round(val), round(ch, 2), round(gain)))
        return val - ch

    def _close(self, c):
        self.units.pop(c, None); self.peak_px.pop(c, None); self.entry.pop(c, None)
        self.legacy_cb.pop(c, None)

    def _book_gain(self, i, c, units, held, val, ch, stt) -> float:
        t = self.P.dates[i]
        if self.cfg.legacy:
            cb = self.legacy_cb.get(c, 0.0)
            part = cb * units / held
            self.legacy_cb[c] = cb - part
            g = val - ch - part
            lt = (t - self.entry[c]).days > 365
            self.ctx.legacy_gains.setdefault(t.year, [0.0, 0.0])[1 if lt else 0] += g
            return g
        if not self.cfg.tax:
            return 0.0
        sym = self.P.symbols[c]
        return self.taxbook.sell((self.bid, c), t, units, val - (ch - stt), self.P.tax_class[c], sym)

    def buy(self, i: int, c: int, budget: float, why: str = "BUY") -> float:
        """Buy whole shares worth at most `budget` (and at most the cash available)."""
        if budget <= 0 or not self.can_trade(i, c):
            return 0.0
        budget = min(budget, self.cash)
        px = self._exec_px(i, c) * (1 + self._slip(c))
        if self.P.fractional[c]:
            units = budget / (px * (1 + self.cfg.sleeve_extra_cost if self.cfg.costs else 1))
        else:
            r = self.P.ratio[i, c]
            n_raw = calc.floor_shares(budget, px * r)
            units = n_raw * r
        if units <= 0:
            return 0.0
        val = units * px
        ch, _ = self._charges(i, c, val, "buy")
        if val + ch > self.cash + 1e-6:
            return 0.0
        self.cash -= val + ch
        self.charges_paid += ch
        self.traded_value += val
        if c not in self.units:
            self.entry[c] = self.P.dates[i]
            self.peak_px[c] = self.P.adj_ff[i, c]
        self.units[c] = self.units.get(c, 0.0) + units
        if self.cfg.legacy:
            self.legacy_cb[c] = self.legacy_cb.get(c, 0.0) + val + ch
        elif self.cfg.tax:
            self.taxbook.buy((self.bid, c), self.P.dates[i], units, val + ch)
        self.trades.append((self.P.dates[i], self.bid, why, self.P.symbols[c], round(units / self.P.ratio[i, c], 4),
                            round(px * self.P.ratio[i, c], 2), round(val), round(ch, 2), 0))
        return val + ch

    def raise_cash(self, i: int, amount: float, why: str = "RAISE") -> float:
        """Raise `amount` rupees (tax bill, core-satellite reset) by selling from the largest
        holdings first, so few positions are touched (each sale costs a Rs 15.34 DP charge)."""
        got = 0.0
        a = self.P.adj_ff[i]
        for _ in range(len(self.units) + 1):
            need = amount - got
            if need <= 0.5:
                break
            live = [c for c in self.units if self.can_trade(i, c)]
            if not live:
                break
            c = max(live, key=lambda c: self.units[c] * a[c])
            val = self.units[c] * a[c]
            want = (need + 20) * 1.01 + (self.P.ratio[i, c] * a[c] if not self.P.fractional[c] else 0)
            got += self.sell(i, c, None if want >= val else want / a[c], why)
        return got

    def invest_pro_rata(self, i: int, amount: float, why: str = "TOPUP"):
        hv = self.holdings_value(i)
        if amount <= 0:
            return
        if hv <= 0:
            return
        a = self.P.adj_ff[i]
        for c in sorted(self.units):
            self.buy(i, c, amount * self.units[c] * a[c] / hv, why)

    # ----------------------------------------------------------------- daily steps
    def grow_cash(self, i: int, gap_days: float, rate: float):
        if self.cfg.legacy:
            self.cash *= 1 + ((1 + LEGACY_RF) ** (1 / 252) - 1)
            return
        if self.cash > 0 and gap_days > 0:
            g = self.cash * ((1 + rate) ** (gap_days / 365.0) - 1)
            self.cash += g
            if self.cfg.tax and self.cfg.tax_cash_interest:
                self.taxbook.book(self.P.dates[i], "st_slab", g)

    def delistings(self, i: int):
        t = self.P.dates[i]
        for ev in self.md.stops_by_day.get(t, []):
            c = self.P.col.get(ev.symbol) if not hasattr(self, "_col") else self._col.get(ev.symbol)
            if c is None or c not in self.units:
                continue
            units = self.units[c]
            lt_i = self.md.pos.get(pd.Timestamp(ev.last_trade))
            last_px = self.P.adj[lt_i, c] if lt_i is not None else self.P.adj_ff[i, c]
            if ev.treatment == ZERO:
                val, ch, stt = 0.0, 0.0, 0.0
            else:
                val = units * last_px
                ch, stt = self._charges(i, c, val, "sell")
            self.cash += val - ch
            self.charges_paid += ch
            g = self._book_gain(i, c, units, units, val, ch, stt)
            self._close(c)
            self.events.append(dict(date=t.date(), book=self.bid, symbol=ev.symbol, treatment=ev.treatment,
                                    reason=ev.reason, proceeds=round(val - ch), gain=round(g)))
            self.trades.append((t, self.bid, "DELIST-EXIT", ev.symbol, round(units / self.P.ratio[i, c], 4),
                                0.0 if ev.treatment == ZERO else round(last_px * self.P.ratio[i, c], 2), round(val),
                                round(ch, 2), round(g)))

    def execute(self, i: int):
        """Carry out the orders decided at yesterday's close."""
        for c in self.stop_sells:
            if c in self.units:
                self.sell(i, c, None, "STOP")
        self.stop_sells = []
        if self.pending is None:
            return
        order, self.pending = self.pending, None
        if order["type"] == "cut":
            self._exposure_cut(i, order["f"])
            return
        if self.kind == "stock":
            self._execute_stock(i, order)
        else:
            self._execute_weights(i, order)

    def _min_trade(self, V):
        if self.cfg.legacy:
            return 0.0
        return max(self.cfg.min_trade_rs, self.cfg.min_trade_pct * V)

    def _exposure_cut(self, i, f):
        V = self.value(i)
        hv = self.holdings_value(i)
        if hv > f * V * 1.02 and hv > 0:
            frac = 1 - f * V / hv
            for c in sorted(self.units):
                if self.P.is_etf[c] and self.kind == "stock":
                    continue
                self.sell(i, c, self.units[c] * frac, "CUT")
        self.last_f = f

    def _execute_stock(self, i, order):
        target, f, fixed = order["target"], order["f"], order["fixed"]
        a = self.P.adj_ff[i]
        V = self.value(i)
        slots = {c: w * V for c, w in order["slots"].items()}
        mt = self._min_trade(V)
        tset = set(target)
        # 1) sells: stocks not in the target list (ETF sleeves handled below)
        for c in sorted(self.units):
            if not self.P.is_etf[c] and c not in tset:
                self.sell(i, c, None, "SELL")
        hv = sum(u * a[c] for c, u in self.units.items() if not self.P.is_etf[c])
        max_invest = f * V
        # 2) exposure cut / trims
        if hv > max_invest * 1.02 and hv > 0:
            frac = 1 - max_invest / hv
            for c in sorted(self.units):
                if self.P.is_etf[c]:
                    continue
                if self.cfg.legacy or self.units[c] * a[c] * frac >= mt:
                    self.sell(i, c, self.units[c] * frac, "CUT")
        if not self.cfg.legacy and self.cfg.reweight in ("trim", "full"):
            for c in sorted(self.units):
                if self.P.is_etf[c] or c not in slots:
                    continue
                v = self.units[c] * a[c]
                lim = slots[c] * (1.5 if self.cfg.reweight == "trim" else 1.0)
                if v > lim and v - slots[c] >= mt:
                    self.sell(i, c, (v - slots[c]) / a[c], "TRIM")
        # fixed-weight sleeves (gold & cash control): sell down if above target
        for c, w in fixed.items():
            v = self.units.get(c, 0.0) * a[c]
            if v - w * V > mt and c in self.units:
                self.sell(i, c, (v - w * V) / a[c], "SLEEVE")
        for c in sorted(self.units):
            if self.P.is_etf[c] and c not in fixed:
                self.sell(i, c, None, "SLEEVE")
        hv = sum(u * a[c] for c, u in self.units.items() if not self.P.is_etf[c])
        room = max(0.0, max_invest - hv)
        # 3) buys: new names in rank order; restore/top-up kept names when exposure rose
        new = [c for c in target if c not in self.units]
        if self.cfg.legacy:
            new = [c for c in new if self.can_trade(i, c)]
            for c in new:
                amt = min(slots[c], room, self.cash)
                got = self.buy(i, c, amt) if amt > 0 else 0.0
                if got:
                    room -= self.units[c] * self.P.adj[i, c]
            return
        queue = list(new)
        if self.cfg.expensive_rule == "next_stock":
            queue += [c for c in order.get("reserve", []) if c not in self.units and c not in queue]
        bought = 0
        need = len(new)
        unaffordable = []
        for c in queue:
            if bought >= need and c not in new:
                break
            if not self.can_trade(i, c):
                continue
            slot = slots.get(c, slots.get("_default", 0.0))
            amt = min(slot, room, self.cash)
            if amt <= 0 or amt < min(mt, 0.5 * slot):      # opening a position: only skip crumbs
                continue
            spent = self.buy(i, c, amt)
            if spent:
                room -= spent
                bought += 1
            elif c in new:
                unaffordable.append(c)                    # one share costs more than the slot
        if self.cfg.expensive_rule == "spread" and unaffordable:
            room -= self._spread(i, [c for c in target if c in self.units], room, mt)
        if f > self.last_f + 1e-9 or self.cfg.reweight == "full":
            for c in target:
                if c in self.units and c not in new:
                    gap = slots[c] - self.units[c] * a[c]
                    amt = min(gap, room, self.cash)
                    if amt >= mt:
                        room -= self.buy(i, c, amt, "RESTORE")
        for c, w in fixed.items():
            gap = w * V - self.units.get(c, 0.0) * a[c]
            if gap >= mt:
                self.buy(i, c, min(gap, self.cash), "SLEEVE")
        self.last_f = f

    def _spread(self, i, holders, room, mt) -> float:
        """Expensive-share rule "spread": the money of a slot whose single share is too dear is shared
        equally among the stocks we hold (best-ranked first). Each top-up must be at least the minimum
        trade size, so a small amount goes to fewer stocks instead of many crumbs. Returns money spent."""
        money = min(room, self.cash)
        if not holders or money < mt:
            return 0.0
        k = max(1, min(len(holders), int(money // max(mt, 1.0))))
        each = money / k
        spent = 0.0
        for c in holders[:k]:
            spent += self.buy(i, c, min(each, self.cash), "TOPUP")
        return spent

    def _execute_weights(self, i, order):
        """ETF / sleeve strategies (6.5): an asset is traded only when its TARGET weight moved by at
        least 5 points since the last rebalance, or it enters / leaves. Drift alone is not traded."""
        w = order["weights"]
        a = self.P.adj_ff[i]
        V = self.value(i)
        last = getattr(self, "last_w", {})
        thr = self.cfg.etf_trade_threshold
        mt = self._min_trade(V)
        move = {c for c in set(w) | set(last) | set(self.units)
                if (w.get(c, 0.0) > 0) != (c in self.units) or abs(w.get(c, 0.0) - last.get(c, 0.0)) >= thr - 1e-9}
        for c in sorted(move):
            tw = w.get(c, 0.0); have = self.units.get(c, 0.0) * a[c] / V
            if tw == 0 and c in self.units:
                self.sell(i, c, None, "SELL")
            elif have - tw > 0 and (have - tw) * V >= mt:
                self.sell(i, c, (have - tw) * V / a[c], "TRIM")
        for c in sorted(move, key=lambda c: -w.get(c, 0.0)):
            tw = w.get(c, 0.0); have = self.units.get(c, 0.0) * a[c] / V
            if tw > have:
                amt = min((tw - have) * V, self.cash)
                if amt >= (min(mt, 0.5 * tw * V) if have == 0 else mt):
                    self.buy(i, c, amt)
        self.last_w = dict(w)

    def daily_checks(self, i: int):
        """Control 4 (trailing stop) and the daily trend check; orders go out tomorrow."""
        if self.kind != "stock":
            return
        ctl = self.cfg.controls
        if ctl.trailing_stop:
            for c in list(self.units):
                p = self.P.adj[i, c]
                if np.isnan(p) or self.P.is_etf[c]:
                    continue
                self.peak_px[c] = max(self.peak_px.get(c, p), p)
                if p < self.peak_px[c] * (1 - ctl.trailing_stop_pct):
                    self.stop_sells.append(c)
                    self.fires["trailing_stop"] += 1
        if self.cfg.regime_check == "daily" and self.pending is None and i > 0:
            lab, prev = self.ctx.regime_np[i], self.ctx.regime_np[i - 1]
            if lab == R.DOWN and prev != R.DOWN:
                f = self.ctx.down_fraction()
                if f < self.last_f:
                    self.pending = {"type": "cut", "f": f}
                    self.fires["daily_trend_cut"] += 1

    def record(self, i):
        v = self.value(i)
        self.nav.append(v); self.cash_hist.append(self.cash)
        self.inv_hist.append(1 - self.cash / v if v > 0 else 0.0)
        self.cnt_hist.append(len(self.units))
        self.peak_nav = max(self.peak_nav, v)

    # ----------------------------------------------------------------- signal
    def signal(self, i: int, strat: "Strategy"):
        self.pending = strat.order(self, i)


# =============================================================================== strategies
class Strategy:
    """Turns the data up to signal row i into an order for the next day."""

    def __init__(self, cfg: RunConfig, md: MarketData, ctx: "Context", panel: Panel):
        self.cfg, self.md, self.ctx, self.P = cfg, md, ctx, panel

    def exposure(self, book: Book, i: int, label: str) -> tuple[float, dict]:
        """Invested share after the regime action and controls 1-3 (lowest wins)."""
        cfg, ctl = self.cfg, self.cfg.controls
        mods = {}
        f = 1.0
        if label == R.DOWN:
            f = self.ctx.down_fraction()
            if cfg.action_down in ("lowvol", "own_trend"):
                mods[cfg.action_down] = True
        elif label == R.SIDE:
            if cfg.action_side == "75":
                f = 0.75
            elif cfg.action_side in ("fewer", "wide_buffer", "hurdle"):
                mods[cfg.action_side] = True
        elif label == R.UP and cfg.action_up == "wide_buffer":
            mods["wide_buffer"] = True
        if ctl.vol_target and len(book.nav) > 63:
            nav = np.array(book.nav[-64:])
            rv = np.std(np.diff(nav) / nav[:-1], ddof=1) * np.sqrt(252)
            if rv > 0:
                fv = max(ctl.vol_floor, min(1.0, ctl.vol_target_level / rv))
                if fv < 1:
                    book.fires["vol_target"] += 1
                f = min(f, fv)
        if ctl.dd_brake and book.nav:
            v = book.nav[-1]
            avg63 = float(np.mean(book.nav[-63:]))
            if v < book.peak_nav * (1 - ctl.dd_brake_pct):
                if not book.brake_on:
                    book.fires["dd_brake"] += 1
                book.brake_on = True
            elif book.brake_on and v > avg63:
                book.brake_on = False
            if book.brake_on:
                f = min(f, 0.5)
        return f, mods


class StockStrategy(Strategy):
    def __init__(self, cfg, md, ctx, panel, score_kind="momentum"):
        super().__init__(cfg, md, ctx, panel)
        self.score_kind = score_kind

    def order(self, book: Book, i: int) -> dict:
        cfg, ctl = self.cfg, self.cfg.controls
        label = self.ctx.regime_np[i]
        if cfg.legacy:
            f = 1.0
            if self.ctx.legacy_trend_down(i):
                f = self.ctx.down_fraction()
            mods = {}
        else:
            f, mods = self.exposure(book, i, label)
        sleeve = ctl.gold_cash_sleeve if not cfg.legacy else 0.0
        n = cfg.top_n
        buf = cfg.buffer
        if mods.get("fewer"):
            n = max(1, int(round(n * 0.67)))
        if mods.get("wide_buffer"):
            buf *= 1.5
        lw = ctl.lowvol_tilt
        if mods.get("lowvol"):
            lw = 0.5
        ranked = S.stock_scores(self.md, i, cfg, self.score_kind, lowvol_w=lw)
        if mods.get("own_trend"):
            above = self.md.adj_sig_np[i] > self.md.dma200_np[i]
            ranked = ranked[[above[self.md.col[s]] for s in ranked.index]]
        exclude = set()
        held_syms = [self.P.symbols[c] for c in book.units if not self.P.is_etf[c]]
        if ctl.own_trend_exit and not cfg.legacy:
            for s in held_syms:
                j = self.md.col[s]
                if self.md.adj_sig_np[i, j] < self.md.dma100_np[i, j]:
                    exclude.add(s); book.fires["own_trend_exit"] += 1
        cap = None
        if ctl.sector_cap and not cfg.legacy:
            cap = max(1, min(ctl.sector_max_stocks, int(ctl.sector_max_weight * n)))
        target = S.build_target_list(ranked, held_syms, n, buf, exclude, self.md.industry, cap)
        if f <= 0:
            target = []
        risky_f = f * (1 - sleeve)
        col = self.P.col
        tcols = [col[s] for s in target]
        slots = self._slots(i, target, tcols, risky_f, n, ranked)       # fractions of value; rupees at execution
        reserve = [col[s] for s in ranked.index[:3 * n] if s not in target]
        slots["_default"] = risky_f / n
        fixed = {}
        if sleeve > 0 and "GOLDBEES" in col:
            fixed[col["GOLDBEES"]] = sleeve / 2
        if label == R.DOWN and cfg.action_down == "gold" and "GOLDBEES" in col and not cfg.legacy:
            fixed[col["GOLDBEES"]] = fixed.get(col["GOLDBEES"], 0.0) + (1 - f) * (1 - sleeve)
        book.signals.append(dict(date=self.md.dates[i], regime=label, invested=risky_f, target=target,
                                 top=ranked.head(max(30, n * 2)).round(4).to_dict()))
        return {"type": "rebalance", "target": tcols, "f": risky_f, "slots": slots, "fixed": fixed,
                "reserve": reserve}

    def _slots(self, i, target, tcols, invest_value, n, ranked=None) -> dict:
        w = self.cfg.weighting
        if w == "equal" or self.cfg.legacy or not target:
            return {c: invest_value / n for c in tcols}
        if w == "inverse_vol":
            v = np.array([self.md.vol_np[i, self.md.col[s]] for s in target])
            inv = np.where(v > 0, 1 / v, np.nan); inv = np.nan_to_num(inv, nan=np.nanmean(inv))
            ww = inv / inv.sum() * len(target) / n
        else:   # weighted by rank (best gets most), no stock above 10%: excess spread to the rest
            pos = {s_: k for k, s_ in enumerate(ranked.index)} if ranked is not None else {}
            order_ = sorted(target, key=lambda s_: pos.get(s_, 10 ** 6))
            pts = {s_: float(len(target) - k) for k, s_ in enumerate(order_)}
            ww = capped_weights(np.array([pts[s_] for s_ in target]), len(target) / n, 0.10)
        return {c: invest_value * x for c, x in zip(tcols, ww)}


def capped_weights(raw: np.ndarray, total: float, cap: float) -> np.ndarray:
    """Weights proportional to `raw`, summing to `total`, none above `cap` (water-filling)."""
    w = raw / raw.sum() * total
    for _ in range(len(w)):
        over = w > cap + 1e-12
        if not over.any():
            break
        excess = (w[over] - cap).sum()
        w[over] = cap
        free = ~over & (w < cap)
        if not free.any():
            break
        w[free] += excess * raw[free] / raw[free].sum()
    return w


class WeightStrategy(Strategy):
    """D, E, F: ETF / sleeve weights."""

    def __init__(self, cfg, md, ctx, panel, assets: list[str]):
        super().__init__(cfg, md, ctx, panel)
        self.assets = assets
        px = pd.DataFrame(panel.adj_ff[:, [panel.col[a] for a in assets]], index=md.dates, columns=assets)
        px[CASH] = ctx.cash_idx.values
        self.px = px

    def order(self, book: Book, i: int) -> dict:
        cfg = self.cfg
        t = self.md.dates[i]
        label = self.ctx.regime_np[i]
        f, mods = self.exposure(book, i, label)
        hurdle_add = 0.02 if mods.get("hurdle") else 0.0
        w, sc = S.etf_weights(self.px.iloc[: i + 1], t, cfg, hurdle_add)
        if label == R.DOWN and cfg.action_down == "0":
            w = {CASH: 1.0}
        if f < 1:
            w = {k: v * f for k, v in w.items() if k != CASH}
        weights = {self.P.col[k]: v for k, v in w.items() if k != CASH and v > 0}
        book.signals.append(dict(date=t, regime=label, invested=sum(weights.values()),
                                 target={k: round(v, 4) for k, v in w.items()},
                                 top={k: (None if pd.isna(v) else round(float(v), 4)) for k, v in sc.items()}))
        return {"type": "rebalance", "weights": weights}


# =============================================================================== shared context
class Context:
    """Things every book in a run shares: calendar, cash rate, regime labels, charges, tax."""

    def __init__(self, cfg: RunConfig, md: MarketData):
        self.cfg, self.md = cfg, md
        d = md.dates
        self.cash_idx = md.cash_index(d, fixed=cfg.cash_fixed_rate)
        # a fixed rate typed by the user is taken as the fund's net return (no fee taken off)
        self.rate = np.array([cfg.cash_fixed_rate if cfg.cash_fixed_rate is not None
                              else calc.year_rate(md.cash_rates, t.year) / 100 - 0.002 for t in d])
        self.gap = np.r_[0, np.diff(d.values).astype("timedelta64[D]").astype(float)]
        idx = md.index["NIFTY50" if cfg.regime_index == "NIFTY50" else "NIFTY500"].dropna()
        breadth = None
        if cfg.regime_def in ("breadth", "vote"):
            breadth = R.breadth_series(md.adj.ffill(), md.member_mask, cfg.dma)
        lab = R.labels(idx, cfg.regime_def, cfg.dma, cfg.band, cfg.confirm_days, cash=self.cash_idx,
                       breadth=breadth)
        self.regime = lab.reindex(d, method="ffill").fillna(R.SIDE)
        self.regime_np = self.regime.to_numpy()
        n50 = md.index["NIFTY50"].reindex(d).ffill()
        self._n50 = n50.to_numpy(); self._n50dma = n50.rolling(200).mean().to_numpy()
        self.legacy_gains: dict = {}
        tbl = costs.load_table()
        self._rows = {}
        starts = tbl.start_date.values
        self._row_idx = np.searchsorted(starts, d.values, side="right") - 1
        self._tbl = tbl

    def charge_row(self, i):
        k = max(int(self._row_idx[i]), 0)
        if k not in self._rows:
            self._rows[k] = costs.row_on(self._tbl.start_date.iloc[k], self._tbl)
        return self._rows[k]

    def down_fraction(self) -> float:
        a = self.cfg.action_down
        return {"50": 0.5, "0": 0.0, "gold": 0.5}.get(a, 1.0)

    def legacy_trend_down(self, i) -> bool:
        return (self.cfg.action_down in ("50", "0")) and self._n50[i] < self._n50dma[i]


# =============================================================================== sleeves for F
def sleeve_navs(md: MarketData, cfg: RunConfig) -> dict:
    """Factor sleeves (after their own trading costs, before personal tax), from 2013."""
    base = dict(start="2013-01-01", end=cfg.end, tax=False, legacy=cfg.legacy, costs=cfg.costs,
                top_n=30, buffer=1.5, controls={})
    mom = run(default_config("A").with_(**base), md, _score_kind="momentum")
    lv = run(default_config("A").with_(**base), md, _score_kind="lowvol")
    return {"Momentum 30": mom.nav, "Low-vol 30": lv.nav, "Equal-weight N500": equal_weight_index(md)}


def equal_weight_index(md: MarketData, start="2012-12-01") -> pd.Series:
    """Every point-in-time Nifty 500 member, equal weight, reset daily, before costs.
    A member that goes bust books -100% on its exit day."""
    adj = md.adj.loc[start:]
    r = adj.ffill().pct_change(fill_method=None).where(adj.notna()).clip(-0.5, 1.0)
    for z in md.stops[md.stops.treatment == ZERO].itertuples():
        if z.symbol in r.columns and pd.Timestamp(z.exit_day) in r.index:
            r.at[pd.Timestamp(z.exit_day), z.symbol] = -1.0
    out = []
    for t in r.index:
        m = [c for c in md.members_on(t - pd.Timedelta(days=1)) if c in r.columns]
        v = r.loc[t, m].dropna()
        out.append(v.mean() if len(v) else 0.0)
    return pd.Series(np.cumprod(1 + np.array(out)), r.index)


# =============================================================================== run
def _strategy_for(cfg, md, ctx, sleeves, score_kind):
    s = cfg.strategy
    if s in STOCK:
        etfs = ["GOLDBEES"] if (cfg.controls.gold_cash_sleeve > 0 or cfg.action_down == "gold") else []
        panel = make_panel(md, cfg, etfs)
        kind = score_kind
        if s == "C" and score_kind == "momentum":
            cfg_ = cfg
        else:
            cfg_ = cfg
        return panel, StockStrategy(cfg_, md, ctx, panel, kind), "stock"
    assets = list(cfg.etfs)
    panel = make_panel(md, cfg, assets, sleeves, with_stocks=False)
    return panel, WeightStrategy(cfg, md, ctx, panel, assets), "weights"


def run(cfg: RunConfig, md: MarketData, _score_kind: str = "momentum", _sleeves: dict | None = None,
        live: bool = False, live_holdings: dict | None = None) -> Result:
    """Run one backtest. G (core-satellite) and staggered tranches run several books that share
    one tax account; their values are added up."""
    ctx = Context(cfg, md)
    taxbook = T.TaxBook(slab=cfg.slab, fmv_2018=(md.fmv_2018.get if not cfg.legacy else None))
    dates = md.dates
    start = dates.searchsorted(pd.Timestamp(cfg.start))
    end = len(dates) - 1 if not cfg.end else dates.searchsorted(pd.Timestamp(cfg.end), side="right") - 1
    rng = range(start, end + 1)
    books: list[tuple[Book, Strategy]] = []

    def schedule(c, offset=0):
        sd = S.signal_days(dates[start:end + 1], c.freq, c.quarter_anchor, offset)
        return {dates.get_loc(t) for t in sd}

    sleeves = _sleeves
    if cfg.strategy == "F" and sleeves is None:
        sleeves = sleeve_navs(md, cfg)
    if cfg.strategy == "G":
        parts = [(cfg.core, cfg.core_weight), (cfg.satellite, 1 - cfg.core_weight)]
        for k, (sid, w) in enumerate(parts):
            sub = default_config(sid).with_(start=cfg.start, end=cfg.end, costs=cfg.costs, tax=cfg.tax, slab=cfg.slab,
                                            legacy=cfg.legacy, execution=cfg.execution,
                                            slippage_stock=cfg.slippage_stock, slippage_etf=cfg.slippage_etf,
                                            tax_cash_interest=cfg.tax_cash_interest, cash_fixed_rate=cfg.cash_fixed_rate,
                                            universe=cfg.universe, expensive_rule=cfg.expensive_rule)
            sctx = Context(sub, md)
            if sid == "F" and sleeves is None:
                sleeves = sleeve_navs(md, sub)
            panel, strat, kind = _strategy_for(sub, md, sctx, sleeves, "momentum")
            b = Book(f"{sid}", sub, md, panel, cfg.capital * w, taxbook, ctx, kind, schedule(sub))
            strat.ctx = sctx
            books.append((b, strat))
    else:
        K = max(1, cfg.tranches)
        for k in range(K):
            panel, strat, kind = _strategy_for(cfg, md, ctx, sleeves, _score_kind)
            if K > 1:
                c2 = cfg.with_(freq="quarterly" if cfg.freq in ("monthly", "weekly") else cfg.freq)
                sch = schedule(c2, offset=k)
            else:
                sch = schedule(cfg)
            books.append((Book(f"T{k + 1}" if K > 1 else cfg.strategy, cfg, md, panel, cfg.capital / K, taxbook, ctx,
                               kind, sch), strat))

    tax_paid = 0.0
    tax_rows = []
    fy_end = {start + k for k in _fy_last_days(dates[start:end + 1])}
    month = dates.to_period("M")
    for i in rng:
        for b, _ in books:
            b.grow_cash(i, ctx.gap[i] if i > start else 0.0, ctx.rate[i])
        for b, _ in books:
            b.delistings(i)
        for b, _ in books:
            b.execute(i)
        if cfg.strategy == "G" and i > start and month[i] != month[i - 1]:
            _reset_blend(books, i, cfg)
        # tax
        t = dates[i]
        if cfg.tax and cfg.legacy and i < end and dates[i + 1].year != t.year and t.year in ctx.legacy_gains:
            st, lt = ctx.legacy_gains.pop(t.year)
            due = T.legacy_calendar_tax(st, lt)
            tax_rows.append(dict(year=str(t.year), tax=due))
            _pay_tax(books, i, due, allow_negative=True)
            tax_paid += due
        elif cfg.tax and not cfg.legacy and (i in fy_end or i == end):
            # the last day of the test also settles the open year's realised gains (part year)
            if True:
                fy = T.fy_of(t)
                due = taxbook.settle(fy)
                h = taxbook.history[-1]
                tax_rows.append(dict(year=T.fy_name(fy) + ("" if i in fy_end else " (part, to test end)"), tax=due, exemption_used=h.exemption_used,
                                     st_loss_carried=h.st_loss_cf, lt_loss_carried=h.lt_loss_cf,
                                     **{f"gain_{k}": v for k, v in h.buckets.items()}))
                _pay_tax(books, i, due)
                tax_paid += due
        for b, _ in books:
            b.record(i)
        for b, s in books:
            if i in b.schedule and i < end:
                b.signal(i, s)
            else:
                b.daily_checks(i)
    res = _collect(cfg, md, ctx, books, rng, tax_paid, tax_rows, taxbook)
    if live:
        # today's signal: the SAME strategy code, run on the last data day
        res.live = []
        for b, s in books:
            if live_holdings is not None and b.kind == "stock":
                # the buffer rule keeps what YOU hold, not what the backtest happened to hold
                col = b.P.col
                b.units = {col[k]: q * b.P.ratio[end, col[k]] for k, q in live_holdings.items()
                           if k in col and q > 0 and not b.P.is_etf[col[k]]}
            order = s.order(b, end)
            res.live.append(dict(book=b.bid, kind=b.kind, order=order, symbols=b.P.symbols,
                                 weight=b.value(end) / float(res.nav.iloc[-1]), signal=b.signals[-1]))
    return res


def _fy_last_days(d: pd.DatetimeIndex) -> set:
    """Positions of the last trading day of each financial year (31 March or the day before)."""
    fy = np.array([T.fy_of(t) for t in d])
    return {k for k in range(len(d) - 1) if fy[k + 1] != fy[k]}


def _pay_tax(books, i, due, allow_negative=False):
    if due <= 0:
        return
    vals = np.array([max(b.value(i), 0) for b, _ in books])
    share = vals / vals.sum() if vals.sum() > 0 else np.ones(len(books)) / len(books)
    for (b, _), s in zip(books, share):
        amt = due * s
        if not allow_negative and b.cash < amt:
            b.raise_cash(i, amt - b.cash, "TAX-SALE")
        b.cash -= amt


def _reset_blend(books, i, cfg):
    """G: move money between halves back to the chosen split; costs are charged on what moves."""
    (b1, _), (b2, _) = books
    v1, v2 = b1.value(i), b2.value(i)
    tot = v1 + v2
    move = v1 - cfg.core_weight * tot
    if cfg.legacy:
        b1.cash -= move; b2.cash += move        # research rule: free transfer (fixed in new engine)
        return
    if abs(move) < max(cfg.min_trade_rs, 0.0025 * tot):
        return
    src, dst = (b1, b2) if move > 0 else (b2, b1)
    amt = abs(move)
    take = min(src.cash, amt)
    src.cash -= take
    rest = amt - take
    got = src.raise_cash(i, rest, "RESET") if rest > 0 else 0.0
    moved = take + min(got, rest)
    src.cash -= min(got, rest)
    dst.cash += moved
    dst.invest_pro_rata(i, moved, "RESET")


def _collect(cfg, md, ctx, books, rng, tax_paid, tax_rows, taxbook) -> Result:
    idx = md.dates[rng.start: rng.stop]
    nav = sum(pd.Series(b.nav, idx) for b, _ in books)
    cash = sum(pd.Series(b.cash_hist, idx) for b, _ in books)
    inv = 1 - cash / nav
    cnt = sum(pd.Series(b.cnt_hist, idx) for b, _ in books)
    trades = pd.DataFrame([t for b, _ in books for t in b.trades],
                          columns=["date", "book", "action", "symbol", "shares", "price", "value", "charges", "gain"])
    if len(trades):
        trades["date"] = pd.to_datetime(trades["date"]).dt.date
    events = pd.DataFrame([e for b, _ in books for e in b.events])
    yrs = max((idx[-1] - idx[0]).days / 365.25, 1e-9)
    turnover = sum(b.traded_value for b, _ in books) / 2 / float(nav.mean()) / yrs
    last = rng.stop - 1
    hold_rows = []
    for b, _ in books:
        for c, u in b.units.items():
            px = b.P.adj_ff[last, c]
            hold_rows.append(dict(book=b.bid, symbol=b.P.symbols[c], shares=round(u / b.P.ratio[last, c], 4),
                                  price=round(px * b.P.ratio[last, c], 2), value=round(u * px),
                                  since=b.entry.get(c)))
    unreal = 0.0
    if cfg.tax and not cfg.legacy and hold_rows:
        prices, classes = {}, {}
        for b, _ in books:
            for c in b.units:
                prices[(b.bid, c)] = b.P.adj_ff[last, c]
                classes[(b.bid, c)] = (b.P.tax_class[c], b.P.symbols[c])
        unreal = taxbook.unrealised_tax(prices, md.dates[last], classes)
    fires = {}
    for b, _ in books:
        for k, v in b.fires.items():
            fires[k] = fires.get(k, 0) + v
    return Result(cfg=cfg, nav=nav, cash=cash, invested=inv, holdings_count=cnt, trades=trades, events=events,
                  tax_years=pd.DataFrame(tax_rows), charges_paid=sum(b.charges_paid for b, _ in books),
                  tax_paid=tax_paid, turnover=turnover, regime=ctx.regime.loc[idx],
                  signals=[s for b, _ in books for s in b.signals], final_holdings=pd.DataFrame(hold_rows),
                  unrealised_tax=unreal, sub_navs={b.bid: pd.Series(b.nav, idx) for b, _ in books} if len(books) > 1 else {},
                  control_fires=fires)
