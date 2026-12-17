# Reconciliation: five trades checked by hand (spec 14.6)

Strategy A, default settings, 2025. "NSE close" is read straight from that day's bhavcopy file.
Fill price = close +0.15% for a buy, −0.15% for a sell (the slippage setting).

| Date | Action | Stock | Shares | NSE close | Close ± 0.15% | Engine price | Trade value | Charges by hand | Engine charges |
|---|---|---|---|---|---|---|---|---|---|
| 2025-04-01 | BUY | WOCKPHARMA | 79 | 1447.90 | 1450.07 | 1450.07 | ₹1,14,556 | ₹136.02 | ₹136.02 |
| 2025-04-01 | SELL | KIMS | 201 | 618.20 | 617.27 | 617.27 | ₹1,24,072 | ₹144.05 | ₹144.05 |
| 2025-08-01 | BUY | BEL | 321 | 377.20 | 377.77 | 377.77 | ₹1,21,263 | ₹143.99 | ₹143.99 |
| 2025-01-01 | BUY | KFINTECH | 94 | 1545.15 | 1547.47 | 1547.47 | ₹1,45,462 | ₹172.55 | ₹172.55 |
| 2025-06-02 | SELL | SHREECEM | 4 | 29410.00 | 29365.89 | 29365.88 | ₹1,17,464 | ₹137.20 | ₹137.20 |

Worked example, BEL buy of ₹1,21,263 (contract-note maths):
STT 0.1% = 121.26 · NSE 0.00307% = 3.72 · SEBI ₹10/crore = 0.12 · GST 18% × (3.72 + 0.12) = 0.69 ·
stamp 0.015% = 18.19 · total **₹143.99**. A sell adds the ₹15.34 DP charge and has no stamp duty.

Checked 17 Dec 2026. Repeat this when a new strategy or a new charges row is added.
