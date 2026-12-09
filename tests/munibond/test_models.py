"""Price and volume model behaviour."""

import datetime as dt

import pytest

from munibond.config import load_model
from munibond.costs import bid_ask, effective_spread_bp
from munibond.curves import load_curves
from munibond.models import Maturity
from munibond.pricing import Pricer, measure_amt_penalty, spread_tenor
from munibond.volume import VolumeModel, issue_totals, liquidity_tier


@pytest.fixture(scope="module")
def cfg():
    return load_model()


@pytest.fixture(scope="module")
def curves():
    return load_curves()


def bond(**overrides) -> Maturity:
    base = dict(
        series="2018A", tax_status="Non-AMT", maturity_year=2048, kind="Term",
        par=100_000_000.0, coupon=0.05, price=107.0, yield_at_issue=0.04,
        cusip="000000AA0",
    )
    base.update(overrides)
    m = Maturity(**base)
    m.maturity_date = dt.date(m.maturity_year, 1, 1)
    m.years_to_maturity = (m.maturity_date - dt.date(2018, 12, 12)).days / 365.25
    if m.priced_to_call:
        m.years_to_call = (dt.date(2029, 1, 1) - dt.date(2018, 12, 12)).days / 365.25
    m.years_to_worst = m.years_to_call or m.years_to_maturity
    from munibond.maturities import size_bucket

    m.size_bucket = size_bucket(m.par)
    return m


def make_pricer(cfg, curves, **kwargs):
    defaults = dict(
        as_of=dt.date(2018, 12, 4), rating_notch=6.0, issue_spread_adjust_bp=0.0,
        dated_date=dt.date(2018, 12, 12), call_date=dt.date(2029, 1, 1),
        first_coupon_date=dt.date(2019, 7, 1),
    )
    defaults.update(kwargs)
    return Pricer(cfg=cfg, curves=curves, **defaults)


# -- curves ------------------------------------------------------------------
def test_curve_interpolates_and_extrapolates_flat(curves):
    curve, _warn = curves.pick("tax_exempt", dt.date(2018, 12, 4))
    assert curve.at(10) == pytest.approx(0.0255)
    assert curve.at(12.5) == pytest.approx((0.0255 + 0.0282) / 2, abs=1e-4)
    assert curve.at(0.1) == curve.at(1)      # flat before the short end
    assert curve.at(50) == curve.at(30)      # flat past the long end


def test_curve_far_from_the_pricing_date_warns(curves):
    _curve, warn = curves.pick("tax_exempt", dt.date(2024, 1, 1))
    assert warn and "benchmark curve" in warn


# -- spread tenor ------------------------------------------------------------
def test_spread_tenor_uses_maturity_not_the_call():
    """A bond priced to a 2029 call still carries credit risk to 2048."""
    callable_bond = bond(priced_to_call=True)
    assert callable_bond.years_to_worst == pytest.approx(10.06, abs=0.05)
    assert spread_tenor(callable_bond) == pytest.approx(29.05, abs=0.05)


def test_two_callables_with_different_maturities_price_differently(cfg, curves):
    """The flaw this guards against: every callable collapsing to one tenor."""
    pricer = make_pricer(cfg, curves)
    near = pricer.predict(bond(maturity_year=2030, priced_to_call=True))
    far = pricer.predict(bond(maturity_year=2053, priced_to_call=True))
    assert far.predicted_yield > near.predicted_yield + 0.002


# -- structure adjustments ---------------------------------------------------
def test_amt_bonds_price_at_a_higher_yield(cfg, curves):
    pricer = make_pricer(cfg, curves, amt_penalty_bp=24.0)
    amt = pricer.predict(bond(tax_status="AMT"))
    non_amt = pricer.predict(bond(tax_status="Non-AMT"))
    assert (amt.predicted_yield - non_amt.predicted_yield) == pytest.approx(0.0024, abs=1e-5)
    assert amt.components["amt_penalty"] == 24.0


def test_insurance_tightens_the_spread(cfg, curves):
    pricer = make_pricer(cfg, curves)
    insured = pricer.predict(bond(insurer="BAM"))
    plain = pricer.predict(bond())
    assert insured.predicted_yield < plain.predicted_yield
    assert insured.components["insurance"] < 0


def test_small_cusips_carry_a_liquidity_premium(cfg, curves):
    pricer = make_pricer(cfg, curves)
    small = pricer.predict(bond(par=655_000.0))
    large = pricer.predict(bond(par=400_000_000.0))
    assert small.components["liquidity"] > 0
    assert "liquidity" not in large.components
    assert small.predicted_yield > large.predicted_yield


def test_discount_coupons_widen(cfg, curves):
    pricer = make_pricer(cfg, curves)
    discount = pricer.predict(bond(coupon=0.04, price=95.9))
    premium = pricer.predict(bond(coupon=0.05, price=107.6))
    assert discount.components["discount_risk"] > 0
    assert discount.predicted_yield > premium.predicted_yield


def test_a_weaker_rating_widens_the_spread(cfg, curves):
    strong = make_pricer(cfg, curves, rating_notch=1.0).predict(bond())
    weak = make_pricer(cfg, curves, rating_notch=9.0).predict(bond())
    assert weak.credit_spread_bp > strong.credit_spread_bp


def test_taxable_bonds_use_the_treasury_curve(cfg, curves):
    pricer = make_pricer(cfg, curves)
    taxable = pricer.predict(bond(tax_status="Taxable", coupon=0.04472, price=100.0))
    exempt = pricer.predict(bond())
    assert taxable.benchmark_yield > exempt.benchmark_yield


def test_indicator_effects_move_the_spread(cfg, curves):
    tight = make_pricer(cfg, curves, issue_spread_adjust_bp=-20.0).predict(bond())
    wide = make_pricer(cfg, curves, issue_spread_adjust_bp=+20.0).predict(bond())
    assert wide.credit_spread_bp - tight.credit_spread_bp == pytest.approx(40.0)


def test_the_credit_spread_has_a_floor(cfg, curves):
    pricer = make_pricer(cfg, curves, issue_spread_adjust_bp=-10_000.0)
    assert pricer.predict(bond()).credit_spread_bp >= cfg.p("min_credit_spread_bp")


# -- AMT penalty measurement -------------------------------------------------
def test_amt_penalty_is_measured_from_matching_maturities():
    maturities = [
        bond(series="2018A", tax_status="AMT", maturity_year=2036, yield_at_issue=0.0375),
        bond(series="2018B", tax_status="Non-AMT", maturity_year=2036, yield_at_issue=0.0351),
    ]
    assert measure_amt_penalty(maturities) == pytest.approx(24.0, abs=0.1)


def test_amt_penalty_is_none_without_a_matching_pair():
    assert measure_amt_penalty([bond(tax_status="AMT")]) is None


# -- transaction costs -------------------------------------------------------
def test_odd_lots_cost_more_than_blocks(cfg):
    odd = effective_spread_bp(cfg, 25_000.0, 100.0)
    block = effective_spread_bp(cfg, 1_000_000.0, 100.0)
    assert odd > block
    assert odd / block == pytest.approx(cfg.c("odd_lot_multiple"), rel=0.25)


def test_costs_rise_as_prices_fall(cfg):
    cheap = effective_spread_bp(cfg, 50_000.0, 80.0)
    rich = effective_spread_bp(cfg, 50_000.0, 120.0)
    assert cheap > rich


def test_bid_ask_straddles_the_mid():
    bid, ask = bid_ask(100.0, 50.0)
    assert bid < 100.0 < ask
    assert ask - bid == pytest.approx(0.5, abs=1e-6)


# -- volume ------------------------------------------------------------------
def test_bigger_cusips_trade_more_often(cfg):
    model = VolumeModel(cfg)
    small = model.predict(bond(par=655_000.0))
    large = model.predict(bond(par=400_000_000.0))
    assert large.expected_trades_steady > small.expected_trades_steady * 20
    assert small.odd_lot_share > large.odd_lot_share


def test_taxable_bonds_trade_less_often_in_bigger_clips(cfg):
    model = VolumeModel(cfg)
    taxable = model.predict(bond(tax_status="Taxable"))
    exempt = model.predict(bond(tax_status="Non-AMT"))
    assert taxable.expected_trades_steady < exempt.expected_trades_steady
    assert taxable.avg_trade_size > exempt.avg_trade_size


def test_the_first_year_trades_more_than_the_steady_state(cfg):
    v = VolumeModel(cfg).predict(bond())
    assert v.expected_trades_year1 > v.expected_trades_steady
    assert v.turnover_year1 > v.turnover_steady


def test_the_issue_volume_multiplier_scales_the_prediction(cfg):
    plain = VolumeModel(cfg, issue_multiplier=1.0).predict(bond())
    boosted = VolumeModel(cfg, issue_multiplier=1.5).predict(bond())
    assert boosted.expected_trades_steady == pytest.approx(
        plain.expected_trades_steady * 1.5, rel=1e-6
    )


def test_liquidity_tiers_are_ordered():
    assert "very liquid" in liquidity_tier(500)
    assert "liquid" in liquidity_tier(100)
    assert "moderate" in liquidity_tier(20)
    assert "thin" in liquidity_tier(5)
    assert "very thin" in liquidity_tier(0.5)


def test_issue_totals_sum_the_cusips(cfg):
    model = VolumeModel(cfg)
    predictions = model.predict_all([bond(par=1_000_000.0), bond(par=100_000_000.0)])
    totals = issue_totals(predictions)
    assert totals["expected_trades_steady"] == pytest.approx(
        sum(p.expected_trades_steady for p in predictions), abs=1
    )
    assert 0 < totals["par_weighted_odd_lot_share"] < 1


def test_issue_totals_of_nothing_is_empty():
    assert issue_totals([]) == {}


def test_zero_par_does_not_divide_by_zero(cfg):
    v = VolumeModel(cfg).predict(bond(par=0.0))
    assert v.expected_trades_steady == 0.0
    assert v.turnover_steady == 0.0
