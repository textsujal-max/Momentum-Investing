"""High-level calls the app (and notebooks) use. No Streamlit here, no network."""
from __future__ import annotations

import numpy as np
import pandas as pd

from core import engine, metrics as M
from core.config import STOCK, Controls, RunConfig
from core.data import MarketData

BENCHMARKS = ["Nifty 500 TRI (approx)", "Nifty 50 TRI (approx)", "Equal-weight universe"]
DIV = {"NIFTY500": 0.013, "NIFTY50": 0.013}


def with_div(s: pd.Series, y: float) -> pd.Series:
    s = s.dropna()
    days = np.r_[0, np.diff(s.index.values).astype("timedelta64[D]").astype(float)]
    return s * np.cumprod((1 + y) ** (days / 365.0))


def benchmark(md: MarketData, name: str, dates: pd.DatetimeIndex, capital: float) -> pd.Series:
    """Benchmark value on the run's days, starting at the run's capital. TRI = price index plus a
    stated dividend yield (1.3% a year), labelled 'approx'."""
    if name.startswith("Nifty 50 "):
        s = with_div(md.index["NIFTY50"], DIV["NIFTY50"])
    elif name.startswith("Equal-weight"):
        s = engine.equal_weight_index(md)
    else:
        s = with_div(md.index["NIFTY500"], DIV["NIFTY500"])
    s = s.reindex(dates, method="ffill")
    return s / s.iloc[0] * capital


def run_three(cfg: RunConfig, md: MarketData, live: bool = False) -> dict:
    """Before costs, after costs (how funds report), after costs and tax (what you keep)."""
    sleeves = engine.sleeve_navs(md, cfg) if cfg.strategy == "F" or (
        cfg.strategy == "G" and "F" in (cfg.core, cfg.satellite)) else None
    gross = engine.run(cfg.with_(costs=False, tax=False), md, _sleeves=sleeves)
    net = engine.run(cfg.with_(tax=False), md, _sleeves=sleeves)
    taxed = engine.run(cfg.with_(tax=True), md, _sleeves=sleeves, live=live) if cfg.tax else net
    if live and not cfg.tax:
        taxed = engine.run(cfg.with_(tax=False), md, _sleeves=sleeves, live=True)
    return dict(gross=gross, net=net, taxed=taxed)


def summarise(runs: dict, md: MarketData, bench_name: str | None = None) -> dict:
    main = runs["taxed"]
    cfg = main.cfg
    cash = md.cash_index(main.nav.index, fixed=cfg.cash_fixed_rate)
    bench = benchmark(md, bench_name or cfg.benchmark, main.nav.index, cfg.capital)
    m = M.all_metrics(main.nav, cash, bench)
    m.update(cagr_gross=M.cagr(runs["gross"].nav), cagr_net=M.cagr(runs["net"].nav), cagr_tax=M.cagr(main.nav),
             charges=runs["net"].charges_paid, tax=main.tax_paid, turnover=runs["net"].turnover,
             trades=int((runs["net"].trades.action != "DELIST-EXIT").sum()) if len(runs["net"].trades) else 0,
             unrealised_tax=main.unrealised_tax, invested_avg=float(main.invested.mean()))
    yrs = max((main.nav.index[-1] - main.nav.index[0]).days / 365.25, 1e-9)
    m["trades_per_year"] = m["trades"] / yrs
    m["charges_pct_pa"] = m["charges"] / float(runs["net"].nav.mean()) / yrs
    m["tax_drag"] = m["cagr_net"] - m["cagr_tax"]
    return dict(metrics=m, bench=bench, cash=cash, regimes=M.regime_table(main.nav, main.regime),
                bench_regimes=M.regime_table(bench, main.regime))


# ------------------------------------------------------------------ drawdown controls (9.3)
CONTROL_SWITCHES = {
    "1 Trend filter (50% in downtrend)": dict(action_down="50"),
    "2 Volatility target": dict(controls=dict(vol_target=True)),
    "3 Drawdown brake": dict(controls=dict(dd_brake=True)),
    "4 Trailing stop 25%": dict(controls=dict(trailing_stop=True)),
    "5 Own-trend exit": dict(controls=dict(own_trend_exit=True)),
    "6 Sector cap": dict(controls=dict(sector_cap=True)),
    "7 More holdings (20)": dict(top_n=20),
    "8 Low-volatility tilt 30%": dict(controls=dict(lowvol_tilt=0.3)),
    "9 Gold and cash sleeve 20%": dict(controls=dict(gold_cash_sleeve=0.2)),
    "10 Faster signal (1-3-6-12 blend)": dict(etf_lookback=0),
}
STOCK_ONLY = {"4", "5", "6", "7", "8"}
ETF_ONLY = {"10"}


def controls_for(strategy: str) -> list[str]:
    out = []
    for k in CONTROL_SWITCHES:
        n = k.split()[0]
        if strategy in STOCK and n in ETF_ONLY:
            continue
        if strategy not in STOCK and n in STOCK_ONLY:
            continue
        if strategy == "G" and n in ETF_ONLY:
            continue
        out.append(k)
    return out


def apply_control(cfg: RunConfig, name: str) -> RunConfig:
    sw = dict(CONTROL_SWITCHES[name])
    ctl = sw.pop("controls", None)
    if ctl and "vol_target" in ctl and cfg.strategy not in STOCK:
        ctl = dict(ctl, vol_target_level=0.10)
    out = cfg.with_(**sw)
    if ctl:
        out = out.with_(controls=ctl)
    return out


def drawdown_report(cfg: RunConfig, md: MarketData, chosen: list[str]) -> pd.DataFrame:
    """One row for the strategy as set, one per control switched on alone, one for all together."""
    rows = []
    sleeves = engine.sleeve_navs(md, cfg) if cfg.strategy == "F" else None
    variants = [("Strategy as set", cfg)] + [(c, apply_control(cfg, c)) for c in chosen]
    if len(chosen) > 1:
        allc = cfg
        for c in chosen:
            allc = apply_control(allc, c)
        variants.append(("All chosen together", allc))
    for name, c in variants:
        r = engine.run(c, md, _sleeves=sleeves)
        nav = r.nav
        rr = M.monthly(nav)
        roll12 = (1 + rr).rolling(12).apply(np.prod, raw=True) - 1
        yrs = (nav.index[-1] - nav.index[0]).days / 365.25
        dd = M.worst_drawdown(nav)["depth"]
        rows.append({"Run": name, "CAGR after tax": M.cagr(nav), "Worst drawdown": dd,
                     "Calmar": M.cagr(nav) / abs(dd) if dd < 0 else np.nan, "Worst 12 months": roll12.min(),
                     "Longest underwater (days)": M.longest_underwater_days(nav),
                     "Trades per year": len(r.trades) / yrs, "Charges paid (Rs)": r.charges_paid,
                     "Times fired": sum(r.control_fires.values()), "_nav": nav})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ today's signal (6.7)
def live_signal(cfg: RunConfig, md: MarketData, capital: float, current: dict[str, float] | None = None) -> dict:
    """Target holdings on the latest data day for `capital`, and the trade list against the
    user's current holdings {symbol: quantity}. Uses the same engine code as the backtest."""
    c = cfg.with_(end=None, tax=False)
    res = engine.run(c, md, live=True, live_holdings=current or None)
    last = md.dates[-1]
    rows = []
    regime = res.regime.iloc[-1]
    for part in res.live:
        order, syms, P_w = part["order"], part["symbols"], part["weight"]
        cap = capital * P_w          # this part's share of the portfolio (G halves, tranches)
        sig = part["signal"]
        if part["kind"] == "stock":
            n_slots = len(order["target"])
            order_ = list(sig["top"])
            for cc in order["target"]:
                s = syms[cc]
                rank = order_.index(s) + 1 if s in order_ else None
                w = order["slots"].get(cc, order["slots"]["_default"])
                rows.append(dict(part=part["book"], symbol=s, rank=rank, score=sig["top"].get(s), weight=w,
                                 kind="stock"))
            for cc, w in order["fixed"].items():
                rows.append(dict(part=part["book"], symbol=syms[cc], rank=None, score=None, weight=w, kind="etf"))
            _ = n_slots
        else:
            for cc, w in sorted(order["weights"].items(), key=lambda x: -x[1]):
                rows.append(dict(part=part["book"], symbol=syms[cc], rank=None,
                                 score=sig["top"].get(syms[cc]), weight=w, kind="etf"))
        for r in rows:
            if r["part"] == part["book"]:
                r["amount"] = r["weight"] * cap
    tgt = pd.DataFrame(rows)
    if tgt.empty:
        tgt = pd.DataFrame(columns=["part", "symbol", "rank", "score", "weight", "kind", "amount"])
    prices = {}
    for s in tgt.symbol:
        prices[s] = last_price(md, s)
    tgt["price"] = tgt.symbol.map(prices)
    tgt["shares"] = [int(np.floor(a / (p * 1.003))) if p and p > 0 and " " not in s and "(index)" not in s
                     else None for a, p, s in zip(tgt.amount, tgt.price, tgt.symbol)]
    tgt["value"] = tgt.shares.fillna(0) * tgt.price.fillna(0)
    invested = float(tgt.value.sum())
    trades = trade_list(tgt, current or {}, prices, md)
    return dict(date=last, regime=regime, target=tgt, trades=trades, cash_left=capital - invested,
                data_version=md.version)


def last_price(md: MarketData, s: str) -> float | None:
    if s in md.close.columns:
        v = md.close[s].dropna()
        return float(v.iloc[-1]) if len(v) else None
    if s in md.etf.columns:
        return float(md.etf[s].dropna().iloc[-1])
    return None


def trade_list(tgt: pd.DataFrame, current: dict, prices: dict, md: MarketData) -> pd.DataFrame:
    want = {r.symbol: int(r.shares or 0) for r in tgt.itertuples()}
    rows = []
    for s in sorted(set(want) | set(current)):
        have = int(current.get(s, 0)); w = want.get(s, 0)
        if w == have:
            continue
        p = prices.get(s) or last_price(md, s)
        rows.append(dict(symbol=s, action="BUY" if w > have else "SELL", quantity=abs(w - have), have=have,
                         target=w, price=p, value=abs(w - have) * (p or 0)))
    out = pd.DataFrame(rows, columns=["symbol", "action", "quantity", "have", "target", "price", "value"])
    return out.sort_values(["action", "value"], ascending=[False, False]).reset_index(drop=True)


def parse_holdings(text: str) -> dict:
    """'SYMBOL, quantity' per line (CSV or pasted from Kite holdings)."""
    out = {}
    for line in (text or "").splitlines():
        parts = [p.strip() for p in line.replace("\t", ",").split(",") if p.strip()]
        if len(parts) < 2 or parts[0].lower() in ("symbol", "instrument"):
            continue
        try:
            out[parts[0].upper()] = out.get(parts[0].upper(), 0) + int(float(parts[1]))
        except ValueError:
            continue
    return out


# ------------------------------------------------------------------ sensitivity grid / out of sample
def sensitivity(cfg: RunConfig, md: MarketData, p1: str, v1: list, p2: str, v2: list) -> pd.DataFrame:
    rows = []
    sleeves = engine.sleeve_navs(md, cfg) if cfg.strategy == "F" else None
    for a in v1:
        for b in v2:
            r = engine.run(cfg.with_(**{p1: a, p2: b}), md, _sleeves=sleeves)
            rows.append({p1: a, p2: b, "CAGR after tax": M.cagr(r.nav), "Worst drawdown": M.worst_drawdown(r.nav)["depth"]})
    return pd.DataFrame(rows)


def split_metrics(nav: pd.Series, cash: pd.Series, split: str) -> pd.DataFrame:
    a, b = nav.loc[:split], nav.loc[split:]
    rows = []
    for nm, s in (("Before " + split, a), ("After " + split, b)):
        if len(s) > 60:
            m = M.all_metrics(s, cash)
            rows.append(dict(period=nm, cagr=m["cagr"], max_dd=m["max_dd"], sharpe=m["sharpe"]))
    return pd.DataFrame(rows)


__all__ = ["run_three", "summarise", "drawdown_report", "live_signal", "benchmark", "Controls"]
