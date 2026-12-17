# Rules for AI developers working on this repository

- Read the developer spec first: https://claude.ai/artifact/Ryy6Qwz4ceCNcGzqT6Kdyh (sections 3 to 16).
- Work one milestone / one feature per pull request.
- Never change engine maths (anything in `core/`) without a failing test first. Any change to a result number
  needs a test showing old and new values, an entry in CHANGELOG.md, and `python pipeline/golden.py --write`.
- Run `pytest` before every commit (about 1 minute). Keep every test green.
- `core/` never touches the network and never imports Streamlit. Only `pipeline/` downloads data.
- The app (`app/`) only collects settings and draws results; calculations live in `core/`.
- The app never places broker orders. Broker access, when it comes, is read-only.
- Write plain-English comments: the owner is learning to code.

Layout: `core/` engine (calc, costs, tax, regime, strategies, engine, metrics, api, checks) ·
`app/` Streamlit pages (entry `app/Home.py`) · `pipeline/` offline data build and weekly update ·
`data/market/` checked Parquet snapshot · `data/config/` editable tables (charges, T-bill rates, ETF list) ·
`pitbt/`, `mlab/`, `research/` older research code kept for reference and for the legacy reproduction.
