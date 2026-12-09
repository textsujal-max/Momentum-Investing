## How a stock ends up in your portfolio

1. **Universe.** Start with a list, for example the Nifty 500.
2. **Remove flagged stocks.** Anything in the trade-to-trade segment (BE/BZ), on a tight 2% or 5% price band, on the ASM/GSM surveillance lists (when NSE is reachable), or on your own exclusion list.
3. **Measure momentum.** For each stock: return over the last 12 months skipping the latest month ("12-1"), over 6 months, and over 3 months. The latest month is skipped because very recent winners often dip back.
4. **Score.** Each return becomes a rank from 0 to 100 (100 = strongest). The Momentum Score is the average. With *risk-adjusted* on, each return is divided by the stock's volatility first, so smooth climbers beat jumpy ones.
5. **Filters.** Price above its 200-day average, enough daily trading (liquidity), and optionally a 12-month return above the cash rate.
6. **Pick the top N** (15 by default). A **buffer** keeps a stock you already hold until it falls below rank 2N, which cuts needless trading.
7. **Market trend rule.** If the index is below its 200-day average, stay invested, go half to cash, or go fully to cash. Cash earns a liquid-fund rate.
8. **Size.** Equal money in each stock, rounded down to whole shares, with leftover cash used where it fits best.
9. **Rebalance** monthly (or weekly, every 2 weeks, quarterly) and repeat.

## How the backtest stays honest

- Decisions on day *t* use only prices up to day *t*. Trades happen at the **next** day's close.
- Every buy and sell pays a cost (default 0.25% each way).
- Idle cash earns the cash rate.
- 18 automated tests check the maths against answers worked out by hand (`pytest -q`).

## Known limits (read these)

- **Survivorship bias.** Past years use today's index members, so the backtest looks too good. The "All names, equal weight" line shows how much of the return comes just from that.
- **Flags are today's.** A stock flagged today is removed from the whole history.
- **Free data.** Yahoo Finance can have gaps. Check the Data health tab.
- **Tax.** Short-term capital gains tax (20% on gains held under a year) is not deducted. Monthly momentum trading creates mostly short-term gains.
- **Index lines are price-only.** The Nifty lines exclude dividends (about 1.2% a year).

## Words

- **CAGR**: average yearly growth rate.
- **Max drawdown**: the biggest fall from a peak to a low.
- **Sharpe ratio**: return above cash per unit of risk. Above 1 is good.
- **Turnover**: how much of the portfolio is traded.

*Education and research only. Not investment advice.*
