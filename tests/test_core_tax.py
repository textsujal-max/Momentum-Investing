"""Tax engine (spec 7.2, 7.3, 14.1). Rupee answers worked out by hand."""
import pandas as pd
import pytest

from core import tax as T

CESS = 1.04


def test_financial_year():
    assert T.fy_of("2025-03-31") == 2024 and T.fy_of("2025-04-01") == 2025
    assert T.fy_name(2024) == "FY 2024-25"


def test_12_month_boundary():
    # bought 1 Jan 2024: 365 days later (1 Jan 2025) is NOT more than 12 months; 366 days is
    assert not T.is_long_term("2024-01-01", "2025-01-01")
    assert T.is_long_term("2024-01-01", "2025-01-02")


def test_fifo_lots():
    b = T.TaxBook(slab=0.3)
    b.buy("X", "2023-01-02", 10, 1000)        # Rs 100 a share
    b.buy("X", "2024-06-03", 10, 2000)        # Rs 200 a share
    g = b.sell("X", "2024-07-01", 15, 15 * 250)
    # oldest 10 first (long term, gain 1500), then 5 of the new lot (short term, gain 250)
    assert g == pytest.approx(1750)
    assert b.gains[2024] == pytest.approx({"lt_eq_10": 1500, "st_eq_15": 250})
    assert b.units("X") == pytest.approx(5)


def test_rate_switch_23_july_2024():
    assert T.bucket_for("equity", "2024-01-01", "2024-07-22") == "st_eq_15"
    assert T.bucket_for("equity", "2024-01-01", "2024-07-23") == "st_eq_20"
    assert T.bucket_for("equity", "2016-01-01", "2018-03-31") == "lt_exempt"
    assert T.bucket_for("equity", "2016-01-01", "2018-04-02") == "lt_eq_10"


def test_long_term_loss_never_reduces_short_term_gain():
    # FY 2025-26: STCG 1,00,000; LTCL 50,000 -> STCG still taxed in full at 20%; LT loss carried forward
    tax, pos, cf, _ = T.settle_year({"st_eq_20": 100_000, "lt_eq_125": -50_000}, 2025, 0.3)
    assert tax == pytest.approx(20_000 * CESS)
    assert cf == [[2025, "lt", 50_000]]


def test_short_term_loss_can_reduce_long_term_gain_and_exemption_after_setoff():
    # LTCG 2,00,000, STCL 30,000 -> LT 1,70,000 - 1,25,000 exemption = 45,000 at 12.5%
    tax, pos, cf, used = T.settle_year({"lt_eq_125": 200_000, "st_eq_20": -30_000}, 2025, 0.3)
    assert tax == pytest.approx(45_000 * 0.125 * CESS)
    assert used == pytest.approx(125_000) and cf == []


def test_exemption_1_lakh_before_fy_2024_25():
    tax, *_ = T.settle_year({"lt_eq_10": 150_000}, 2023, 0.3)
    assert tax == pytest.approx(50_000 * 0.10 * CESS)


def test_carry_forward_and_expiry_after_8_years():
    b = T.TaxBook(slab=0.3)
    b.book("2015-06-01", "st_eq_15", -10_000)
    assert b.settle(2015) == 0
    assert b.carried == [[2015, "st", 10_000]]
    b.book("2016-06-01", "st_eq_15", 4_000)
    assert b.settle(2016) == 0                       # covered by the carried loss
    assert b.carried == [[2015, "st", 6_000]]
    b.book("2024-06-01", "st_eq_15", 6_000)          # FY 2024-25 is 9 years later: loss expired
    assert b.settle(2024) == pytest.approx(6_000 * 0.15 * CESS)


def test_gold_and_international_etfs():
    # short term (<= 12 months) at the slab rate; long term after 23 Jul 2024 at 12.5% with no exemption
    assert T.bucket_for("other", "2025-01-01", "2025-06-01") == "st_slab"
    assert T.bucket_for("other", "2023-01-01", "2025-06-01") == "lt_oth_125"
    assert T.bucket_for("other", "2020-01-01", "2023-06-01") == "lt_oth_20"     # 36 months before the switch
    tax, *_ = T.settle_year({"st_slab": 10_000, "lt_oth_125": 10_000}, 2025, 0.30)
    assert tax == pytest.approx((3_000 + 1_250) * CESS)


def test_grandfathering_uses_31_jan_2018_price():
    b = T.TaxBook(slab=0.3, fmv_2018=lambda s: 150.0)
    b.buy("X", "2016-01-04", 10, 1000)               # cost Rs 100
    b.sell("X", "2019-01-04", 10, 2000)              # sold at Rs 200: cost becomes max(100, min(150, 200)) = 150
    assert b.gains[2018]["lt_eq_10"] == pytest.approx(500)


def test_write_off_books_full_loss():
    b = T.TaxBook()
    b.buy("X", "2025-01-01", 10, 5000)
    b.write_off("X", "2025-06-01")
    assert b.gains[2025]["st_eq_20"] == pytest.approx(-5000)


def test_legacy_rule_kept_for_reproduction():
    # the old rule let a long-term loss reduce short-term gains (not allowed by law)
    assert T.legacy_calendar_tax(100_000, -50_000) == pytest.approx(10_000)
