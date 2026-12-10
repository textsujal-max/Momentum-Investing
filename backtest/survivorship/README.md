# Removing survivorship bias from the momentum backtest

**Short answer:** once the backtest only uses stocks that were really in the Nifty 500 at the time, including the ones that later delisted, the 15-stock monthly momentum strategy makes **19.0% a year after costs and tax** (2014 to Dec 2026), not 29.4%. That is still well ahead of the Nifty 500 index (13.1% a year, price only). The worst fall stays about the same, around -44%.

Education and research only. Nothing here places orders.

![OLD vs NEW](../../results/survivorship/old_vs_new.png)

## What "survivorship bias" means

Imagine judging a school by interviewing only the students who graduated. The ones who dropped out are missing, so the school looks better than it is. A backtest built from **today's** list of stocks has the same problem. Companies that went bust, were suspended or were taken over are gone from today's list, and stocks that grew into the Nifty 500 only because they went up are in it.

The OLD backtest had two versions of this problem:
1. It downloaded prices from Yahoo Finance for stocks listed **today**, so any company that delisted between 2014 and 2026 was missing.
2. Its "universe" was the 500 most traded of those stocks. That is not the Nifty 500, which NSE picks by company size (free-float market value).

## What was changed

| # | Fix | How |
|---|-----|-----|
| 1 | **Nifty 500 as it really was on every month-end** since 2013 | Took today's official list and walked backwards through **100 NSE Indices press releases** (about 1,600 additions and removals) that changed the Nifty 500. Result: [`data/universe/nifty500_point_in_time.csv`](../../data/universe/nifty500_point_in_time.csv) (date, symbol). All 168 month-ends could be rebuilt, so **no month uses the fallback**. The fallback (top 500 by traded value from all stocks, including later-delisted ones) is still built and used as a check (row S3 below). |
| 2 | **Prices for stocks that no longer trade** | Downloaded NSE's own daily price file (the "bhavcopy") for all 3,533 trading sessions from Sep 2012 to Dec 2026, including Saturday/Sunday budget and Muhurat sessions. These files include every stock that traded that day, dead or alive. |
| 3 | **Splits and bonuses** | NSE's files show the real traded price, so a 1:1 bonus looks like a 50% crash. In most years NSE did not adjust its "previous close" field, so splits and bonuses are found from the price gap at the open: a jump to a "split-like" ratio (1/2, 1/5, 1/10, 2/3 and so on) that is far bigger than the 20% daily price limit allows. About 1,710 events were found. Checked against known ones: Reliance bonus 2017 and 2024, Infosys bonuses 2014/2015/2018, HDFC Bank split 2019 and bonus 2025, Bajaj Finance splits 2016/2025, CESC 1:10 split 2021. A crash that happens during the day (like Yes Bank in March 2020) is kept as a real loss. Log: [`data/corporate_actions_log.csv`](../../data/corporate_actions_log.csv) |
| 4 | **Ticker renames** | NSE's rename list, plus 16 renames that list misses, found because the share's ISIN code stayed the same (for example PHILIPCARB to PCBL, BURGERKING to RBA, CASTROL to CASTROLIND). [`data/symbol_renames_found_by_isin.csv`](../../data/symbol_renames_found_by_isin.csv) |
| 5 | **Delisting rule** | If a held stock stops trading for good: merger, takeover or buy-back means it is **sold at its last traded price**. Suspended, compulsorily delisted, liquidated or insolvent means it is **worth zero (-100%)**. 130 former Nifty 500 stocks stopped trading in the period: 66 counted at last price, 64 as zero. The full list with the reason for each is in [`data/stocks_that_stopped_trading.csv`](../../data/stocks_that_stopped_trading.csv). Hand-checked insolvency cases (DHFL, Reliance Capital, Lakshmi Vilas Bank and others) are in [`data/delisting_overrides.csv`](../../data/delisting_overrides.csv). Every exit is logged. |
| 6 | **Filters as of each date** | A stock can only be bought if it was in the normal EQ series **on that day**, not in BE or BZ (trade-for-trade). A stock that did not trade on a day cannot be bought or sold that day. |

Same as before: monthly rebalance, 15 stocks, equal weight, Rs 2 lakh, score = average rank of 12-1 and 6-1 month return divided by 1-year volatility, keep a holding while it ranks in the top 30, Zerodha costs, 0.15% slippage, STCG/LTCG tax, signal at the month-end close and trades at the next day's close.

## Results, 1 Jan 2014 to 9 Dec 2026 (after costs and tax)

| | OLD (biased) | NEW (fixed) |
|---|---:|---:|
| Rs 2 lakh grew to | Rs 56.2 lakh | **Rs 19.1 lakh** |
| CAGR (yearly return) | 29.4% | **19.0%** |
| Worst fall from peak | -43.1% | **-43.7%** |
| Sharpe ratio | 0.90 | **0.64** |
| Turnover (share of portfolio replaced per year, one side) | 337% | 339% |
| Costs paid | Rs 4.46 lakh | Rs 2.19 lakh |
| Tax paid | Rs 9.55 lakh | Rs 3.53 lakh |
| Delisting events hit | 0 (impossible: data had none) | 0 |
| With "half cash when Nifty is below its 200-day average" | 26.6%, worst fall -35.0% | **17.3%, worst fall -32.8%** |
| With "full cash" in downtrends | 22.6%, worst fall -34.5% | **15.5%, worst fall -33.1%** |
| Nifty 500 index (price, no dividends) | 13.1% | 13.1% |
| Nifty 50 index (price, no dividends) | 11.6% | 11.6% |

The OLD row was re-run today with the original engine ([`backtest/v2_2lakh/engine.py`](../v2_2lakh/engine.py), unchanged) and gives 29.4%, close to the 29.6% reported earlier. The small gap comes from Yahoo data refreshed since then.

### Year by year

| Year | OLD | NEW | Nifty 500 (price) |
|---|---:|---:|---:|
| 2014 | 67.9% | 64.9% | 37.6% |
| 2015 | 30.4% | -5.9% | -0.7% |
| 2016 | -22.0% | -9.7% | 3.8% |
| 2017 | 122.1% | 67.7% | 35.9% |
| 2018 | -5.2% | -14.4% | -3.4% |
| 2019 | 1.4% | 4.9% | 7.7% |
| 2020 | 104.2% | 67.2% | 16.7% |
| 2021 | 43.2% | 84.6% | 30.2% |
| 2022 | 2.7% | 1.7% | 3.0% |
| 2023 | 68.4% | 33.5% | 25.8% |
| 2024 | 34.2% | 9.4% | 15.2% |
| 2025 | -9.6% | -12.6% | 6.7% |
| 2026 (to 9 Dec) | 25.5% | 12.7% | 1.7% |

### Where the 10 points went

| Step | CAGR |
|---|---:|
| OLD: Yahoo prices, today's listed stocks, 500 most traded | 29.4% |
| S1: same method on NSE data | 28.3% |
| S2: add stocks that later delisted, with the delisting rule | 26.2% |
| S3: BE/BZ filter as of each date instead of today's list | 30.0% |
| **NEW: the real Nifty 500 on each date** | **19.0%** |

In plain words:
* **Dead stocks cost about 2 points a year** (S1 to S2). Leaving out companies that later failed made the old result look better.
* **The biggest change is the universe itself** (S3 to NEW, about 11 points). "The 500 most traded stocks" is not the Nifty 500. In the S3 run, **45% of all buys were stocks that were not in the Nifty 500 at that time**, and they made about half of its profit. These are smaller, heavily traded stocks that often run up fast. Many of them were probably on NSE's ASM/GSM surveillance lists, which we cannot check for past dates (see below). So the 30% is not a result you could count on.
* S3 is higher than S2 because the OLD run removed every stock that is in BE/BZ **today**. Several of those were fine (and rising) years ago, so removing them was its own look-ahead mistake.

## Sanity check against NSE's momentum indices

NSE's own momentum indices use the same idea (risk-adjusted 6 and 12 month return) on the same universe, so they are a good yardstick. Yearly total-return figures are from NSE Indices' April 2026 whitepaper; 2026 is estimated from NSE's daily index files.

| | 2014 to 2026 CAGR |
|---|---:|
| Nifty500 Momentum 50 TRI | 20.7% |
| Nifty200 Momentum 30 TRI | 18.3% |
| NEW, before costs and tax (15 stocks, monthly) | 25.1% |
| NEW set up like the index (50 stocks, twice a year), before costs and tax | **21.4%** |
| NEW, after costs and tax | 19.0% |

**When our code is set up like the index, it lands within 0.7 points a year of the real index.** That is good evidence that the rebuilt universe and price data are right. Our 15-stock monthly version is 4.4 points a year ahead of Nifty500 Momentum 50 before costs, under the 5-point line. Then costs (Rs 2.2 lakh) and tax (Rs 3.5 lakh) take about 6 points a year away.

Years with a gap of more than 5 points between NEW (before costs) and Nifty500 Momentum 50 (full table: [`results/survivorship/vs_momentum_indices.csv`](../../results/survivorship/vs_momentum_indices.csv)):
* **2020 (+55 points) and 2021 (+21):** the index only rebalances twice a year, and in 2020 NSE also cancelled its March review because of COVID. Our monthly version swapped into the stocks recovering after the March 2020 crash within weeks. The index was still holding its pre-crash picks until late June.
* **2022 (+16) and 2026 (+9):** monthly rebalancing got out of falling winners faster than a twice-a-year index.
* **2015 (-14), 2024 (-10), 2023 (-7), 2016 (-5):** in choppy markets, trading every month means buying stocks just before they reverse, and a 15-stock portfolio is hit harder by a few bad picks than a 50-stock index.
* **2014 (+8), 2017 (+5):** strong trends, where 15 equal-weighted stocks beat 50 size-weighted ones.
* All our numbers are price returns (no dividends). The indices include dividends, worth roughly 1 point a year, so the real gap is about 1 point bigger than shown.

## Filters that only use today's data, or are missing

| Filter | Status |
|---|---|
| BE / BZ (trade-for-trade) | **As of each date**, from the series in NSE's daily file |
| Stock must have traded that day to buy or sell | **As of each date** |
| Price above Rs 20 | **As of each date**, on the real traded price. The OLD engine used Yahoo's back-adjusted price, a small look-ahead. |
| Nifty 500 membership | **As of each date** |
| ASM / GSM / ESM surveillance lists | **Not applied.** NSE does not publish old lists as files we can download, and its website API is blocked from here. If you add dated lists to `data/`, the engine can use them. |
| Pledge > 20%, circuit-limit stocks | **Not applied** (no history) |
| Delisting reason (merger vs bust) | Uses NSE's delisted list, the stock's last series, and a hand-checked list. It is "what was known when it stopped trading", plus 15 hand-checked insolvency cases. |

## Known limits

* **No dividends.** Both OLD and NEW are close to price-only here. OLD used Yahoo prices that include dividends, which favoured OLD by under 1 point a year.
* **Demergers** (for example Sintex in 2017) are not adjusted. The spun-off company's value shows as a one-day fall. None of the stocks NEW bought had one while held.
* About 25 of the 1,600 index changes did not fit perfectly (listed in [`data/universe/rebuild_issues.csv`](../../data/universe/rebuild_issues.csv)). Each affects one stock for a few months. Temporary "spin-off" members, which NSE adds for a few days at a demerger, are left out.
* Delisted stocks are counted as sold on the first day they do not trade. In a real merger you would get the acquirer's shares a few weeks later.

## How to re-run

```bash
pip install -r requirements.txt          # plus: sudo apt install poppler-utils  (for pdftotext)
python backtest/survivorship/parse_press_releases.py .cache   # Nifty 500 changes (optional, CSV is in git)
python backtest/survivorship/build_data.py .cache             # downloads NSE files (~1.5 GB), builds tables
python backtest/v2_2lakh/download_all.py .cache/yahoo         # OLD data (needs equity_l.csv and n500.csv in that folder)
python backtest/survivorship/compare.py .cache .cache/yahoo results/survivorship
python backtest/survivorship/chart.py .cache results/survivorship
pytest -q
```

Code: [`pitbt/`](../../pitbt) (`symbols.py`, `bhavcopy.py`, `universe.py`, `delisting.py`, `engine.py`). Tests: [`tests/test_pitbt.py`](../../tests/test_pitbt.py).
