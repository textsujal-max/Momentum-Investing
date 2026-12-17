"""Turn results/dashboard/data.json into small CSV files the dashboard page reads.

Run:  python research/dashboard/export_csv.py results/dashboard
Writes results/dashboard/web/*.csv. Short keys (A..G, N50, N500, ...) name each series.
"""
import json
import sys
from pathlib import Path

import pandas as pd

D = Path(sys.argv[1] if len(sys.argv) > 1 else "results/dashboard")
W = D / "web"
W.mkdir(parents=True, exist_ok=True)
j = json.loads((D / "data.json").read_text())

SHORT = {"Nifty 50 TRI (approx)": "N50", "Nifty 500 TRI (approx)": "N500", "GOLDBEES (gold ETF)": "GOLD",
         "MON100 (Nasdaq 100 ETF)": "MON100", "Momentum 30 sleeve": "MOM30", "Low-vol 30 sleeve": "LV30",
         "Equal-weight Nifty 500": "EW500"}
sk = lambda k: SHORT.get(k, k)
keys = j["keys"]
group = {k: ("strategy" if k in j["strategies"] else "benchmark" if k in j["benchmarks"] else "reference") for k in keys}
LABEL = {**j["labels"], "N50": "Nifty 50 TRI", "N500": "Nifty 500 TRI"}

# ---- metrics: one row per series
rows = []
for k in keys:
    m = dict(j["summary"][k])
    info = j["info"].get(k, {})
    t = j["tax"].get(k, {})
    rows.append(dict(key=sk(k), name=(LABEL[k] if k in j["strategies"] else
                                      {"N50": "Nifty 50 TRI", "N500": "Nifty 500 TRI"}.get(sk(k), k)),
                     group=group[k], **m,
                     AfterTaxCAGR=t.get("after_tax"), TaxDrag=t.get("drag"),
                     Turnover=info.get("turnover"), CostsRs=info.get("costs"),
                     SwitchesPerYear=info.get("switches_pa"),
                     CAGR_2014_2019=j["subperiods"]["2014-2019"][k], CAGR_2020_2026=j["subperiods"]["2020-2026"][k]))
pd.DataFrame(rows).to_csv(W / "metrics.csv", index=False, float_format="%.6g")


def wide(block, name, step=1, nd=5):
    df = pd.DataFrame({sk(k): block[k] for k in keys})
    df.insert(0, "date", block["dates"])
    df = df.iloc[::step]
    df.round(nd).to_csv(W / name, index=False)


wide(j["weekly"], "nav_weekly.csv", nd=0)
wide(j["drawdown"], "drawdown_weekly.csv", nd=4)
wide(j["vol1y"], "vol1y_weekly.csv", step=2, nd=4)
r36 = pd.DataFrame({sk(k): j["roll36"][k] for k in keys}); r36.insert(0, "month", [d[:7] for d in j["roll36"]["dates"]])
r36.dropna(subset=["A"]).round(4).to_csv(W / "rolling3y.csv", index=False)

# ---- monthly returns (long: month, key, ret) + regime of the month
mon = []
months = sorted(j["monthly"][keys[0]].keys())
reg = j["monthly_regime"]
for i, mth in enumerate(months):
    row = dict(month=mth, regime=reg[i] if i < len(reg) else None)
    for k in keys:
        row[sk(k)] = j["monthly"][k][mth]
    mon.append(row)
pd.DataFrame(mon).round(5).to_csv(W / "monthly.csv", index=False)

# ---- yearly
yr = pd.DataFrame({sk(k): {y: v[k] for y, v in j["yearly"].items()} for k in keys})
yr.index.name = "year"; yr.round(4).reset_index().to_csv(W / "yearly.csv", index=False)

# ---- rolling distribution (key, window, min, q1, median, q3, max, mean)
rd = [dict(key=sk(k), window=f"{w}Y", min=v[0], q1=v[1], median=v[2], q3=v[3], max=v[4], mean=v[5])
      for k in keys for w, v in j["rolldist"][k].items()]
pd.DataFrame(rd).round(4).to_csv(W / "rolling_dist.csv", index=False)

# ---- correlation (long)
cr = [dict(a=sk(a), b=sk(b), corr=j["corr"][a][b]) for a in keys for b in keys]
pd.DataFrame(cr).round(3).to_csv(W / "correlation.csv", index=False)

# ---- regimes (decided at each month start)
rg = [dict(regime=g, key=sk(k), **v) for g, d in j["regime"].items() for k, v in d.items()]
pd.DataFrame(rg).round(4).to_csv(W / "regimes.csv", index=False)

# ---- episodes (long)
ep = [dict(episode=e["name"], kind=e["kind"], start=e["start"], end=e["end"], key=sk(k), ret=e[k])
      for e in j["episodes"] for k in keys]
pd.DataFrame(ep).round(4).to_csv(W / "episodes.csv", index=False)

# ---- holdings timeline for the allocation strategies
tl = []
for s, segs in j["timeline"].items():
    for g in segs:
        d = (pd.Timestamp(g["end"]) - pd.Timestamp(g["start"])).days
        tl.append(dict(strategy=s, asset=g["asset"], start=g["start"], end=g["end"], days=d))
pd.DataFrame(tl).to_csv(W / "timeline.csv", index=False)

# ---- latest signal (momentum scores at the last month-end)
sg = []
cur = j["current"]
for s in ("D", "E", "F"):
    held = set(cur[s].split("+"))
    for a, v in cur[s + "_scores"].items():
        sg.append(dict(strategy=s, asset=a, score=v, held="yes" if a in held else "no", signal_date=cur[s + "_date"]))
pd.DataFrame(sg).round(4).to_csv(W / "signals.csv", index=False)

# ---- robustness grid
pd.DataFrame(j["grid"]).round(4).to_csv(W / "sensitivity.csv", index=False)
print(sorted(p.name for p in W.iterdir()))
for p in sorted(W.iterdir()):
    print(p.name, p.stat().st_size)
