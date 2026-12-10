"""Rs 2 lakh momentum backtest engine (education only).
Share-level simulation with Zerodha-style costs, cash interest, trend filter and Indian capital-gains tax."""
import numpy as np, pandas as pd

CAPITAL = 200_000
RF = 0.06                    # liquid fund yield on idle cash, per year
SLIP = 0.0015                # assumed slippage per side (bid-ask + impact)
DP_CHARGE = 15.34            # Zerodha DP charge per scrip per sell day (incl GST)

def trade_cost(value, side):
    stt = 0.001 * value                       # delivery STT both sides
    exch = 0.0000297 * value; sebi = 0.000001 * value
    gst = 0.18 * (exch + sebi)
    stamp = 0.00015 * value if side == "buy" else 0
    dp = DP_CHARGE if side == "sell" else 0
    return stt + exch + sebi + gst + stamp + dp + SLIP * value

class Data:
    def __init__(self, d, n500_list=None, flagged=()):
        c = pd.read_pickle(f"{d}/all_close.pkl").sort_index(); v = pd.read_pickle(f"{d}/all_volume.pkl").sort_index()
        self.nifty = c.pop("^NSEI").ffill(); self.n500 = c.pop("^CRSLDX").ffill()
        v = v.drop(columns=["^NSEI", "^CRSLDX"], errors="ignore")
        c = c.drop(columns=[x for x in c.columns if x.replace(".NS", "") in flagged])
        self.close = c.ffill(limit=5)
        self.raw = c
        tv = (c * v[c.columns]).where(c.notna())
        self.tv_med = tv.rolling(126, min_periods=100).median()      # 6-month median daily traded value
        r = self.close.pct_change(fill_method=None).clip(-0.5, 0.5)
        self.vol = r.rolling(252, min_periods=200).std() * np.sqrt(252)
        self.n500_list = n500_list
        self.dma200 = self.nifty.rolling(200).mean()

    def universe(self, t, mode):
        if mode == "survivor_n500":
            cols = [s + ".NS" for s in self.n500_list if s + ".NS" in self.close.columns]
            return pd.Index(cols)
        tv = self.tv_med.loc[t].dropna()
        return tv.sort_values(ascending=False).index[:500]          # point-in-time top 500 by liquidity

    def scores(self, t, uni):
        i = self.close.index.get_loc(t)
        if i < 260: return pd.Series(dtype=float)
        p = self.close.iloc[[i - 252, i - 126, i - 21, i]][uni]
        ok = p.notna().all() & (p.iloc[-1] > 20)                    # skip penny stocks under Rs 20
        r12 = p.iloc[2] / p.iloc[0] - 1; r6 = p.iloc[2] / p.iloc[1] - 1   # skip latest month
        vol = self.vol.iloc[i][uni]
        s = ((r12 / vol).rank(pct=True) + (r6 / vol).rank(pct=True)) / 2   # risk-adjusted 12m & 6m momentum
        s = s[ok & vol.notna() & (r12 > 0)]
        return s.sort_values(ascending=False)

def rebalance_dates(idx, freq):
    s = pd.Series(idx, index=idx)
    key = idx.to_period("M") if freq == "monthly" else idx.to_period("W-FRI")
    return set(s.groupby(key).last().values)

def run(D, start="2014-01-01", end=None, freq="monthly", topn=15, buffer=2.0, trend="none",
        mode="pit500", tax=True, cost=True, log_trades=False):
    """trend: none | full_cash | half_cash.  buffer: keep a holding while its rank <= topn*buffer."""
    idx = D.close.loc[start:end].index
    rdates = rebalance_dates(idx, freq)
    cash = float(CAPITAL); hold = {}   # sym -> [shares, cost_basis, entry_date]
    nav, trades, turnover, realized = [], [], [], {}
    taxes_paid = 0.0; pending = None
    daily_rf = (1 + RF) ** (1 / 252) - 1
    costs_total = 0.0
    for k, t in enumerate(idx):
        px = D.close.loc[t]
        cash *= (1 + daily_rf)
        # execute orders decided yesterday at today's close (no look-ahead)
        if pending is not None:
            target, invest_frac = pending; pending = None
            value_before = cash + sum(sh * px[s] for s, (sh, cb, ed) in hold.items() if pd.notna(px[s]))
            traded = 0.0
            for s in sorted(hold):
                if s not in target and pd.notna(px[s]):
                    sh, cb, ed = hold.pop(s); val = sh * px[s]
                    c_ = trade_cost(val, "sell") if cost else 0; cash += val - c_; costs_total += c_; traded += val
                    g = val - c_ - cb; yr = t.year
                    lt = (t - ed).days > 365
                    realized.setdefault(yr, [0.0, 0.0])[1 if lt else 0] += g
                    if log_trades: trades.append((t.date(), "SELL", s, sh, round(px[s], 2), round(g)))
            # if trend filter says reduce, trim continuing holdings pro-rata
            hv = sum(sh * px[s] for s, (sh, cb, ed) in hold.items())
            max_invest = invest_frac * value_before
            if hv > max_invest * 1.02 and hv > 0:
                f = 1 - max_invest / hv
                for s in list(hold):
                    sh, cb, ed = hold[s]; n = int(sh * f)
                    if n <= 0: continue
                    val = n * px[s]; c_ = trade_cost(val, "sell") if cost else 0
                    cash += val - c_; costs_total += c_; traded += val
                    g = val - c_ - cb * n / sh; lt = (t - ed).days > 365
                    realized.setdefault(t.year, [0.0, 0.0])[1 if lt else 0] += g
                    hold[s] = [sh - n, cb * (sh - n) / sh, ed]
                hv = sum(sh * px[s] for s, (sh, cb, ed) in hold.items())
            new = [s for s in target if s not in hold and pd.notna(px[s])]
            slot = value_before * invest_frac / topn
            room = max(0.0, max_invest - hv)
            for s in new:
                amt = min(slot, room, cash)
                n = int(amt / (px[s] * (1 + 0.003)))
                if n <= 0: continue
                val = n * px[s]; c_ = trade_cost(val, "buy") if cost else 0
                cash -= val + c_; costs_total += c_; traded += val; room -= val
                hold[s] = [n, val + c_, t]
                if log_trades: trades.append((t.date(), "BUY", s, n, round(px[s], 2), 0))
            turnover.append(traded / value_before / 2 if value_before else 0)
        # year-end tax on realized gains (STCG 20%, LTCG 12.5% above Rs 1.25L), losses offset
        if tax and k + 1 < len(idx) and idx[k + 1].year != t.year and t.year in realized:
            st, lt = realized[t.year]
            if st < 0: lt += st; st = 0
            if lt < 0: st = max(0, st + lt); lt = 0
            due = 0.20 * st + 0.125 * max(0, lt - 125000)
            cash -= due; taxes_paid += due
        hv = sum(sh * px[s] for s, (sh, cb, ed) in hold.items() if pd.notna(px[s]))
        nav.append(cash + hv)
        if t in rdates:
            uni = D.universe(t, mode); sc = D.scores(t, uni)
            ranks = pd.Series(np.arange(1, len(sc) + 1), index=sc.index)
            keep = [s for s in hold if s in ranks.index and ranks[s] <= topn * buffer]
            keep = sorted(keep, key=lambda s: ranks[s])[:topn]
            add = [s for s in sc.index if s not in keep][: topn - len(keep)]
            target = sorted(keep, key=lambda s: ranks[s]) + add
            down = D.nifty.loc[t] < D.dma200.loc[t]
            frac = 1.0 if trend == "none" or not down else (0.0 if trend == "full_cash" else 0.5)
            if frac == 0: target = []
            pending = (target, frac)
    nav = pd.Series(nav, index=idx)
    return dict(nav=nav, trades=trades, turnover=np.sum(turnover) / (len(idx) / 252),
                costs=costs_total, taxes=taxes_paid, holdings=hold, cash=cash)

def stats(nav, rf=RF):
    nav = nav.dropna(); yrs = (nav.index[-1] - nav.index[0]).days / 365.25
    cagr = (nav.iloc[-1] / nav.iloc[0]) ** (1 / yrs) - 1
    dd = nav / nav.cummax() - 1
    r = nav.pct_change().dropna()
    sharpe = (r.mean() * 252 - rf) / (r.std() * np.sqrt(252))
    # longest time under water
    under = (dd < 0).astype(int); grp = (under.diff() != 0).cumsum(); lw = under.groupby(grp).sum().max()
    return dict(final=nav.iloc[-1] / nav.iloc[0] * CAPITAL, CAGR=cagr, MaxDD=dd.min(), Sharpe=sharpe,
                Vol=r.std() * np.sqrt(252), WorstYear=nav.resample("YE").last().pct_change().min(),
                LongestUnderwater_months=lw / 21)
