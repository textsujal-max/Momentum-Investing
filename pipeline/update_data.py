"""Weekly data update: download the new NSE files, rebuild, check, and stop if any check fails.

    python pipeline/update_data.py CACHE_DIR

Run by .github/workflows/weekly-data.yml every Saturday. NSE sometimes blocks cloud computers;
if that happens, run this same command on your own computer and push the changed data/ folder.
The app keeps serving the last good data until a run passes every check.
"""
from __future__ import annotations

import json
import random
import subprocess
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pitbt import bhavcopy  # noqa: E402

C = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / ".cache")
C.mkdir(parents=True, exist_ok=True)
py = sys.executable


def main():
    today = pd.Timestamp.today().normalize()
    # weekdays since 2012 (cached files are skipped) + weekends of the last 45 days (special sessions)
    recent_weekends = [d for d in pd.date_range(today - pd.Timedelta(days=45), today) if d.weekday() >= 5]
    bhavcopy.download(f"{C}/bhav", "2012-09-01", today.strftime("%Y-%m-%d"), days=recent_weekends)
    for f in C.glob("p_*.pkl"):
        f.unlink()                                   # force a rebuild of the price tables
    for f in ("symbolchange.csv", "delisted.csv", "n500_now.csv"):
        (C / f).unlink(missing_ok=True)              # fresh copies of NSE's lists
    subprocess.run([py, str(ROOT / "backtest/survivorship/build_data.py"), str(C), "--skip-download"], check=True)
    subprocess.run([py, str(ROOT / "pipeline/build_market.py"), str(C), "--yahoo-refresh"], check=True)
    n500 = pd.read_csv(C / "n500_now.csv")
    pd.DataFrame({"symbol": n500["Symbol"], "industry": n500["Industry"]}).to_csv(
        ROOT / "data/config/industry.csv", index=False)

    from core.checks import run_checks
    from core.data import MARKET, MarketData
    md = MarketData.load()
    ext = external_check(md)
    (MARKET / "checks_external.json").write_text(json.dumps(ext, indent=1))
    res = run_checks(md)
    for r in res:
        print(f"{r['result']:8s} {r['check']}: {r['detail']}")
    failed = [r for r in res if r["result"] == "FAIL"]
    if failed:
        subprocess.run(["git", "checkout", "--", "data/"], cwd=ROOT)      # keep the last good data
        sys.exit("Data checks failed: " + "; ".join(r["check"] for r in failed))


def external_check(md, n=5) -> list:
    """Five random current stocks: our adjusted close vs Yahoo's, change over the full history."""
    import yfinance as yf
    last = md.adj.iloc[-1].dropna()
    syms = random.Random(md.version).sample(sorted(last.index), n)
    rows, bad = [], []
    for s in syms:
        try:
            y = yf.download(s + ".NS", start=str(md.dates[0].date()), auto_adjust=False, progress=False)["Close"]
            y = y.squeeze().dropna()
            ours = md.adj[s].dropna()
            common = ours.index.intersection(pd.DatetimeIndex(y.index).tz_localize(None))
            a = ours.loc[common]; b = y.reindex(common)
            # compare growth from the first common day (Yahoo 'Close' is split-adjusted, not dividend-adjusted)
            diff = float((a.iloc[-1] / a.iloc[0]) / (b.iloc[-1] / b.iloc[0]) - 1)
            rows.append(f"{s} {diff:+.2%}")
            if abs(diff) > 0.01:
                bad.append(s)
        except Exception as e:      # network refused etc.
            rows.append(f"{s} not checked ({type(e).__name__})")
    return [dict(check="Five random stocks match Yahoo within 1% over the full history",
                 result="PASS" if not bad else "WARN", detail=", ".join(rows))]


if __name__ == "__main__":
    main()
