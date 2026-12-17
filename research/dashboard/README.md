# Multi-strategy dashboard

Compares seven strategies (A-G) with the Nifty 50/500 on the survivorship-free data set, 2014 to today.

1. Build the point-in-time data first: `python backtest/survivorship/build_data.py .cache` (see that README).
2. Run the backtests and metrics: `python research/dashboard/build.py .cache results/dashboard` (about 4 minutes; `--quick` skips the sensitivity grid).
3. Export the CSVs the web page reads: `python research/dashboard/export_csv.py results/dashboard`.

`page/` holds the dashboard page source (HTML + d3 scripts) published as a Claude artifact.
