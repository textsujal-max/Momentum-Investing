"""How it works: plain explanations, every formula, glossary, limits."""
import streamlit as st

import ui
from core.config import ONE_LINERS, STRATEGIES

st.title("How it works")
st.write("Plain words first, the technical name in brackets.")

with st.expander("The seven strategies", expanded=True):
    for k, v in STRATEGIES.items():
        st.markdown(f"**{k}. {v}** · {ONE_LINERS[k]}")

with st.expander("How a backtest runs, day by day"):
    st.markdown("""
The app pretends to be a Zerodha account with ₹2 lakh and replays every trading day since 2014:
1. Cash waits in a **liquid fund** and earns that year's 91-day T-bill yield minus 0.2%.
2. If a stock we hold **stopped trading** for good, it is sold at its last price (merger, buy-out) or written to zero (suspension, insolvency).
3. Orders decided **yesterday** are done at **today's close** (sells first, then buys), in **whole shares**, paying real charges.
4. On the **last trading day of the financial year** (31 March) the year's capital-gains tax is paid from cash.
5. On a **signal day** (last trading day of the month) the strategy looks only at prices up to that close and decides what to hold tomorrow.

Nothing from the future is ever used (no look-ahead), and the stock list on each date is the **Nifty 500 as it was then** (no survivorship bias). You can also pick from Nifty 50, Next 50, 100, 200, Midcap 150 or Smallcap 250, each as it was on that date (rebuilt from NSE press releases; Midcap 150 and Smallcap 250 from Oct 2016; before 2021 up to 3% of names may differ).\n\n**If one share costs more than a slot** (for example a ₹1 lakh share when each slot is ₹13,000), the default is to spread that slot's money over the stocks you hold, so nothing sits idle. You can instead leave it in cash or take the next affordable stock.
""")

with st.expander("Momentum and volatility formulas"):
    st.markdown("""
* **Return with a skip** R(L, S) = P[t − S] ÷ P[t − L] − 1. "12-1" means L = 252 days, S = 21 days (the last month is skipped because very recent winners tend to dip back).
* **Volatility** σ = standard deviation of daily returns over 252 days × √252 (needs 200 valid days; daily moves capped at ±50%).
* **Risk-adjusted momentum** M = R ÷ σ.
* **Score A/B** = (percentile rank of M(252,21) + percentile rank of M(126,21)) ÷ 2; only stocks whose 12-1 return is positive.
* **Score C** = average of the rank of A's score and the rank of low volatility.
* **NSE style** = z-scores of 6- and 12-month risk-adjusted returns averaged to Z; score = 1 + Z if Z ≥ 0, else 1 ÷ (1 − Z).
* **Eligible stock**: in the index that day, normal EQ series, price above ₹20, 252 days of history, traded in the last 5 sessions. Filters come first, ranks after. Ties are broken alphabetically.
* **Buffer**: a held stock is kept while its rank is within N × 2 (C: N × 1.5).
* **ETF strategies** measure returns in calendar months. An ETF is held only if it beat the liquid fund over the same months. E and F weight the chosen ETFs by 1 ÷ their 60-day volatility, rounded to 5% steps.
""")

with st.expander("Charges (Zerodha delivery, dated table in data/config/charges.csv)"):
    st.markdown("""
| Charge | Rate |
|---|---|
| Brokerage | ₹0 |
| STT | 0.1% on buy and sell (equity ETFs 0.001% on sell only; gold and international ETFs none) |
| NSE transaction charge | 0.00307% (earlier years use the rate of the time) |
| SEBI fee | ₹10 per crore |
| GST | 18% of transaction + SEBI charges |
| Stamp duty | 0.015% on buys |
| DP charge | ₹15.34 per stock sold per day |
| Slippage (not a charge) | 0.15% per side for stocks, 0.05% for ETFs |
""")

with st.expander("Tax (resident individual)"):
    st.markdown("""
* Each purchase is a **lot**; sales use the oldest lots first (**FIFO**).
* Gains are grouped by **financial year** (1 April to 31 March).
* **Shares and equity ETFs**, long term after 12 months. Sold before 23 Jul 2024: short-term 15%, long-term 10% above ₹1 lakh (long-term gains were tax-free before 1 Apr 2018). Sold from 23 Jul 2024: short-term 20%, long-term 12.5% above ₹1.25 lakh.
* **Gold and international ETFs**: short term at your slab; long term (12 months from 23 Jul 2024, 36 months before) at 12.5% (20% before; indexation ignored).
* **Liquid-fund interest**: taxed at your slab each year. Default slab: **15%** (change it under Costs and tax).
* **Set-off**: a short-term loss can reduce short- or long-term gains; a **long-term loss can only reduce long-term gains**. Unused losses carry forward for 8 years.
* 4% cess is added. Surcharge is ignored. Shares bought before 1 Feb 2018 use the 31 Jan 2018 price rule.
* Simplifications: gold ETFs bought between Apr 2023 and Jul 2024 had special rules (not modelled); liquid-fund interest is taxed yearly rather than on redemption.
""")

with st.expander("Market regimes and drawdown controls"):
    st.markdown("""
* **Uptrend**: Nifty 500 above its 200-day average and that average rising over the last 21 days. **Downtrend**: below and falling. **Sideways**: everything else.
* Other rules: price vs 200-DMA, 50/200 cross, absolute momentum, breadth, vote of three. Optional band (e.g. 2%) and confirmation days to avoid whipsaws.
* Controls: trend filter, volatility target, drawdown brake, trailing stop, own-trend exit, sector cap, more holdings, low-volatility tilt, gold and cash sleeve, faster ETF signal. Each is shown next to its cost.
""")

with st.expander("Results and metrics"):
    st.markdown("""
* **CAGR** = (final ÷ start)^(1 ÷ years) − 1, shown before costs, after costs (how funds report) and after costs and tax (what you keep).
* **Sharpe** = average monthly return above the liquid fund × 12 ÷ (monthly volatility × √12). **Sortino** uses only down months.
* **Worst drawdown** = biggest fall from a previous peak. **Calmar** = CAGR ÷ worst drawdown.
* **Beta, alpha, capture, tracking error, information ratio, t-stat** compare monthly returns with the benchmark. A t-stat below 2 means the edge may be luck.
* **Probabilistic Sharpe** = the chance the true Sharpe is above zero, given the sample length, skew and fat tails.
""")

with st.expander("Glossary"):
    st.markdown("""
**Universe**: the list a strategy may choose from on a date. **Point-in-time**: using only what was known then.
**Survivorship bias**: testing only today's survivors, which hides the losers. **Look-ahead bias**: using any future fact.
**Rebalance**: recomputing the target and trading towards it. **Turnover**: value traded in a year ÷ average portfolio value.
**TRI**: price index plus reinvested dividends. **DMA**: moving average of daily closes.
""")

with st.expander("Limits (please read)", expanded=True):
    st.markdown("""
* Backtests are an **upper bound**: real fills, missed days and your own behaviour in a fall usually make live results worse.
* Stock dividends are not included (about 1% a year understated). Benchmarks are "TRI (approx)".
* ASM/GSM surveillance history is not free; today's lists must be checked by hand.
* The sector cap uses today's industry labels.
* Pick settings before looking at recent results, prefer settings whose neighbours are also good, and paper-trade for at least three rebalances before using money.
* This app never places orders.
""")
ui.footer()
