"""Indicator extraction."""

import pytest

from munibond.framework import load_framework
from munibond.indicators import ExtractionContext, extract_all, registered_ids


@pytest.fixture(scope="module")
def sample_readings(sample_doc, sample_maturities):
    maturities, meta = sample_maturities
    ctx = ExtractionContext(sample_doc, maturities, meta)
    framework = load_framework()
    return {r.indicator_id: r for r in extract_all(ctx, framework.ids())}


def test_every_framework_indicator_has_an_extractor():
    framework = load_framework()
    assert set(framework.ids()) == set(registered_ids())


def test_no_extractor_raises(sample_readings):
    errors = {k: r.note for k, r in sample_readings.items()
              if not r.found and r.note and "error" in r.note.lower()}
    assert errors == {}


def test_total_par(sample_readings):
    r = sample_readings["total_par"]
    assert r.found
    assert r.metric("issue_par") == 150_000_000
    assert r.metric("n_cusips") == 7


def test_tax_status_series(sample_readings):
    assert sample_readings["amt_series"].metric("has_amt") is True
    assert sample_readings["nonamt_series"].metric("has_non_amt") is True
    assert sample_readings["taxable_series"].metric("has_taxable") is False


def test_state_tax_treatment(sample_readings):
    r = sample_readings["state_tax_exempt"]
    assert r.metric("state_tax_exempt") is False
    assert r.metric("state") == "Illinois"


def test_revenue_pledge_and_sector(sample_readings):
    r = sample_readings["pledge_type"]
    assert r.metric("is_revenue_bond") is True
    assert r.metric("sector") == "airport"


def test_ratings_are_read_per_agency(sample_readings):
    r = sample_readings["underlying_ratings"]
    assert r.metric("ratings") == {"S&P": "A+", "Fitch": "AA-"}
    assert r.metric("n_ratings") == 2
    # A+ is notch 5 and AA- is notch 4, so the mean sits between them.
    assert r.metric("rating_notch") == pytest.approx(4.5)
    assert "Moody's" in r.metric("missing_agencies")


def test_bond_insurance(sample_readings):
    r = sample_readings["bond_insurance"]
    assert r.metric("any_insured") is True
    assert r.metric("insured_cusips") == ["167593L42"]


def test_coupon_structure(sample_readings):
    r = sample_readings["coupon_structure"]
    assert r.metric("n_discount") == 1
    assert r.metric("min_price") == pytest.approx(95.963)


def test_rate_covenant(sample_readings):
    assert sample_readings["rate_covenant"].metric("coverage_covenant") == pytest.approx(1.25)


def test_historical_coverage_reads_the_ratio_row(sample_readings):
    r = sample_readings["historical_coverage"]
    assert r.metric("dscr_series") == [1.42, 1.51, 1.48, 1.55, 1.60]
    assert r.metric("dscr_latest") == pytest.approx(1.60)


def test_underwriting(sample_readings):
    r = sample_readings["underwriting_syndicate"]
    assert r.metric("senior_manager") == "J.P. Morgan"
    assert r.metric("uw_discount") == 750_000
    assert r.metric("uw_discount_per_1000") == pytest.approx(5.0)


def test_retail_distribution(sample_readings):
    r = sample_readings["retail_distribution"]
    assert r.metric("has_retail_distribution") is True
    assert "Charles Schwab" in r.metric("retail_platforms")


def test_customer_concentration_excludes_combined_statements(sample_readings):
    r = sample_readings["airline_concentration"]
    shares = r.metric("carrier_shares")
    assert shares == {"United Airlines": pytest.approx(0.30),
                      "Delta Air Lines": pytest.approx(0.20)}
    assert r.metric("top2_share") == pytest.approx(0.50)


def test_denominations(sample_readings):
    assert sample_readings["denominations"].metric("min_denom") == 5000


def test_dates(sample_readings):
    r = sample_readings["pricing_dates"]
    assert r.metric("os_date").isoformat() == "2018-12-04"
    assert r.metric("delivery_date").isoformat() == "2018-12-12"


def test_clean_disclosure_record_is_positive(sample_readings):
    r = sample_readings["disclosure_record"]
    assert r.metric("disclosure_lapses") == 0
    assert r.metric("compliance_statement") is True


def test_a_blank_document_finds_nothing_but_does_not_crash():
    from munibond.pdf import load_text

    doc = load_text("blank", "<<<PAGE 1>>>\n \n")
    ctx = ExtractionContext(doc, [], {})
    readings = extract_all(ctx, load_framework().ids())
    assert len(readings) == 31
    assert all(r.note is None or "error" not in r.note.lower() for r in readings)


# -- the real statement ------------------------------------------------------
@pytest.fixture(scope="module")
def ohare_readings(ohare_doc):
    from munibond.maturities import enrich, parse_maturities

    maturities, meta = parse_maturities(ohare_doc)
    enrich(maturities, __import__("datetime").date(2018, 12, 12), 2029)
    ctx = ExtractionContext(ohare_doc, maturities, meta)
    return {r.indicator_id: r for r in extract_all(ctx, load_framework().ids())}


def test_ohare_every_indicator_is_found(ohare_readings):
    missing = sorted(k for k, r in ohare_readings.items() if not r.found)
    assert missing == []


@pytest.mark.parametrize(
    "indicator_id,metric,expected",
    [
        ("total_par", "issue_par", 2_012_880_000),
        ("parity_debt", "parity_debt", 7_309_740_000),
        ("underlying_ratings", "n_ratings", 3),
        ("rate_covenant", "coverage_covenant", 1.25),
        ("historical_coverage", "dscr_latest", 1.10),
        ("airline_concentration", "top2_share", 0.805),
        ("passenger_traffic", "enplanement_cagr", 0.018),
        ("passenger_traffic", "od_share", 0.544),
        ("cost_per_enplanement", "cpe", 16.63),
        ("leverage", "debt_per_enplanement", 217.0),
        ("capital_program", "capital_program", 11.0e9),
        ("make_whole_call", "make_whole_spread_bp", 25),
        ("denominations", "min_denom", 5000),
        ("uw", None, None),
    ],
)
def test_ohare_values_match_the_statement(ohare_readings, indicator_id, metric, expected):
    """Values transcribed by hand from the statement, as the framework records them."""
    if indicator_id == "uw":  # checked separately below
        return
    assert ohare_readings[indicator_id].metric(metric) == pytest.approx(expected, rel=1e-3)


def test_ohare_underwriting_discount(ohare_readings):
    r = ohare_readings["underwriting_syndicate"]
    assert r.metric("uw_discount") == pytest.approx(11_542_253.41)
    assert r.metric("uw_discount_per_1000") == pytest.approx(5.73, abs=0.01)
    assert r.metric("senior_manager") == "J.P. Morgan"


def test_ohare_sources_and_uses(ohare_readings):
    uses = ohare_readings["sources_uses"].metric("uses")
    assert uses["project_fund"] == pytest.approx(1_511_723_255.01)
    assert uses["reserve_fund"] == pytest.approx(95_237_010.45)
    assert uses["capitalized_interest"] == pytest.approx(167_667_053.23)


def test_ohare_carrier_shares(ohare_readings):
    shares = ohare_readings["airline_concentration"].metric("carrier_shares")
    assert shares["United Airlines"] == pytest.approx(0.450)
    assert shares["American Airlines"] == pytest.approx(0.355)


def test_ohare_evidence_pages_are_plausible(ohare_readings):
    """Every reading that cites a page must cite one inside the document."""
    for reading in ohare_readings.values():
        for ev in reading.evidence:
            assert ev.page is None or 1 <= ev.page <= 462
            assert ev.quote
