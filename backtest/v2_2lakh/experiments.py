import sys, json, pandas as pd, numpy as np
sys.path.insert(0, "/home/user/bt/code")
from engine import *
import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
d, out = sys.argv[1], sys.argv[2]
eq = pd.read_csv(f"{d}/equity_l.csv"); eq.columns=[c.strip() for c in eq.columns]
flag = set(eq.loc[eq["SERIES"].str.strip().isin(["BE","BZ"]), "SYMBOL"])
n500 = pd.read_csv(f"{d}/n500.csv")["Symbol"].tolist()
D = Data(d, n500, flag)
S = "2014-01-01"
V = {
 "Monthly, stay invested":            dict(),
 "Monthly, full cash in downtrend":   dict(trend="full_cash"),
 "Monthly, half cash in downtrend":   dict(trend="half_cash"),
 "Weekly, stay invested":             dict(freq="weekly"),
 "Weekly, full cash in downtrend":    dict(freq="weekly", trend="full_cash"),
 "Monthly, stay invested, no costs or tax": dict(cost=False, tax=False),
 "Monthly, today's Nifty 500 list (biased)": dict(mode="survivor_n500"),
}
res, navs, extra = {}, {}, {}
for name, kw in V.items():
    r = run(D, start=S, log_trades=(name=="Monthly, stay invested"), **kw)
    st = stats(r["nav"]); st["Turnover_pa"] = r["turnover"]; st["Costs_Rs"] = r["costs"]; st["Tax_Rs"] = r["taxes"]
    res[name] = st; navs[name] = r["nav"]; extra[name] = r; print(name, round(st["CAGR"],3), flush=True)
idx = navs["Monthly, stay invested"].index
for nm, ser in [("Nifty 50 index (price)", D.nifty), ("Nifty 500 index (price)", D.n500)]:
    s = ser.reindex(idx).ffill(); s = s / s.iloc[0] * CAPITAL; navs[nm] = s
    st = stats(s); st.update(Turnover_pa=0, Costs_Rs=0, Tax_Rs=0); res[nm] = st
# equal-weight point-in-time top-500 universe, monthly, no costs
dr = D.close.pct_change(fill_method=None).clip(-0.5, 1.0)
mends = sorted(rebalance_dates(idx, "monthly")); ew = []
for a, b in zip(mends[:-1], mends[1:]):
    u = D.universe(a, "pit500"); seg = (1 + dr.loc[a:b].iloc[1:][u].fillna(0)).cumprod().mean(axis=1); ew.append(seg)
ew = pd.concat(ew); first = idx[0]
ewn = pd.concat([pd.Series([1.0], index=[first]), ew.loc[first:]])
chain = ewn.copy(); vals = [1.0]; base = 1.0
for a, b in zip(mends[:-1], mends[1:]):
    seg = ew.loc[a:b].iloc[0:]  # handled below
# rebuild properly: chain monthly segments
level = 1.0; pieces = [pd.Series([1.0], index=[idx[0]])]
for a, b in zip(mends[:-1], mends[1:]):
    u = D.universe(a, "pit500"); seg = (1 + dr.loc[a:b].iloc[1:][u].fillna(0)).cumprod().mean(axis=1) * level
    level = seg.iloc[-1]; pieces.append(seg)
ewn = pd.concat(pieces); ewn = ewn[~ewn.index.duplicated()].reindex(idx).ffill() * CAPITAL
navs["Top 500 equal-weight (fair yardstick, no costs)"] = ewn
st = stats(ewn); st.update(Turnover_pa=np.nan, Costs_Rs=0, Tax_Rs=0); res["Top 500 equal-weight (fair yardstick, no costs)"] = st
tbl = pd.DataFrame(res).T
print(tbl.round(3).to_string())
# yearly returns
yr = pd.DataFrame({k: v.groupby(v.index.year).last() for k, v in navs.items()})
yr = yr.pct_change(); first_year = pd.DataFrame({k: [v.groupby(v.index.year).last().iloc[0]/v.iloc[0]-1] for k,v in navs.items()}, index=[idx[0].year])
yr.iloc[0] = first_year.iloc[0]
# rupee path, year-end values
yv = pd.DataFrame({k: v.groupby(v.index.year).last() for k, v in navs.items()})
# drawdown episodes for main + nifty
def episodes(nav, n=5):
    dd = nav / nav.cummax() - 1; out = []; peak = nav.index[0]; in_dd = False
    for t, x in dd.items():
        if x == 0:
            if in_dd: out.append((peak, trough, t, mn)); in_dd = False
            peak = t
        else:
            if not in_dd: in_dd = True; mn = 0
            if x < mn: mn = x; trough = t
    if in_dd: out.append((peak, trough, None, mn))
    e = pd.DataFrame(out, columns=["Peak", "Bottom", "Recovered", "Fall"]).sort_values("Fall").head(n)
    e["Rupees lost from peak"] = [nav.loc[p] - nav.loc[b] for p, b in zip(e.Peak, e.Bottom)]
    for c in ["Peak","Bottom","Recovered"]: e[c] = e[c].map(lambda x: x.date() if x is not None and pd.notna(x) else "not yet")
    return e
ep = {k: episodes(navs[k]) for k in ["Monthly, stay invested", "Monthly, full cash in downtrend", "Monthly, half cash in downtrend", "Nifty 50 index (price)"]}
for k, e in ep.items(): print(k); print(e.round(3).to_string())
# current picks
t = D.close.index[-1]; uni = D.universe(t, "survivor_n500"); sc = D.scores(t, uni).head(15)
px = D.close.loc[t, sc.index]; slot = CAPITAL / 15
i = D.close.index.get_loc(t)
picks = pd.DataFrame({"Stock": [s.replace(".NS","") for s in sc.index], "Score (0-1)": sc.values.round(3),
    "12m return (skip 1m)": (D.close.iloc[i-21][sc.index].values / D.close.iloc[i-252][sc.index].values - 1),
    "1y volatility": D.vol.iloc[i][sc.index].values, "Price Rs": px.values.round(2),
    "Shares for Rs 13,333": (slot // (px.values * 1.003)).astype(int)})
picks["Amount Rs"] = (picks["Shares for Rs 13,333"] * picks["Price Rs"]).round(0)
trend_now = dict(date=str(t.date()), nifty=float(D.nifty.loc[t]), dma200=float(D.dma200.loc[t]))
print(picks.to_string()); print(trend_now)
# trades
tr = pd.DataFrame(extra["Monthly, stay invested"]["trades"], columns=["Date","Side","Stock","Shares","Price","Realised gain Rs"])
# save
with pd.ExcelWriter(f"{out}/momentum_2lakh_backtest.xlsx") as xw:
    t2 = tbl.copy(); t2.index.name = "Strategy"; t2.to_excel(xw, sheet_name="Summary")
    yr.to_excel(xw, sheet_name="Yearly returns"); yv.round(0).to_excel(xw, sheet_name="Year-end value Rs")
    r0 = 0
    for k, e in ep.items():
        pd.DataFrame({k: []}).to_excel(xw, sheet_name="Worst drawdowns", startrow=r0); e.to_excel(xw, sheet_name="Worst drawdowns", startrow=r0+1, index=False); r0 += len(e) + 4
    picks.to_excel(xw, sheet_name="Picks Dec 2026", index=False)
    tr.to_excel(xw, sheet_name="Trade log (monthly)", index=False)
    pd.DataFrame({k: v.resample("ME").last() for k, v in navs.items()}).round(0).to_excel(xw, sheet_name="Monthly value Rs")
tbl.to_csv(f"{out}/summary.csv"); yr.to_csv(f"{out}/yearly.csv")
json.dump(dict(trend_now=trend_now), open(f"{out}/trend_now.json","w"))
# charts
cols = {"Monthly, stay invested":"#1f6feb","Monthly, full cash in downtrend":"#2da44e","Monthly, half cash in downtrend":"#bf8700",
        "Nifty 50 index (price)":"#d1495b","Nifty 500 index (price)":"#8250df","Top 500 equal-weight (fair yardstick, no costs)":"#6e7781"}
fig, ax = plt.subplots(2, 1, figsize=(11, 8.5), sharex=True, gridspec_kw={"height_ratios": [3, 1.4]})
for k, c in cols.items():
    s = navs[k]; ax[0].plot(s.index, s, color=c, lw=2.2 if k.startswith("Monthly") else 1.3, ls="--" if "equal" in k else "-", label=k)
for k in ["Monthly, stay invested", "Monthly, full cash in downtrend", "Nifty 50 index (price)"]:
    s = navs[k]; ax[1].plot(s.index, (s / s.cummax() - 1) * 100, color=cols[k], lw=1.3, label=k)
ax[0].set_yscale("log"); ax[0].set_ylabel("Value of Rs 2 lakh (log scale)")
fmt=matplotlib.ticker.FuncFormatter(lambda v, p: f"Rs {v/1e5:.0f}L"); ax[0].yaxis.set_major_formatter(fmt); ax[0].yaxis.set_minor_formatter(fmt)
ax[0].set_title("15-stock momentum, Rs 2 lakh, Jan 2014 to Dec 2026, after Zerodha costs, slippage and tax")
ax[0].legend(frameon=False, fontsize=8.5); ax[0].grid(alpha=.3, which="both")
ax[1].set_ylabel("Fall from peak %"); ax[1].legend(frameon=False, fontsize=8); ax[1].grid(alpha=.3)
fig.text(0.01, 0.005, "Education only. Universe: top 500 NSE stocks by traded value each month (current listings only). Indices exclude dividends.", fontsize=8, color="#555")
plt.tight_layout(rect=(0, 0.02, 1, 1)); plt.savefig(f"{out}/chart_2lakh.png", dpi=140)
# weekly vs monthly chart
fig, ax = plt.subplots(figsize=(11, 4.5))
for k, c in [("Monthly, stay invested", "#1f6feb"), ("Weekly, stay invested", "#cf222e"), ("Monthly, full cash in downtrend", "#2da44e"), ("Weekly, full cash in downtrend", "#fb8f44")]:
    ax.plot(navs[k].index, navs[k], color=c, label=k, lw=1.6)
ax.set_yscale("log"); fmt=matplotlib.ticker.FuncFormatter(lambda v, p: f"Rs {v/1e5:.0f}L"); ax.yaxis.set_major_formatter(fmt); ax.yaxis.set_minor_formatter(fmt)
ax.legend(frameon=False, fontsize=9); ax.grid(alpha=.3, which="both"); ax.set_title("Weekly vs monthly rebalancing, after costs and tax")
plt.tight_layout(); plt.savefig(f"{out}/chart_weekly_vs_monthly.png", dpi=140)
