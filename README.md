# Momentum Lab

**Version 2 (strategy tester)** — open with `streamlit run app/Home.py`. Five pages:

- 🗓️ **This month**: today's target holdings for 7 strategies, whole shares for your capital, and the trade list
  versus your current holdings (paste or upload). Nothing is ever sent to your broker.
- 🧪 **Backtest**: pick one of 7 strategies (stock momentum, trend filter, momentum + low volatility, ETF dual
  momentum, adaptive asset allocation, factor rotation, core-satellite), change any setting, and see results
  before costs, after Zerodha charges and after Indian capital-gains tax; regimes, drawdown controls,
  trades, tax by financial year, sensitivity grid and Excel downloads.
- ⚖️ **Compare**: up to four runs side by side.
- 🩺 **Data health**: the data checks, delistings and corporate actions.
- 📘 **How it works**: every formula in plain words.

The engine (`core/`) simulates a real Zerodha account day by day on NSE's own daily files with the Nifty 500
as it was on each date (no survivorship bias). See [CHANGELOG.md](CHANGELOG.md) for the maths and
[docs/DEPLOY.md](docs/DEPLOY.md) to put it on the web. The older v1 dashboard (`app.py`) still works.

---

## Version 1 notes

A web dashboard to **screen, backtest and build** a momentum portfolio from Indian stocks (Nifty 500 and others) or ETFs.

- 🔎 **Screener**: ranks every stock by momentum (12-1, 6 and 3 month returns), with filters, and downloads to Excel
- 🧪 **Backtest**: growth of your capital, drawdowns, year-by-year returns versus the Nifty, with costs included
- 💼 **Portfolio**: exact buy and sell list, in whole shares, for your capital
- 🌡️ **Market trend**: index versus its 200-day average and market breadth, plus a "go to cash in a downtrend" rule you can test
- 🩺 **Data health**: missing data, repaired splits, excluded (flagged) stocks

Education and research only. It **never places orders**.

## Realistic (survivorship-free) backtest

The older backtest used today's stock list, which made returns look too good. The fixed version uses the Nifty 500 as it really was on each date, NSE's own daily price files (including stocks that later delisted), and a rule for stocks that stop trading. Result for the 15-stock monthly strategy, 2014 to 2026, after costs and tax: **19.0% a year (was 29.4%)**. Details, tables and how to re-run: [backtest/survivorship/README.md](backtest/survivorship/README.md).

## Run it on your computer

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Put it on the web (free)

1. Sign in at [share.streamlit.io](https://share.streamlit.io) with GitHub.
2. Click **Create app**, pick this repository, branch `main`, file `app.py`, then **Deploy**.

## Change the universe

- Pick another index from the sidebar (Nifty 500, 200, 100, Midcap 150, Smallcap 250).
- Edit `universes/etfs.csv` or `universes/custom.csv`, or add any new CSV with a `Symbol` column to `universes/`.
- Or choose "Paste my own symbols" in the sidebar.

## Check the maths

```bash
pytest -q
```

The tests compare the engine against answers worked out by hand: CAGR, drawdown, momentum returns, rebalance dates, costs, cash-in-downtrend, no look-ahead, split repair and order sizing.

## Files

| File | What it does |
|---|---|
| `app.py` | The dashboard |
| `mlab/universe.py` | Stock lists and the flagged-stock filter |
| `mlab/data.py` | Downloads prices, repairs missed splits, data checks |
| `mlab/engine.py` | Scores, picks, backtest, statistics, orders |
| `tests/test_engine.py` | The tests |
| `mlab/dual_momentum.py` | Dual Momentum (Antonacci) engine: India / US / gold / liquid fund, costs, Indian tax |
| `tests/test_dual_momentum.py` | Dual Momentum tests |
| `research/dual_momentum_backtest.py` | Dual Momentum backtest and benchmarks; results in `research/DUAL_MOMENTUM.md` |
| `HOW_IT_WORKS.md` | Plain-English explanation (also shown in the app) |
