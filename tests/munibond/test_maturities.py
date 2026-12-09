"""Maturity-schedule parsing from cover pages."""

import datetime as dt

import pytest

from munibond.maturities import enrich, parse_maturities, size_bucket
from munibond.pdf import load_text


def test_parses_serial_and_term_bonds(sample_maturities):
    maturities, _meta = sample_maturities
    assert len(maturities) == 7
    assert sum(m.par for m in maturities) == 150_000_000
    assert {m.series for m in maturities} == {"2018A", "2018B"}
    assert sum(1 for m in maturities if m.kind == "Serial") == 4
    assert sum(1 for m in maturities if m.kind == "Term") == 3


def test_reads_tax_status_from_the_series_heading(sample_maturities):
    maturities, _ = sample_maturities
    by_series = {m.series: m.tax_status for m in maturities}
    assert by_series["2018A"] == "AMT"
    assert by_series["2018B"] == "Non-AMT"


def test_single_dagger_marks_priced_to_call(sample_maturities):
    maturities, _ = sample_maturities
    by_cusip = {m.cusip: m for m in maturities}
    assert by_cusip["167593K27"].priced_to_call is True   # 2030 serial, price 112.889
    assert by_cusip["167593L59"].priced_to_call is True   # 2048 term, price 107.607
    assert by_cusip["167593H88"].priced_to_call is False  # 2020 serial, no marker


def test_double_dagger_marks_insurance_not_a_call(sample_maturities):
    """A double dagger contains a single dagger and must not read as a call."""
    maturities, _ = sample_maturities
    insured = {m.cusip: m for m in maturities}["167593L42"]
    assert insured.insurer == "BAM"
    assert insured.priced_to_call is False


def test_cover_footnotes_yield_the_call_year_and_insurers(sample_maturities):
    _m, meta = sample_maturities
    assert set(meta["call_dates"].values()) == {2029}
    assert "BAM" in meta["insurers"]


def test_fields_are_parsed_exactly(sample_maturities):
    maturities, _ = sample_maturities
    bond = {m.cusip: m for m in maturities}["167593L42"]
    assert bond.par == 44_000_000
    assert bond.coupon == pytest.approx(0.04)
    assert bond.price == pytest.approx(95.963)
    assert bond.yield_at_issue == pytest.approx(0.0427)
    assert bond.maturity_year == 2043
    assert bond.isin == "US167593L429"


def test_enrich_fills_derived_fields(sample_maturities):
    maturities, _ = sample_maturities
    bond = {m.cusip: m for m in maturities}["167593L59"]
    assert bond.maturity_date == dt.date(2048, 1, 1)
    assert bond.years_to_maturity == pytest.approx(29.05, abs=0.05)
    assert bond.years_to_call == pytest.approx(10.06, abs=0.05)
    # Priced to the call, so the worst case is the call date.
    assert bond.years_to_worst == pytest.approx(10.06, abs=0.05)
    assert bond.size_bucket == "Medium ($5-50M)"
    assert sum(m.share_of_issue for m in maturities) == pytest.approx(1.0)


def test_size_buckets():
    assert size_bucket(655_000) == "Small (<$5M)"
    assert size_bucket(25_000_000) == "Medium ($5-50M)"
    assert size_bucket(400_000_000) == "Large (>=$50M)"


def test_empty_document_yields_no_maturities():
    doc = load_text("empty", "<<<PAGE 1>>>\nNothing to see here.\n")
    maturities, _meta = parse_maturities(doc)
    assert maturities == []


def test_enrich_tolerates_a_missing_delivery_date(sample_doc):
    maturities, _ = parse_maturities(sample_doc)
    enrich(maturities, None, None)
    assert all(m.years_to_maturity is None for m in maturities)
    assert all(m.size_bucket for m in maturities)


# -- the real statement ------------------------------------------------------
def test_ohare_schedule_ties_to_the_cover_page(ohare_doc):
    maturities, meta = parse_maturities(ohare_doc)
    assert len(maturities) == 34
    assert sum(m.par for m in maturities) == 2_012_880_000
    assert {m.series for m in maturities} == {"2018A", "2018B", "2018C"}
    par_by_series = {}
    for m in maturities:
        par_by_series[m.series] = par_by_series.get(m.series, 0) + m.par
    assert par_by_series == {
        "2018A": 600_785_000,
        "2018B": 612_095_000,
        "2018C": 800_000_000,
    }
    assert sum(1 for m in maturities if m.priced_to_call) == 18
    assert {m.insurer for m in maturities if m.insurer} == {"BAM", "AGM"}
    assert set(meta["call_dates"].values()) == {2029}
