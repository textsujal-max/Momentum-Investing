"""pitbt = point-in-time backtest.

Tools to remove survivorship bias from the momentum backtest:
  symbols   - follow ticker renames so one company keeps one name
  bhavcopy  - NSE daily price files (they include stocks that later delisted)
  universe  - Nifty 500 as it really was on each date
  delisting - what happens when a stock you hold stops trading
  engine    - the Rs 2 lakh backtest, using all of the above
"""
