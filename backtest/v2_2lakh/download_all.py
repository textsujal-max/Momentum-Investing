import sys, os, pandas as pd, yfinance as yf
d = sys.argv[1]; os.makedirs(f"{d}/chunks", exist_ok=True)
eq = pd.read_csv(f"{d}/equity_l.csv"); eq.columns=[c.strip() for c in eq.columns]
syms = sorted(set(eq["SYMBOL"]) | set(pd.read_csv(f"{d}/n500.csv")["Symbol"]))
tick = [s + ".NS" for s in syms] + ["^NSEI", "^CRSLDX"]
for i in range(0, len(tick), 200):
    f = f"{d}/chunks/c{i:05d}.pkl"
    if os.path.exists(f): continue
    df = yf.download(tick[i:i+200], start="2012-01-01", end="2026-12-09", auto_adjust=True, progress=False, threads=True)
    df[["Close","Volume"]].to_pickle(f); print(i, flush=True)
parts = [pd.read_pickle(f"{d}/chunks/{f}") for f in sorted(os.listdir(f"{d}/chunks"))]
pd.concat([p["Close"] for p in parts], axis=1).to_pickle(f"{d}/all_close.pkl")
pd.concat([p["Volume"] for p in parts], axis=1).to_pickle(f"{d}/all_volume.pkl")
print("done")
