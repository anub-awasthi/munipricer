"""End-to-end analysis, reports and the CLI."""

import json
import os

import pytest

from munibond.cli import main
from munibond.models import UNKNOWN
from munibond.pipeline import AnalysisOptions, analyze_document
from munibond.report import render_console, render_html, render_markdown, write_csvs


@pytest.fixture(scope="module")
def sample_result(sample_doc):
    return analyze_document(sample_doc, AnalysisOptions())


@pytest.fixture(scope="module")
def ohare_result(ohare_doc):
    return analyze_document(ohare_doc, AnalysisOptions())


def test_summary_is_populated(sample_result):
    s = sample_result.summary
    assert s.total_par == 150_000_000
    assert s.n_cusips == 7
    assert s.n_series == 2
    assert s.sector == "airport"
    assert s.issuer == "City of Springfield"
    assert s.os_date.isoformat() == "2018-12-04"
    assert s.delivery_date.isoformat() == "2018-12-12"
    assert s.indicators_total == 31
    assert s.indicators_found >= 25


def test_every_cusip_gets_both_predictions(sample_result):
    assert len(sample_result.prices) == len(sample_result.maturities)
    assert len(sample_result.volumes) == len(sample_result.maturities)
    assert {p.cusip for p in sample_result.prices} == {m.cusip for m in sample_result.maturities}


def test_scores_cover_the_whole_framework(sample_result):
    assert len(sample_result.scores) == 31
    assert all(sc.name and sc.hypothesis for sc in sample_result.scores)


def test_calibration_is_reported(sample_result):
    cal = sample_result.calibration
    assert cal["fit_to_os"] is True
    assert cal["fit"]["n_cusips"] == 7
    # Calibration must not make the fit worse.
    assert cal["fit"]["mae_bp_after"] <= cal["fit"]["mae_bp_before"]


def test_no_fit_leaves_the_spread_uncalibrated(sample_doc):
    result = analyze_document(sample_doc, AnalysisOptions(fit_to_os=False))
    assert result.calibration["fit_to_os"] is False
    assert "fit" not in result.calibration


def test_a_document_with_no_schedule_still_scores_indicators():
    from munibond.pdf import load_text

    doc = load_text("prose", "<<<PAGE 1>>>\n" + (
        "The Bonds are limited obligations payable solely from Revenues of the System. "
        "Neither the faith and credit nor the taxing power of the City is pledged. "
        "The Bonds have been assigned the rating of \"AA\" (stable outlook) by S&P Global "
        "Ratings. Dated June 1, 2021."
    ))
    result = analyze_document(doc, AnalysisOptions())
    assert result.maturities == []
    assert result.prices == []
    assert any("no maturity schedule" in w for w in result.warnings)
    assert result.summary.indicators_found > 0


def test_result_serialises_to_json(sample_result):
    payload = json.loads(json.dumps(sample_result.to_dict()))
    assert payload["summary"]["n_cusips"] == 7
    assert len(payload["indicator_scores"]) == 31
    assert len(payload["price_predictions"]) == 7


# -- reports -----------------------------------------------------------------
def test_console_report_contains_the_key_sections(sample_result):
    text = render_console(sample_result)
    for needle in ("INDICATOR SCORECARD", "PRICE MODEL", "TRADE VOLUME MODEL",
                   "VERDICT", "more positive"):
        assert needle in text
    assert "167593L42" in text


def test_markdown_report_renders(sample_result):
    md = render_markdown(sample_result)
    assert md.startswith("# Muni Bond Tool")
    assert "| # | Category | Indicator |" in md
    assert "## Price prediction" in md
    assert "## Trade volume prediction" in md


def test_html_report_is_self_contained(sample_result):
    """No asset is fetched at render time, so the report opens offline.

    Links out to EMMA and to news stories are expected and are not assets; the
    SVG namespace URI is an identifier, not a request.
    """
    import re

    html = render_html(sample_result)
    assert html.startswith("<!doctype html>")
    assert "<style>" in html and "</html>" in html
    assert "Indicator scorecard" in html
    fetched = re.findall(r"""(?:src|rel=.stylesheet.[^>]*href)=.https?://""", html)
    assert fetched == []
    assert "@import" not in html


def test_html_escapes_document_text(sample_doc):
    """Text lifted out of a filing must not be able to inject markup."""
    result = analyze_document(sample_doc, AnalysisOptions())
    result.summary.issuer = "<script>alert(1)</script>"
    html = render_html(result)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_csv_export(sample_result, tmp_path):
    paths = write_csvs(sample_result, str(tmp_path))
    assert len(paths) == 2
    import csv

    with open(paths[0], encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 31
    assert rows[0]["price_verdict"] in ("more positive", "more negative", "neutral", "not found")
    with open(paths[1], encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 7
    assert "expected_trades_steady" in rows[0]


# -- CLI ---------------------------------------------------------------------
def test_cli_indicators_listing(capsys):
    assert main(["indicators"]) == 0
    out = capsys.readouterr().out
    assert "31 indicators" in out
    assert "Total par amount" in out


def test_cli_indicators_json(capsys):
    assert main(["indicators", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["indicators"]) == 31


def test_cli_rejects_a_missing_file():
    with pytest.raises(SystemExit, match="no such file"):
        main(["analyze", "does-not-exist.pdf"])


def test_cli_rejects_a_bad_date():
    with pytest.raises(SystemExit, match="ISO date"):
        main(["analyze", __file__, "--settlement", "not-a-date"])


@pytest.mark.parametrize("fmt", ["html", "csv"])
def test_cli_rejects_file_formats_without_an_output_directory(fmt, tmp_path):
    """Checked before the PDF is parsed, so the failure is immediate."""
    pdf = tmp_path / "statement.pdf"
    pdf.write_bytes(b"%PDF-1.4 not really a pdf")
    with pytest.raises(SystemExit, match="needs --out"):
        main(["analyze", str(pdf), "--format", fmt])


# -- the real statement -------------------------------------------------------
def test_ohare_end_to_end(ohare_result):
    s = ohare_result.summary
    assert s.total_par == 2_012_880_000
    assert s.n_cusips == 34
    assert s.n_series == 3
    assert s.issuer == "City of Chicago"
    assert s.sector == "airport"
    assert s.indicators_found == 31
    assert len(ohare_result.prices) == 34
    assert len(ohare_result.volumes) == 34
    assert ohare_result.warnings == []


def test_ohare_calibration_is_accurate(ohare_result):
    """The model must reprice the issue's own 34 CUSIPs closely."""
    fit = ohare_result.calibration["fit"]
    assert fit["n_cusips"] == 34
    assert fit["mae_bp_after"] < 6.0
    assert fit["max_abs_bp_after"] < 20.0
    assert fit["mae_bp_after"] < fit["mae_bp_before"]


def test_ohare_measures_its_own_amt_penalty(ohare_result):
    """2018A and 2018B share 2036-2039 maturities, which prices the AMT penalty."""
    measured = ohare_result.calibration["amt_penalty_bp_measured"]
    assert 15.0 < measured < 30.0


def test_ohare_reads_the_first_coupon_date(ohare_result):
    assert ohare_result.calibration["first_coupon_date"].isoformat() == "2019-07-01"


def test_ohare_every_score_has_a_direction(ohare_result):
    for sc in ohare_result.scores:
        assert sc.price_direction != UNKNOWN or sc.volume_direction != UNKNOWN
        assert sc.display_value != "not found"


def test_ohare_taxable_series_prices_off_treasuries(ohare_result):
    taxable = [p for p in ohare_result.prices if p.series == "2018C"]
    exempt = [p for p in ohare_result.prices if p.series == "2018B"]
    assert len(taxable) == 2
    assert min(p.benchmark_yield for p in taxable) > max(p.benchmark_yield for p in exempt)


def test_ohare_reports_are_writable(ohare_result, tmp_path):
    for name, text in (
        ("report.txt", render_console(ohare_result)),
        ("report.md", render_markdown(ohare_result)),
        ("report.html", render_html(ohare_result)),
    ):
        path = os.path.join(str(tmp_path), name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        assert os.path.getsize(path) > 2000
