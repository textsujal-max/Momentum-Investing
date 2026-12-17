"""Record (or check) the golden numbers for strategies A to G on the stored data snapshot.

    python pipeline/golden.py            # print current numbers
    python pipeline/golden.py --write    # store them in tests/golden_v2.json (only with a CHANGELOG entry!)
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import engine, metrics as M  # noqa: E402
from core.config import default_config  # noqa: E402
from core.data import MarketData  # noqa: E402

END = "2026-12-16"


def compute(md):
    out = {}
    sleeves = engine.sleeve_navs(md, default_config("F", end=END))
    for s in "ABCDEFG":
        row = {}
        for tax in (False, True):
            r = engine.run(default_config(s, end=END, tax=tax), md, _sleeves=sleeves if s == "F" else None)
            k = "after_tax" if tax else "after_costs"
            row[k] = dict(cagr=round(M.cagr(r.nav), 5), max_dd=round(M.worst_drawdown(r.nav)["depth"], 5),
                          trades=int(len(r.trades)))
        out[s] = row
    for s in "ABC":
        r = engine.run(default_config(s, end=END, legacy=True, tax=False), md)
        rt = engine.run(default_config(s, end=END, legacy=True, tax=True), md)
        out[s]["legacy"] = dict(cagr=round(M.cagr(r.nav), 5), cagr_tax=round(M.cagr(rt.nav), 5),
                                max_dd=round(M.worst_drawdown(r.nav)["depth"], 5), trades=int(len(r.trades)))
    return out


if __name__ == "__main__":
    res = compute(MarketData.load())
    print(json.dumps(res, indent=1))
    if "--write" in sys.argv:
        (ROOT / "tests" / "golden_v2.json").write_text(json.dumps(res, indent=1))
