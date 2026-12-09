"""Bond math, checked against the O'Hare 2018 official statement's own prices.

The statement reports a price and a yield for every CUSIP, which makes it a
ready-made test vector: pricing the stated yield has to reproduce the stated
price.
"""

import datetime as dt

import pytest

from munibond.bondmath import (
    coupon_dates,
    days_30_360,
    de_minimis_depth,
    de_minimis_threshold,
    modified_duration,
    price_from_schedule,
    price_from_yield,
    price_to_worst_scheduled,
    yield_from_price,
    yield_from_schedule,
)

DATED = dt.date(2018, 12, 12)

# (coupon, yield, redemption date, redemption price, stated price)
OS_VECTORS = [
    (0.05, 0.0229, dt.date(2020, 1, 1), 100.0, 102.801),    # 2018A 2020 serial
    (0.05, 0.0245, dt.date(2021, 1, 1), 100.0, 105.073),    # 2018A 2021 serial
    (0.05, 0.0339, dt.date(2029, 1, 1), 100.0, 113.616),    # 2018A 2029 serial
    (0.05, 0.0347, dt.date(2029, 1, 1), 100.0, 112.889),    # 2018A 2030, to call
    (0.04, 0.0427, dt.date(2043, 1, 1), 100.0, 95.963),     # 2018A 2043 discount term
    (0.05, 0.0407, dt.date(2029, 1, 1), 100.0, 107.607),    # 2018A 2048, to call
    (0.04375, 0.0450, dt.date(2053, 1, 1), 100.0, 97.830),  # 2018A 2053 discount
    (0.05, 0.0385, dt.date(2029, 1, 1), 100.0, 109.509),    # 2018B 2048, to call
    (0.04, 0.0418, dt.date(2044, 1, 1), 100.0, 97.219),     # 2018B 2044 discount
    (0.04472, 0.04472, dt.date(2049, 1, 1), 100.0, 100.000),  # 2018C taxable par
]


@pytest.mark.parametrize("coupon,ytm,redeem_date,redeem,expected", OS_VECTORS)
def test_scheduled_price_matches_official_statement(coupon, ytm, redeem_date, redeem, expected):
    price = price_from_schedule(coupon, ytm, DATED, DATED, redeem_date, redeem)
    assert price == pytest.approx(expected, abs=0.01)


@pytest.mark.parametrize("coupon,ytm,redeem_date,redeem,expected", OS_VECTORS)
def test_scheduled_yield_inverts_the_price(coupon, ytm, redeem_date, redeem, expected):
    solved = yield_from_schedule(coupon, expected, DATED, DATED, redeem_date, redeem)
    assert solved == pytest.approx(ytm, abs=1e-4)


def test_days_30_360_handles_the_long_first_coupon():
    # 12 Dec 2018 to 1 Jul 2019 is 199 days on a 30/360 basis, which makes the
    # first coupon longer than a regular half year.
    assert days_30_360(DATED, dt.date(2019, 7, 1)) == 199
    assert days_30_360(dt.date(2019, 1, 1), dt.date(2019, 7, 1)) == 180
    assert days_30_360(dt.date(2019, 1, 31), dt.date(2019, 7, 31)) == 180


def test_long_first_coupon_changes_the_price_materially():
    """The regular-period approximation misprices the front of the curve."""
    scheduled = price_from_schedule(0.05, 0.0229, DATED, DATED, dt.date(2020, 1, 1))
    regular = price_from_yield(0.05, 1.0538, 0.0229)
    assert scheduled == pytest.approx(102.801, abs=0.01)
    assert abs(scheduled - regular) > 0.1


def test_coupon_dates_step_back_from_maturity():
    # Every scheduled date after settlement, including the short first period.
    assert coupon_dates(dt.date(2020, 1, 1), DATED) == [
        dt.date(2019, 1, 1), dt.date(2019, 7, 1), dt.date(2020, 1, 1)
    ]


def test_first_coupon_drops_the_skipped_short_period():
    """Interest "commencing July 1, 2019" means no payment on 1 Jan 2019."""
    dates = coupon_dates(dt.date(2020, 1, 1), DATED, first_coupon=dt.date(2019, 7, 1))
    assert dates == [dt.date(2019, 7, 1), dt.date(2020, 1, 1)]


@pytest.mark.parametrize("coupon,ytm,redeem_date,redeem,expected", OS_VECTORS)
def test_official_statement_prices_hold_with_the_stated_first_coupon(
    coupon, ytm, redeem_date, redeem, expected
):
    """The O'Hare bonds pay their first coupon on 1 July 2019."""
    price = price_from_schedule(
        coupon, ytm, DATED, DATED, redeem_date, redeem, first_coupon=dt.date(2019, 7, 1)
    )
    assert price == pytest.approx(expected, abs=0.01)


def test_price_to_worst_prefers_the_call_for_a_premium_bond():
    price, which = price_to_worst_scheduled(
        0.05, 0.0407, DATED, DATED, dt.date(2048, 1, 1), dt.date(2029, 1, 1)
    )
    assert which == dt.date(2029, 1, 1)
    assert price == pytest.approx(107.607, abs=0.01)


def test_price_to_worst_prefers_maturity_for_a_discount_bond():
    price, which = price_to_worst_scheduled(
        0.04, 0.0427, DATED, DATED, dt.date(2043, 1, 1), dt.date(2029, 1, 1)
    )
    assert which == dt.date(2043, 1, 1)
    assert price < 100.0


def test_yield_price_round_trip():
    price = price_from_yield(0.05, 20.0, 0.04)
    assert yield_from_price(0.05, 20.0, price) == pytest.approx(0.04, abs=1e-9)


def test_par_bond_prices_at_par():
    assert price_from_yield(0.04, 10.0, 0.04) == pytest.approx(100.0, abs=1e-9)


def test_de_minimis_threshold_and_depth():
    assert de_minimis_threshold(95.0, 24.0) == pytest.approx(94.0)
    # The 2043 4% at 95.963 sits above its threshold, so there is no breach.
    assert de_minimis_depth(95.963, 24.06) == 0.0
    assert de_minimis_depth(90.0, 24.0) == pytest.approx(4.0)


def test_duration_rises_with_maturity():
    short = modified_duration(0.05, 5.0, 0.04)
    long = modified_duration(0.05, 30.0, 0.04)
    assert 0 < short < long


def test_zero_tenor_returns_redemption():
    assert price_from_yield(0.05, 0.0, 0.04) == 100.0


# ---------------------------------------------------------------------------
# Settling after the dated date
#
# The first schedule-based implementation accrued the opening coupon from the
# bond's dated date however far in the past that was, so pricing a 2018 bond
# for settlement in 2040 paid twenty-two years of interest in a single coupon
# and the price came out absurdly high. These pin the correct behaviour.
# ---------------------------------------------------------------------------
def test_a_seasoned_bond_prices_sensibly_long_after_issue():
    price = price_from_schedule(
        0.05, 0.0407, DATED, dt.date(2040, 2, 1), dt.date(2048, 1, 1),
        first_coupon=dt.date(2019, 7, 1),
    )
    # Eight years of a 5% coupon against a 4.07% yield: a modest premium.
    assert 100.0 < price < 110.0


def test_price_converges_to_par_as_settlement_approaches_maturity():
    maturity = dt.date(2048, 1, 1)
    prices = [
        price_from_schedule(0.05, 0.0407, DATED, settle, maturity,
                            first_coupon=dt.date(2019, 7, 1))
        for settle in (dt.date(2020, 1, 1), dt.date(2030, 1, 1),
                       dt.date(2040, 1, 1), dt.date(2047, 7, 1))
    ]
    assert prices == sorted(prices, reverse=True), "a premium must decay toward par"
    assert prices[-1] == pytest.approx(100.0, abs=1.0)


def test_a_discount_bond_rises_toward_par_as_it_shortens():
    maturity = dt.date(2048, 1, 1)
    prices = [
        price_from_schedule(0.03, 0.0450, DATED, settle, maturity,
                            first_coupon=dt.date(2019, 7, 1))
        for settle in (dt.date(2020, 1, 1), dt.date(2035, 1, 1), dt.date(2047, 7, 1))
    ]
    assert prices == sorted(prices), "a discount must rise toward par"
    assert prices[-1] == pytest.approx(100.0, abs=1.0)


def test_accrued_interest_is_never_negative():
    """A skipped first period must not produce a negative accrual."""
    clean = price_from_schedule(
        0.05, 0.05, DATED, DATED, dt.date(2030, 1, 1),
        first_coupon=dt.date(2019, 7, 1),
    )
    # Priced at its own coupon, a bond settling on its dated date is at par.
    assert clean == pytest.approx(100.0, abs=0.35)
