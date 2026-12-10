"""Step 3: picture of OLD vs NEW.  python backtest/survivorship/chart.py CACHE_DIR OUT_DIR"""
import sys, pandas as pd, matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
C, OUT = sys.argv[1], sys.argv[2]
navs = pd.read_pickle(f"{C}/navs.pkl"); summ = pd.read_csv(f"{OUT}/summary.csv", index_col=0)
O, N = "OLD as reported (Yahoo, today's listed stocks)", "NEW: real Nifty 500 on each date + all fixes"
B = "Nifty 500 index (price)"
fig = plt.figure(figsize=(12, 9)); g = fig.add_gridspec(3, 2, height_ratios=[3, 1.3, 2])
ax = fig.add_subplot(g[0, :]); ax2 = fig.add_subplot(g[1, :], sharex=ax); ax3 = fig.add_subplot(g[2, :])
for k, c, lab in [(O, "#cf222e", "OLD (biased)"), (N, "#1f6feb", "NEW (fixed)"), (B, "#6e7781", "Nifty 500 index")]:
    s = navs[k]; ax.plot(s.index, s, color=c, lw=2 if k != B else 1.2, label=f"{lab}: Rs {s.iloc[-1]/1e5:.1f} lakh")
    ax2.plot(s.index, (s / s.cummax() - 1) * 100, color=c, lw=1.1)
ax.set_yscale("log"); f = matplotlib.ticker.FuncFormatter(lambda v, p: f"Rs {v/1e5:.0f}L")
ax.yaxis.set_major_formatter(f); ax.yaxis.set_minor_formatter(matplotlib.ticker.NullFormatter()); ax.grid(alpha=.3, which="both"); ax.legend(frameon=False)
ax.set_title("Rs 2 lakh in the 15-stock momentum strategy, Jan 2014 to Dec 2026, after costs and tax")
ax2.set_ylabel("Fall from peak %"); ax2.grid(alpha=.3)
steps = [O, "S1 OLD method on NSE data (today's survivors, today's BE/BZ list)",
         "S2 + stocks that later delisted, with the delisting rule", "S3 + BE/BZ filter as of each date (not today's list)", N]
labels = ["OLD\n(Yahoo,\ntoday's stocks)", "Same method,\nNSE data", "+ delisted\nstocks", "+ BE/BZ as of\neach date", "NEW: real\nNifty 500\nthen"]
v = [summ.loc[s, "CAGR"] * 100 for s in steps]
bars = ax3.bar(labels, v, color=["#cf222e", "#e8a0a0", "#e8a0a0", "#e8a0a0", "#1f6feb"])
for b_, x in zip(bars, v): ax3.text(b_.get_x() + b_.get_width() / 2, x + 0.4, f"{x:.1f}%", ha="center", fontsize=10)
ax3.set_ylabel("CAGR %"); ax3.set_ylim(0, max(v) + 5); ax3.set_title("What each fix does to yearly return (CAGR)")
plt.tight_layout(); plt.savefig(f"{OUT}/old_vs_new.png", dpi=110)
