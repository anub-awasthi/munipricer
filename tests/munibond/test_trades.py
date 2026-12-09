"""Loading executed trades, calibrating from them, and matching them to a run."""

import datetime as dt
import os

import pytest

from munibond.pipeline import AnalysisOptions, analyze_document
from munibond.trades import (
    BLOCK_PAR,
    Trade,
    aggregate,
    apply_calibration,
    calibrate,
    load_trades,
    map_columns,
    match_to_analysis,
)
from munibond.xlsxread import excel_date

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
TRADES_CSV = os.path.join(FIXTURES, "sample_trades.csv")


@pytest.fixture(scope="module")
def trades():
    return load_trades(TRADES_CSV)


# -- column mapping ----------------------------------------------------------
def test_maps_rtrs_parenthesised_headers():
    header = [
        "(cusip) CUSIP",
        "(par_traded) The par value of the trade",
        "(trade_date) Trade Date",
        "(dollar_price) Dollar Price of the trade",
    ]
    mapping = map_columns(header)
    assert mapping["cusip"] == "(cusip) CUSIP"
    assert mapping["par"] == "(par_traded) The par value of the trade"
    assert mapping["trade_date"] == "(trade_date) Trade Date"
    assert mapping["price"] == "(dollar_price) Dollar Price of the trade"


def test_maps_plain_headers():
    mapping = map_columns(["CUSIP", "Trade Date", "Par Amount", "Dollar Price", "Yield"])
    assert mapping["cusip"] == "CUSIP"
    assert mapping["par"] == "Par Amount"
    assert mapping["yield"] == "Yield"


def test_missing_required_column_is_an_error(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("cusip,price\n123456AB1,100.0\n")
    with pytest.raises(ValueError, match="missing required column"):
        load_trades(str(bad))


# -- date handling -----------------------------------------------------------
def test_excel_serial_dates():
    assert excel_date(46113) == dt.date(2026, 4, 1)
    assert excel_date("46113.0") == dt.date(2026, 4, 1)


def test_iso_and_us_dates_pass_through():
    assert excel_date("2026-04-01") == dt.date(2026, 4, 1)
    assert excel_date("4/1/2026") == dt.date(2026, 4, 1)
    assert excel_date("") is None
    assert excel_date(None) is None
    assert excel_date("not a date") is None


# -- loading -----------------------------------------------------------------
def test_loads_every_trade(trades):
    assert len(trades) == 11
    first = trades[0]
    assert first.cusip == "167593L42"
    assert first.par == 25000
    assert first.price == pytest.approx(96.100)
    # Yields are quoted as percentages and stored as decimals.
    assert first.yield_ == pytest.approx(0.0426)
    assert first.trade_date == dt.date(2026, 3, 2)


def test_odd_lot_flag():
    assert Trade("X", None, 25_000, None, None).is_odd_lot
    assert not Trade("X", None, BLOCK_PAR, None, None).is_odd_lot
    assert not Trade("X", None, 5_000_000, None, None).is_odd_lot


def test_age_is_negative_before_settlement():
    t = Trade("X", dt.date(2026, 1, 15), 1000, None, None, dated_date=dt.date(2026, 2, 1))
    assert t.age_days == -17


def test_limit_caps_the_read():
    assert len(load_trades(TRADES_CSV, limit=3)) == 3


def test_cache_round_trips(tmp_path):
    first = load_trades(TRADES_CSV, cache_dir=str(tmp_path))
    cached = [p for p in os.listdir(tmp_path) if p.endswith(".trades.csv")]
    assert cached, "no cache file written"
    second = load_trades(TRADES_CSV, cache_dir=str(tmp_path))
    assert len(second) == len(first)
    assert [t.cusip for t in second] == [t.cusip for t in first]
    assert second[0].trade_date == first[0].trade_date
    assert second[0].yield_ == pytest.approx(first[0].yield_)


def test_a_corrupt_cache_falls_back_to_the_source(tmp_path):
    load_trades(TRADES_CSV, cache_dir=str(tmp_path))
    for name in os.listdir(tmp_path):
        (tmp_path / name).write_text("garbage,not,a,cache\n")
    assert len(load_trades(TRADES_CSV, cache_dir=str(tmp_path))) == 11


def test_missing_file_raises():
    with pytest.raises(FileNotFoundError):
        load_trades("nope.csv")


def test_unsupported_extension_raises(tmp_path):
    bad = tmp_path / "x.parquet"
    bad.write_bytes(b"\x00")
    with pytest.raises(ValueError, match="unsupported trade file type"):
        load_trades(str(bad))


# -- aggregation -------------------------------------------------------------
def test_aggregates_per_cusip(trades):
    agg = aggregate(trades)
    assert set(agg) == {"167593L42", "167593L59", "167593H88", "999999ZZ9"}
    a = agg["167593L42"]
    assert a.n_trades == 4
    assert a.par_traded == 1_540_000
    assert a.odd_lot_trades == 2  # 25,000 and 15,000
    assert a.odd_lot_share == pytest.approx(0.5)
    assert a.first_trade == dt.date(2026, 3, 2)
    assert a.last_trade == dt.date(2026, 5, 20)
    assert a.median_price == pytest.approx(96.175, abs=0.01)


def test_annualising_scales_by_the_window(trades):
    a = aggregate(trades)["167593L42"]
    assert a.annualised_trades(365) == pytest.approx(4.0, abs=0.05)
    assert a.annualised_trades(182) == pytest.approx(8.0, abs=0.1)


# -- calibration -------------------------------------------------------------
def test_calibration_measures_the_sample(trades):
    cal = calibrate(trades, min_cusip_par=0)
    assert cal.n_trades == 11
    assert cal.n_cusips == 4
    assert cal.window_start == dt.date(2026, 1, 15)
    assert cal.window_end == dt.date(2026, 6, 29)
    assert 0 < cal.odd_lot_trade_share < 1
    # Odd lots are many trades but little par.
    assert cal.odd_lot_par_share < cal.odd_lot_trade_share


def test_no_new_issue_caveat_when_the_sample_is_seasoned(trades):
    """Most of the fixture is 2018 bonds trading in 2026, so the caveat is silent."""
    cal = calibrate(trades, min_cusip_par=0)
    assert cal.coverage["trades_after_first_year"] > 0
    assert not any("steady-state" in c for c in cal.caveats)


def test_calibration_flags_a_new_issue_only_sample(tmp_path):
    """A file of bonds that have only just been issued cannot show steady state."""
    path = tmp_path / "newissues.csv"
    rows = ["cusip,dated_date,trade_date,par_traded,dollar_price,yield"]
    for i in range(40):
        cusip = f"9999{i:02d}AA{i % 10}"
        rows.append(f"{cusip},2026-02-01,2026-01-20,750000,100.1,3.1")
        rows.append(f"{cusip},2026-02-01,2026-02-10,50000,100.4,3.0")
        rows.append(f"{cusip},2026-02-01,2026-04-05,250000,100.6,2.9")
        rows.append(f"{cusip},2026-02-01,2026-05-20,250000,100.6,2.9")
    path.write_text("\n".join(rows) + "\n")
    cal = calibrate(load_trades(str(path)), min_cusip_par=0)
    assert cal.coverage["trades_after_first_year"] == 0
    assert any("steady-state" in c for c in cal.caveats)
    # The seasoning curve is measurable only because every issue here is
    # observed for at least 90 days after its dated date.
    assert cal.seasoning_cohort_cusips == 40
    assert cal.seasoning_shares["when-issued (before settlement)"] > 0


def test_calibration_warns_that_the_size_slope_is_biased(trades):
    cal = calibrate(trades, min_cusip_par=0)
    if cal.size_slope is not None:
        assert any("lower bound" in c for c in cal.caveats)


def test_apply_calibration_only_changes_what_is_supported(trades):
    from munibond.config import load_model

    cal = calibrate(trades, min_cusip_par=0)
    base = load_model().to_dict()
    updated, changes = apply_calibration(base, cal)
    assert changes, "calibration produced no changes"
    # The size slope is left alone unless explicitly accepted.
    assert updated["volume"]["log_par_slope"] == base["volume"]["log_par_slope"]
    assert updated["volume"]["_calibrated_from"]["trades"] == 11
    # The base config is not mutated.
    assert "_calibrated_from" not in base["volume"]


def test_apply_calibration_can_take_the_size_slope(trades):
    from munibond.config import load_model

    cal = calibrate(trades, min_cusip_par=0)
    if cal.size_slope is None:
        pytest.skip("sample too small to fit a slope")
    updated, _ = apply_calibration(load_model().to_dict(), cal, use_size_slope=True)
    assert updated["volume"]["log_par_slope"] == cal.size_slope


def test_seasoning_excludes_issues_observed_for_under_90_days(tmp_path):
    """Counting them would understate the later bands purely from truncation."""
    path = tmp_path / "short.csv"
    rows = ["cusip,dated_date,trade_date,par_traded,dollar_price,yield"]
    for i in range(20):
        rows.append(f"8888{i:02d}AA{i % 10},2026-04-01,2026-04-10,100000,100.0,3.0")
    path.write_text("\n".join(rows) + "\n")
    cal = calibrate(load_trades(str(path)), min_cusip_par=0)
    assert cal.seasoning_cohort_cusips == 0
    assert cal.seasoning_shares == {}


# -- matching ----------------------------------------------------------------
def test_matches_cusips_and_scores_the_prediction(sample_doc):
    """The fixture statement shares three CUSIPs with the fixture trade file."""
    result = analyze_document(sample_doc, AnalysisOptions())
    match = match_to_analysis(
        result.maturities, result.volumes, result.prices,
        load_trades(TRADES_CSV), source="sample_trades.csv",
    )
    matched = {m.cusip for m in match.matched}
    assert matched == {"167593L42", "167593L59", "167593H88"}
    assert "999999ZZ9" not in matched
    assert len(match.unmatched_cusips) == 4

    bond = next(m for m in match.matched if m.cusip == "167593L42")
    assert bond.actual_trades_window == 4
    assert bond.actual_trades_annualised > 0
    assert bond.trade_count_ratio is not None
    assert bond.actual_median_price == pytest.approx(96.175, abs=0.01)
    assert bond.price_error == pytest.approx(
        bond.predicted_price - bond.actual_median_price, abs=0.01
    )

    acc = match.accuracy()
    assert acc["n_matched"] == 3
    assert "median_abs_price_error" in acc
    assert "median_trade_count_ratio" in acc


def test_no_overlap_is_reported_not_silently_empty(sample_doc, tmp_path):
    other = tmp_path / "other.csv"
    other.write_text(
        "cusip,trade_date,par_traded,dollar_price,yield\n"
        "111111AA1,2026-03-02,50000,100.0,3.0\n"
        "111111AA1,2026-04-02,50000,100.1,3.0\n"
    )
    result = analyze_document(sample_doc, AnalysisOptions())
    match = match_to_analysis(
        result.maturities, result.volumes, result.prices, load_trades(str(other))
    )
    assert match.matched == []
    assert match.notes and "do not" in match.notes[0] or "None of the" in match.notes[0]
    assert match.accuracy() == {}
    # The file is still usable as a market sample.
    assert match.calibration is not None


# -- pipeline integration ----------------------------------------------------
def test_pipeline_attaches_trades(sample_doc):
    result = analyze_document(sample_doc, AnalysisOptions(trades_path=TRADES_CSV))
    assert result.trades is not None
    assert result.trades.n_matched == 3
    payload = result.to_dict()
    assert payload["trades"]["n_matched"] == 3
    assert payload["trades"]["calibration"]["n_trades"] == 11


def test_pipeline_reports_an_unreadable_trade_file(sample_doc, tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("nothing,useful\n1,2\n")
    result = analyze_document(sample_doc, AnalysisOptions(trades_path=str(bad)))
    assert result.trades is None
    assert any("could not read the trade file" in w for w in result.warnings)


def test_console_report_includes_the_trades_section(sample_doc):
    from munibond.report import render_console

    result = analyze_document(sample_doc, AnalysisOptions(trades_path=TRADES_CSV))
    text = render_console(result)
    assert "EXECUTED TRADES" in text
    assert "167593L42" in text
    assert "Odd lots" in text
