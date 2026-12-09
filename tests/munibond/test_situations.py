"""The three input situations, and the trajectory and market-data pieces."""

import datetime as dt
import os

import pytest

from munibond.marketdata import emma_url, from_trades, resolve, unavailable
from munibond.maturities import size_bucket
from munibond.models import Maturity
from munibond.pipeline import AnalysisOptions, analyze_document
from munibond.situations import (
    SITUATION_BOTH,
    SITUATION_CUSIP_ONLY,
    SITUATION_STATEMENT_ONLY,
    classify,
    normalise_cusips,
)
from munibond.trades import load_trades
from munibond.trajectory import (
    probability_of_profit,
    project,
    quarter_label,
    quarter_starts,
)

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
TRADES_CSV = os.path.join(FIXTURES, "sample_trades.csv")
TODAY = dt.date(2026, 11, 28)


# -- input handling ----------------------------------------------------------
def test_classify_the_three_situations():
    assert classify(True, ["A"]) == SITUATION_BOTH
    assert classify(False, ["A"]) == SITUATION_CUSIP_ONLY
    assert classify(True, []) == SITUATION_STATEMENT_ONLY


@pytest.mark.parametrize(
    "given,expected",
    [
        (["167593L42"], ["167593L42"]),
        (["167593l42"], ["167593L42"]),
        (["A,B , C"], ["A", "B", "C"]),
        (["A B", "C"], ["A", "B", "C"]),
        (["A", "A"], ["A"]),           # de-duplicated
        ([], []),
        (None, []),
    ],
)
def test_normalise_cusips(given, expected):
    assert normalise_cusips(given) == expected


# -- quarters ----------------------------------------------------------------
def test_quarter_labels():
    assert quarter_label(dt.date(2026, 1, 15)) == "Q1 2026"
    assert quarter_label(dt.date(2026, 4, 1)) == "Q2 2026"
    assert quarter_label(dt.date(2026, 12, 31)) == "Q4 2026"


def test_quarter_starts_cover_the_span():
    quarters = quarter_starts(dt.date(2026, 2, 10), dt.date(2027, 3, 1))
    assert quarters[0] == dt.date(2026, 1, 1)
    assert quarters[-1] == dt.date(2027, 1, 1)
    assert all(q.month in (1, 4, 7, 10) for q in quarters)


def test_quarter_starts_are_capped():
    quarters = quarter_starts(dt.date(2026, 1, 1), dt.date(2200, 1, 1), cap=12)
    assert len(quarters) == 12


# -- trajectory --------------------------------------------------------------
def bond(coupon=0.05, price=107.0, year=2048, par=1.0e8, priced_to_call=False):
    m = Maturity(series="2018A", tax_status="Non-AMT", maturity_year=year, kind="Term",
                 par=par, coupon=coupon, price=price, yield_at_issue=0.04,
                 cusip="000000AA0", priced_to_call=priced_to_call)
    m.maturity_date = dt.date(year, 1, 1)
    m.years_to_maturity = (m.maturity_date - TODAY).days / 365.25
    m.size_bucket = size_bucket(par)
    return m


@pytest.fixture(scope="module")
def curve():
    from munibond.curves import load_curves

    c, _warn = load_curves().pick("tax_exempt", dt.date(2025, 6, 30))
    return c


def run(curve, m, **kwargs):
    defaults = dict(
        base_spread_bp=70.0, dated_date=dt.date(2018, 12, 12), as_of=TODAY,
        steady_trades_per_year=100.0, first_coupon=dt.date(2019, 7, 1),
    )
    defaults.update(kwargs)
    return project(m, curve, **defaults)


def test_a_bond_redeems_at_par(curve):
    traj = run(curve, bond())
    assert traj.prices[-1].price == pytest.approx(100.0, abs=0.6)
    assert traj.prices[-1].years_remaining < 0.3


def test_a_premium_bond_is_pulled_down_to_par(curve):
    traj = run(curve, bond(coupon=0.05), anchor_price=112.0)
    assert traj.prices[0].price == pytest.approx(112.0, abs=0.05)
    assert traj.prices[-1].price < traj.prices[0].price
    assert "Pull to par" in traj.drivers[0]


def test_a_discount_bond_is_carried_up_to_par(curve):
    traj = run(curve, bond(coupon=0.03, price=85.0), anchor_price=85.0)
    assert traj.prices[0].price == pytest.approx(85.0, abs=0.05)
    assert traj.prices[-1].price > traj.prices[0].price


def test_the_index_starts_at_100(curve):
    traj = run(curve, bond())
    assert traj.prices[0].index == 100.0


def test_anchoring_pins_the_first_quarter(curve):
    for target in (92.0, 100.0, 118.5):
        traj = run(curve, bond(), anchor_price=target)
        assert traj.prices[0].price == pytest.approx(target, abs=0.05)


def test_bad_news_lowers_the_near_term_path(curve):
    good = run(curve, bond(), news_spread_bp=-30.0)
    bad = run(curve, bond(), news_spread_bp=+30.0)
    assert bad.prices[0].price < good.prices[0].price
    # The effect fades, so the two paths converge by redemption.
    assert abs(bad.prices[-1].price - good.prices[-1].price) < 0.3


def test_the_news_effect_decays(curve):
    traj = run(curve, bond(), news_spread_bp=40.0)
    assert traj.prices[0].spread_bp > traj.prices[4].spread_bp > traj.prices[20].spread_bp
    assert traj.prices[-1].spread_bp == pytest.approx(70.0, abs=0.5)


def test_a_callable_bond_runs_to_maturity_not_the_call(curve):
    """Ending at the call would hide the risk of the call not happening."""
    traj = run(curve, bond(year=2048, priced_to_call=True),
               call_date=dt.date(2029, 1, 1))
    assert traj.redemption_date == dt.date(2048, 1, 1)
    assert traj.prices[-1].years_remaining < 0.3


def test_volume_decays_as_the_bond_seasons(curve):
    traj = run(curve, bond())
    early = traj.volumes[2].expected_trades
    late = traj.volumes[len(traj.volumes) // 2].expected_trades
    assert late < early


def test_a_call_date_lifts_volume_around_it(curve):
    traj = run(curve, bond(priced_to_call=True), call_date=dt.date(2031, 1, 1))
    near = [v for v in traj.volumes if v.date.year == 2031]
    far = [v for v in traj.volumes if v.date.year == 2038]
    assert near and far
    assert max(v.expected_trades for v in near) > max(v.expected_trades for v in far)


def test_shape_describes_the_path(curve):
    traj = run(curve, bond(), anchor_price=112.0)
    shape = traj.shape()
    assert "indexed to 100" in shape
    assert "redemption" in shape


# -- probability of profit ---------------------------------------------------
def test_profit_odds_are_a_probability(curve):
    odds = probability_of_profit(run(curve, bond()), 100.0, 0.05, 50.0)
    assert 0.0 <= odds.probability <= 1.0


def test_paying_more_lowers_the_odds(curve):
    traj = run(curve, bond())
    cheap = probability_of_profit(traj, 90.0, 0.05, 50.0)
    dear = probability_of_profit(traj, 125.0, 0.05, 50.0)
    assert cheap.probability > dear.probability


def test_carry_is_not_earned_past_redemption(curve):
    """A bond maturing inside the horizon pays coupon only until it does."""
    short = run(curve, bond(year=2027))
    odds = probability_of_profit(short, 100.0, 0.05, 50.0, horizon_years=1.0)
    assert odds.horizon_years < 1.0
    assert odds.carry < 5.0 * odds.horizon_years + 0.01


def test_observed_dispersion_is_used_when_given(curve):
    traj = run(curve, bond())
    modelled = probability_of_profit(traj, 100.0, 0.05, 50.0)
    observed = probability_of_profit(traj, 100.0, 0.05, 50.0, observed_price_sd=3.0)
    assert "duration" in modelled.basis
    assert "observed" in observed.basis


def test_a_longer_bond_is_more_uncertain(curve):
    short = probability_of_profit(run(curve, bond(year=2030)), 100.0, 0.05, 50.0)
    long = probability_of_profit(run(curve, bond(year=2053)), 100.0, 0.05, 50.0)
    assert long.price_volatility > short.price_volatility


# -- market data -------------------------------------------------------------
def test_last_trade_comes_from_the_extract():
    trades = load_trades(TRADES_CSV)
    last = from_trades("167593L42", trades)
    assert last.available
    assert last.trade_date == dt.date(2026, 5, 20)
    assert last.price == pytest.approx(95.9)
    assert last.n_trades_in_window == 4


def test_a_missing_cusip_is_unavailable_not_invented():
    trades = load_trades(TRADES_CSV)
    last = resolve("000000ZZ9", trades)
    assert not last.available
    assert last.price is None
    assert "not found in" in last.source or "not present" in last.source


def test_every_result_links_to_emma():
    assert emma_url("167593l42").endswith("167593L42")
    assert unavailable("abc", "x").source_url.endswith("ABC")


def test_a_broken_price_provider_degrades_gracefully():
    from munibond.marketdata import from_provider

    last = from_provider("167593L42", "this-command-does-not-exist {cusip}")
    assert not last.available
    assert "price source failed" in last.source


# -- end to end --------------------------------------------------------------
@pytest.fixture()
def no_news():
    return dict(use_news=False)


def test_situation_three_tabulates_the_issue(sample_doc, no_news):
    result = analyze_document(sample_doc, AnalysisOptions(**no_news)).situation
    assert result.situation == SITUATION_STATEMENT_ONLY
    assert len(result.views) == 7  # every CUSIP in the fixture statement
    for view in result.views:
        assert view.in_statement
        assert view.issue_par == 150_000_000
        assert view.coupon is not None
        assert view.yield_at_issue is not None
        if not view.matured:
            assert view.profit_odds is not None
            assert view.volume_vs_muni_average is not None


def test_matured_maturities_are_flagged_not_priced(sample_doc, no_news):
    result = analyze_document(
        sample_doc, AnalysisOptions(as_of=dt.date(2030, 1, 1), **no_news)
    ).situation
    matured = [v for v in result.views if v.matured]
    assert matured, "the 2020 and 2021 serials should have redeemed by 2030"
    for view in matured:
        assert view.profit_odds is None
        assert view.trajectory is None
        assert view.buy.verdict == "no view"


def test_situation_one_adds_trajectories(sample_doc, no_news):
    result = analyze_document(
        sample_doc, AnalysisOptions(cusips=["167593L59"], **no_news)
    ).situation
    assert result.situation == SITUATION_BOTH
    assert len(result.views) == 1
    view = result.views[0]
    assert view.trajectory is not None
    assert len(view.trajectory.prices) > 40
    assert len(view.trajectory.volumes) == len(view.trajectory.prices)
    assert view.trajectory.prices[0].index == 100.0
    assert view.profit_odds is not None


def test_situation_one_reports_a_cusip_not_in_the_statement(sample_doc, no_news):
    result = analyze_document(
        sample_doc, AnalysisOptions(cusips=["167593L59", "999999ZZ9"], **no_news)
    ).situation
    by = {v.cusip: v for v in result.views}
    assert by["167593L59"].in_statement
    assert not by["999999ZZ9"].in_statement
    assert any("not in this statement" in n for n in result.notes)


def test_situation_two_needs_no_statement(no_news):
    from munibond.pdf import load_text

    result = analyze_document(
        load_text("(none)", ""),
        AnalysisOptions(cusips=["167593L42"], trades_path=TRADES_CSV, **no_news),
    ).situation
    assert result.situation == SITUATION_CUSIP_ONLY
    view = result.views[0]
    assert not view.in_statement
    assert view.reasonable_price is not None          # from observed trades
    assert view.last_trade.available
    assert view.buy.verdict in ("buy", "do not buy")
    assert view.trajectory is None                    # nothing to project from


def test_situation_two_without_trades_says_so(no_news):
    from munibond.pdf import load_text

    result = analyze_document(
        load_text("(none)", ""), AnalysisOptions(cusips=["000000AA0"], **no_news)
    ).situation
    view = result.views[0]
    assert view.reasonable_price is None
    assert view.buy.verdict == "no view"
    assert view.last_trade.source_url.endswith("000000AA0")
    assert any("EMMA" in n for n in result.notes)


def test_a_buy_signal_needs_both_a_market_and_a_model_price(sample_doc, no_news):
    result = analyze_document(
        sample_doc, AnalysisOptions(cusips=["167593L42"], trades_path=TRADES_CSV,
                                    **no_news)
    ).situation
    view = result.views[0]
    assert view.last_trade.available
    assert view.reasonable_price is not None
    assert view.buy.verdict in ("buy", "do not buy")
    assert view.buy.edge_points is not None
    # The verdict must follow the arithmetic it reports.
    assert (view.buy.edge_points > 0) == (view.buy.verdict == "buy")


def test_the_situation_survives_json(sample_doc, no_news):
    import json

    result = analyze_document(sample_doc, AnalysisOptions(cusips=["167593L59"], **no_news))
    payload = json.loads(json.dumps(result.to_dict()))
    assert payload["situation"]["situation"] == SITUATION_BOTH
    assert payload["situation"]["views"][0]["trajectory"]["prices"]


def test_reports_render_for_every_situation(sample_doc, no_news):
    from munibond.report import render_console, render_html, render_markdown

    for cusips, needle in (([], "Issue table"), (["167593L59"], "CUSIP view")):
        result = analyze_document(
            sample_doc, AnalysisOptions(cusips=cusips, **no_news)
        )
        html = render_html(result)
        assert needle in html
        assert "Muni Bond Tool" in render_markdown(result)
        assert render_console(result)
        if cusips:
            assert "<svg" in html  # the trajectory charts
