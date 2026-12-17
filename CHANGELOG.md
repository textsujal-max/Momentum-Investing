# Changelog of maths changes

Every change to how a number is calculated is listed here with its date, so old screenshots can be explained.

## 17 Dec 2026: Momentum Lab v2 engine (`core/`)

Default results, 1 Jan 2014 to 16 Dec 2026, ₹2 lakh, same data snapshot.

| Strategy | Dashboard (research rules) after costs / after tax | New engine after costs / after tax |
|---|---|---|
| A Stock momentum | 22.2% / 18.9% | 22.7% / 20.2% |
| B A + trend filter | 20.3% / 17.2% | 21.8% / 19.5% |
| C Momentum + low vol | 18.6% / 15.9% | 18.6% / 16.6% |
| D ETF dual momentum | 14.3% / 13.5% | 13.0% / 11.1% |
| E Adaptive asset allocation | 15.9% / 13.7% | 16.7% / 14.0% |
| F Factor rotation | 19.1% / 16.2% | 19.9% / 16.7% |
| G Core-satellite | 18.5% / 15.8% | 19.6% / 16.9% |

The `legacy` setting reproduces the dashboard numbers for A, B and C exactly (same 1,385 / 1,480 / 2,004 trades);
tests/test_golden.py checks this on every pull request.

What changed and why:
1. **Tax year**: tax is now worked out per financial year (1 Apr to 31 Mar) and paid on the last trading day of March, not per calendar year.
2. **Set-off**: a long-term loss can no longer reduce short-term gains (the law does not allow it). Short-term losses can still reduce either. Unused losses carry forward 8 years (new).
3. **Dated tax rates**: 15% STCG / 10% LTCG above ₹1 lakh before 23 Jul 2024, LTCG tax-free before 1 Apr 2018 (with the 31 Jan 2018 price rule), 20% / 12.5% above ₹1.25 lakh after. The old code used 20% / 12.5% in every year, which overstated tax in 2014 to 2024. Plus 4% cess (new).
4. **Charges**: dated table in data/config/charges.csv (NSE 0.00325% until Sep 2024, 0.00297% from Oct 2024, 0.00307% now; GST 15% before Jul 2017). Equity ETFs pay STT only on sells (0.001%); gold and international ETFs pay none.
5. **Winners can be trimmed**: new "Reweight kept holdings" setting (off by default to keep the strategy rules the same).
6. **G reset costs**: the monthly 50/50 reset now pays charges on the money moved.
7. **Cash**: the liquid fund earns the yearly 91-day T-bill yield minus 0.2% (was a flat 6%); its interest is taxed at your slab (30% default).
8. **ETF strategies**: whole units, real charges, and an asset is traded only when its target weight moves by 5 points or it enters / leaves (drift is not traded). D's number also moved because one 2016 decision fell on a Sunday Muhurat session; that single switch explains most of D's gap (a reminder of "timing luck").
9. **Stock rules**: ranks are taken after the filters (was before); a stock needs 252 trading days of history; whole real shares are bought (not split-adjusted units); after a cut, holdings are topped back up when the trend recovers; trades under ₹2,000 or 1% of the portfolio are skipped (except opening a position); a tax bill is paid by selling the largest holding first.
10. **Metrics**: one set of monthly definitions; the risk-free rate is the liquid fund's own return (the research code mixed daily and monthly Sharpe and a fixed 6%).
