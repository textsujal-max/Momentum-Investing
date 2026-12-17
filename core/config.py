"""One typed settings object per run (spec section 10). A run is fully described by its
config plus the data version, so the same config always gives the same result.

Defaults are listed in `default_config(strategy_id)`. Every field says which calculation uses it.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields, replace

STRATEGIES = {
    "A": "Stock momentum",
    "B": "Momentum + trend filter",
    "C": "Momentum + low volatility",
    "D": "ETF dual momentum",
    "E": "Adaptive asset allocation",
    "F": "Factor rotation",
    "G": "Core-satellite (B + E)",
}
STOCK = ("A", "B", "C")
# Stock lists a stock strategy may pick from (point-in-time: the list as it was on each date).
UNIVERSES = {
    "NIFTY500": "Nifty 500",
    "NIFTY50": "Nifty 50",
    "NIFTYNEXT50": "Nifty Next 50",
    "NIFTY100": "Nifty 100",
    "NIFTY200": "Nifty 200",
    "MIDCAP150": "Nifty Midcap 150",
    "SMALLCAP250": "Nifty Smallcap 250",
}
ETF = ("D", "E", "F")
ONE_LINERS = {
    "A": "15 Nifty 500 stocks with the strongest steady rise over 6 and 12 months; monthly.",
    "B": "Same as A, but only half invested when the market is below its 200-day average.",
    "C": "30 stocks that are both rising and calm (low volatility); monthly.",
    "D": "Best 2 of Nifty 50, Nasdaq 100 and gold ETFs on 12 months; cash if they lag a liquid fund.",
    "E": "Best 3 of 6 ETFs on 6 months, calmer ones get more money; cash if they lag.",
    "F": "Rotates between factor baskets (momentum, low-vol, equal-weight), US tech, gold and cash.",
    "G": "Half in B (stocks) and half in E (ETFs), reset to 50/50 every month.",
}


@dataclass
class Controls:
    """Drawdown controls (spec section 9). Each is off unless switched on."""
    vol_target: bool = False            # 2
    vol_target_level: float = 0.18      # 18% a year for stocks, 10% for ETF mixes
    vol_floor: float = 0.30
    dd_brake: bool = False              # 3
    dd_brake_pct: float = 0.20
    trailing_stop: bool = False         # 4 (A, B, C)
    trailing_stop_pct: float = 0.25
    own_trend_exit: bool = False        # 5 (A, B, C)
    sector_cap: bool = False            # 6 (A, B, C)
    sector_max_stocks: int = 4
    sector_max_weight: float = 0.30
    lowvol_tilt: float = 0.0            # 8 (A, B): 0 to 0.5
    gold_cash_sleeve: float = 0.0       # 9: share kept in GOLDBEES + liquid fund (half each)


@dataclass
class RunConfig:
    strategy: str = "A"
    # Basics
    start: str = "2014-01-01"
    end: str | None = None
    capital: float = 200_000.0
    benchmark: str = "Nifty 500 TRI (approx)"
    # Stock selection (A, B, C)
    universe: str = "NIFTY500"          # which stock list to pick from (see UNIVERSES)
    min_price: float = 20.0
    max_price: float = 0.0              # 0 = none
    min_traded_value_cr: float = 0.0    # 6-month median traded value, Rs crore
    momentum: str = "blend"             # blend | nse | 12-1 | 6-1 | 3m
    risk_adjusted: bool = True
    top_n: int = 15
    buffer: float = 2.0
    weighting: str = "equal"            # equal | inverse_vol | score_capped
    reweight: str = "off"               # off | trim | full
    expensive_rule: str = "spread"      # spread | leave_cash | next_stock
    min_trade_rs: float = 2000.0
    min_trade_pct: float = 0.01
    # Rebalancing
    freq: str = "monthly"               # weekly | monthly | quarterly | half-yearly
    quarter_anchor: str = "feb"         # feb (Feb-May-Aug-Nov) | mar (Mar-Jun-Sep-Dec)
    tranches: int = 1
    # ETF strategies (D, E, F)
    etfs: list = field(default_factory=list)
    top_k: int = 2
    etf_lookback: int = 12              # months; 0 = blend 1-3-6-12
    vol_days: int = 60
    etf_trade_threshold: float = 0.05
    weight_step: float = 0.05
    sleeve_extra_cost: float = 0.0025   # F: extra cost per side on sleeve switches
    # Core-satellite (G)
    core: str = "B"
    satellite: str = "E"
    core_weight: float = 0.5
    # Market trend
    regime_index: str = "NIFTY500"      # NIFTY500 | NIFTY50
    regime_def: str = "price_slope"
    dma: int = 200
    band: float = 0.0
    confirm_days: int = 1
    regime_check: str = "rebalance"     # rebalance | daily
    action_up: str = "invest"           # invest | wide_buffer
    action_side: str = "invest"         # invest | 75 | fewer | wide_buffer | hurdle (ETF)
    action_down: str = "invest"         # invest | 50 | 0 | gold | lowvol | own_trend
    controls: Controls = field(default_factory=Controls)
    # Costs and tax
    execution: str = "next_close"       # next_close | next_open
    slippage_stock: float = 0.0015
    slippage_etf: float = 0.0005
    costs: bool = True
    tax: bool = True
    slab: float = 0.15
    tax_cash_interest: bool = True
    cash_fixed_rate: float | None = None
    # Reproduce the 16 Dec 2026 research numbers (old charges, calendar-year tax, flat 6% cash ...)
    legacy: bool = False

    # ------------------------------------------------------------------ helpers
    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)

    @classmethod
    def from_dict(cls, d: dict) -> "RunConfig":
        d = dict(d)
        c = d.pop("controls", {}) or {}
        known = {f.name for f in fields(cls)}
        return cls(controls=Controls(**c), **{k: v for k, v in d.items() if k in known})

    @classmethod
    def from_json(cls, s: str) -> "RunConfig":
        return cls.from_dict(json.loads(s))

    def with_(self, **kw) -> "RunConfig":
        ctrl = kw.pop("controls", None)
        out = replace(self, **kw)
        if ctrl is not None:
            out = replace(out, controls=ctrl if isinstance(ctrl, Controls) else replace(self.controls, **ctrl))
        return out

    def changed_from_default(self) -> dict:
        d0 = asdict(default_config(self.strategy)); d1 = asdict(self)
        out = {k: v for k, v in d1.items() if k != "controls" and d0.get(k) != v}
        out.update({f"controls.{k}": v for k, v in d1["controls"].items() if d0["controls"].get(k) != v})
        return out

    def validate(self, first_date=None, last_date=None, universe_from: dict | None = None) -> list[str]:
        import pandas as pd
        errs = []
        s = pd.Timestamp(self.start); e = pd.Timestamp(self.end) if self.end else (last_date or s)
        uses_stocks = self.strategy in STOCK or (self.strategy == "G" and (self.core in STOCK or self.satellite in STOCK))
        if self.universe not in UNIVERSES:
            errs.append(f"Unknown stock list {self.universe}.")
        elif uses_stocks and self.universe != "NIFTY500":
            frm = (universe_from or {}).get(self.universe)
            if frm is None and universe_from is not None:
                errs.append(f"The {UNIVERSES[self.universe]} list is not in this data snapshot.")
            elif frm is not None and s < pd.Timestamp(frm):
                errs.append(f"The {UNIVERSES[self.universe]} list is only checked from {pd.Timestamp(frm).date()}; "
                            f"pick a later start date.")
        if first_date is not None and s < pd.Timestamp(first_date) + pd.DateOffset(months=13):
            errs.append(f"Start date must be at least 13 months after data begins "
                        f"({(pd.Timestamp(first_date) + pd.DateOffset(months=13)).date()}).")
        if last_date is not None and self.end and e > pd.Timestamp(last_date):
            errs.append(f"End date is after the last data day ({pd.Timestamp(last_date).date()}).")
        if (e - s).days < 3 * 365 - 3:
            errs.append("Pick a period of at least 3 years; shorter tests mostly show luck.")
        if not 10_000 <= self.capital <= 10_00_00_000:
            errs.append("Capital must be between Rs 10,000 and Rs 10 crore.")
        if not 5 <= self.top_n <= 50:
            errs.append("Number of holdings must be between 5 and 50.")
        if not 1.0 <= self.buffer <= 3.0:
            errs.append("Buffer must be between 1.0 and 3.0.")
        if self.strategy in ETF and self.etfs and self.top_k > len(self.etfs):
            errs.append("Top k cannot be more than the number of ETFs chosen.")
        if not 1 <= self.tranches <= 4:
            errs.append("Tranches must be 1 to 4.")
        if self.strategy == "G" and (self.core == "G" or self.satellite == "G"):
            errs.append("Core-satellite cannot contain itself.")
        return errs

    def describe(self, data_version: str = "") -> str:
        """One-line run description, copied into every download."""
        bits = [f"{self.strategy} {STRATEGIES[self.strategy]}", f"{self.start} to {self.end or 'latest'}",
                f"Rs {self.capital:,.0f}", self.freq]
        if self.strategy in STOCK:
            bits += [f"{self.top_n} stocks", f"buffer {self.buffer}", f"momentum {self.momentum}"]
        if self.strategy in ETF:
            bits += [f"top {self.top_k}", f"{self.etf_lookback or 'blend'}m lookback"]
        if self.action_down != "invest":
            bits.append(f"downtrend: {self.action_down}")
        ch = [k for k in self.changed_from_default() if k not in ("start", "end", "capital")]
        if ch:
            bits.append("changed: " + ", ".join(ch))
        bits.append("costs on" if self.costs else "costs off")
        bits.append(f"tax on (slab {self.slab:.0%})" if self.tax else "tax off")
        if self.legacy:
            bits.append("LEGACY research rules")
        if data_version:
            bits.append(f"data {data_version}")
        return " | ".join(bits)


ETF_D = ["NIFTYBEES", "MON100", "GOLDBEES"]
ETF_E = ["NIFTYBEES", "JUNIORBEES", "MIDCAP(index)", "BANKBEES", "MON100", "GOLDBEES"]


def default_config(strategy: str = "A", **kw) -> RunConfig:
    """Defaults that reproduce the dashboard strategies (spec section 4)."""
    c = RunConfig(strategy=strategy)
    if strategy == "B":
        c = c.with_(regime_def="price_dma", regime_index="NIFTY50", action_down="50", action_side="invest")
    elif strategy == "C":
        c = c.with_(top_n=30, buffer=1.5, controls=Controls(lowvol_tilt=0.5))
    elif strategy == "D":
        c = c.with_(etfs=list(ETF_D), top_k=2, etf_lookback=12)
    elif strategy == "E":
        c = c.with_(etfs=list(ETF_E), top_k=3, etf_lookback=6, vol_days=60)
    elif strategy == "F":
        c = c.with_(etfs=["Momentum 30", "Low-vol 30", "Equal-weight N500", "MON100", "GOLDBEES"], top_k=2,
                    etf_lookback=6, vol_days=60)
    elif strategy == "G":
        c = c.with_(core="B", satellite="E", core_weight=0.5)
    return c.with_(**kw) if kw else c
