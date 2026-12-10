# Dual Momentum for India: results in plain English

**What it is.** Gary Antonacci's Dual Momentum. Once a month:
1. *Relative momentum*: of a few big assets (Indian stocks, US stocks, gold) pick the one that rose most over the last 12 months.
2. *Absolute momentum*: hold it only if it also beat a liquid fund over those 12 months. Otherwise hold the liquid fund.

**How we tested it.** ₹2 lakh, month-end signal, trade at the next day's close (no peeking), 0.10% cost per buy and per sell,
liquid fund = India 91-day T-bill yield by year minus 0.2% fee. Indices: Nifty 500, S&P 500 and gold converted to rupees, plus
a typical dividend yield. A second test uses real NSE ETFs (NIFTYBEES, JUNIORBEES, MON100, GOLDBEES) from 2012.
Code: `mlab/dual_momentum.py` (engine), `tests/test_dual_momentum.py` (16 hand-checked tests), `research/dual_momentum_backtest.py` (this report).

## Oct 2006 to Dec 2026 (covers the 2008 crash)

| Strategy | Yearly return (CAGR) | Worst fall | Sharpe |
|---|---|---|---|
| Dual momentum classic: India vs US, else cash | 12.0% | -46% | 0.37 |
| Dual momentum + gold | 12.5% | -45% | 0.38 |
| Dual momentum + gold, after Indian tax | 10.6% | -45% | 0.29 |
| Dual momentum + gold, hold top 2 (50/50) | 13.3% | **-21%** | 0.53 |
| Dual momentum + gold, 1-3-6-12 month blend | 14.2% | -27% | 0.46 |
| Absolute momentum only: Nifty 500 or cash | 5.8% | -46% | 0.02 |
| Buy & hold Nifty 500 | 12.1% | -64% | 0.36 |
| Buy & hold S&P 500 in rupees | 14.7% | -44% | 0.47 |
| Buy & hold 60% India / 20% US / 20% gold | 14.1% | -46% | 0.57 |

## Real ETFs, Apr 2012 to Dec 2026

| Strategy | CAGR | Worst fall |
|---|---|---|
| ETF DM: NIFTYBEES vs MON100, else liquid fund | 13.0% | -41% |
| ETF DM + GOLDBEES | 10.8% | -37% |
| Buy & hold NIFTYBEES | 12.5% | -36% |
| Buy & hold MON100 | 22.9% | -37% |

## What it means

* The classic 12-month version **did not beat simply holding the Nifty 500** over 20 years (12.0% vs 12.1%), and lost to a
  simple 60/20/20 India/US/gold mix. Its real gift was a smaller crash: -46% instead of -64%.
* 12 months is not a magic number in India: 6 months gave 15.4%, 9 months 14.5%, 15 months 10.4%. Results move a lot with this
  one choice, which is a warning sign about how reliable any one setting is.
* Holding the top 2 instead of 1 halved the worst fall (-21%). This is the most useful finding.
* Using absolute momentum alone on Indian stocks worked badly (5.8%): it often sold late and bought back late (2011, 2013, 2022, 2026).
* Stock momentum (the Momentum Lab strategy) earned much more. The honest point-in-time test from the v2 backtest gave
  29.6% a year after costs and tax (2014-2026). Adding dual-momentum filters to it (stock must beat cash, go to cash when the
  Nifty 500 is below its 200-day average) cut the worst fall from -46% to -30% for a few points less return
  (this run uses today's Nifty 500 list, so its absolute numbers are inflated by survivorship bias; compare the two rows to each other only).

## Caveats
Indices are price data plus an assumed dividend yield; gold uses COMEX futures x USD/INR; T-bill yields are rounded yearly averages.
MON100 often traded at a premium to its NAV (2022-2024) because of RBI overseas-investment limits; the backtest uses market price.
Tax: Jul-2024 rules, 30% slab, loss carry-forward ignored. Past results do not promise future returns. Education only, not advice.
