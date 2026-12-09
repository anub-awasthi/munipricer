"""
Tests for statement.py, the bridge from the statement reader (munibond) to the market model.

Authors: Anubhav Awasthi, Ibukun Agbaje
"""
import datetime as dt
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MUNIBOND_NO_NETWORK", "1")

import statement as S  # noqa: E402

AS_OF = dt.date(2026, 8, 1)
SAMPLE = os.path.join(ROOT, "tests", "munibond", "fixtures", "sample_cover.txt")


@pytest.fixture(scope="module")
def result():
    return S.analyze_statement("sample_cover.txt", open(SAMPLE, encoding="utf-8").read(), as_of=AS_OF)


@pytest.fixture(scope="module")
def bonds(result):
    return {b.cusip: b for b in S.bonds_from_statement(result, AS_OF)}


@pytest.fixture(scope="module")
def pricer():
    from predict import MuniPricer
    return MuniPricer(os.path.join(ROOT, "models"))


def test_statement_fills_the_reference_fields_msrb_lacks(bonds):
    b = bonds["167593L42"].bond
    assert b["coupon"] == 4.0
    assert b["maturity_date"] == dt.date(2043, 1, 1)
    assert b["rating"] == "AA-"                       # mean of S&P A+ and Fitch AA-
    assert b["state"] == "IL"
    assert b["sector"] == "Transportation"            # airport revenue pledge
    assert b["issue_size_mm"] == pytest.approx(150.0)
    assert b["insured"] is True                       # BAM-insured term bond
    assert bonds["167593L59"].bond["insured"] is False


def test_every_field_has_a_source_and_only_unread_fields_are_defaults(bonds):
    for sb in bonds.values():
        assert all(sb.sources[k] for k in sb.sources)
        assert sb.defaulted == ["bank_qualified"]


def test_call_flag_follows_the_statement_call_date(bonds):
    assert bonds["167593L42"].bond["callable"] is True and bonds["167593L42"].call_date == dt.date(2029, 1, 1)
    assert bonds["167593H96"].bond["callable"] is False   # 2021 maturity, before the 2029 call


def test_redeemed_maturities_are_flagged(bonds):
    assert bonds["167593H88"].matured and bonds["167593H96"].matured
    assert not bonds["167593L59"].matured


def test_price_to_worst_premium_goes_to_call_discount_to_maturity():
    px_call, used = S.price_to_worst(5.0, 3.0, AS_OF, dt.date(2048, 1, 1), dt.date(2029, 1, 1))
    px_mat = S.price_to_worst(5.0, 3.0, AS_OF, dt.date(2048, 1, 1), None)[0]
    assert used == "call" and px_call < px_mat
    px, used = S.price_to_worst(3.0, 4.5, AS_OF, dt.date(2048, 1, 1), dt.date(2029, 1, 1))
    assert used == "maturity" and px < 100


def test_market_model_prices_a_statement_bond_to_worst(pricer, bonds):
    res = S.price_bond(pricer, bonds["167593L59"], as_of=AS_OF)
    assert res["price_low"] <= res["price"] <= res["price_high"]
    assert res["priced_to"] == "call"
    assert res["price"] <= res["price_to_maturity"]


def test_cross_check_says_when_the_statement_value_is_stale(pricer, result, bonds):
    sb = bonds["167593L59"]
    cc = S.cross_check(result, sb, S.price_bond(pricer, sb, as_of=AS_OF))
    assert cc.statement_price is not None
    assert cc.agrees is None and "more than six months" in cc.note


def test_taxable_and_matured_bonds_are_not_priced(pricer):
    """The market model learns tax-exempt spreads. A taxable bond, or one that has redeemed, gets a reason, not a
    number. Checked on the real O'Hare 2018 analysis, which has a taxable 2018C series."""
    r = S.load_analysis_json(os.path.join(ROOT, "examples", "ohare-2018", "ohare-2018.analysis.json"))
    bonds = {b.cusip: b for b in S.bonds_from_statement(r, AS_OF)}
    assert len(bonds) == 34
    assert bonds["167593H62"].priceable.startswith("taxable")
    assert bonds["167593H88"].priceable == "matured"
    with pytest.raises(ValueError):
        S.price_bond(pricer, bonds["167593H62"], as_of=AS_OF)
    live = [b for b in bonds.values() if not b.priceable]
    assert len(live) > 20
    for b in live:
        res = S.price_bond(pricer, b, as_of=AS_OF)
        assert 60 < res["price_low"] <= res["price"] <= res["price_high"] < 140


def test_saved_analysis_round_trips(result, tmp_path):
    import json
    path = tmp_path / "a.json"
    path.write_text(json.dumps(result.to_dict()))
    again = S.load_analysis_json(str(path))
    assert again.summary.issuer == result.summary.issuer
    assert [m.cusip for m in again.maturities] == [m.cusip for m in result.maturities]
    assert S.bonds_from_statement(again, AS_OF)[0].bond == S.bonds_from_statement(result, AS_OF)[0].bond


def test_bond_math_reproduces_every_printed_ohare_price():
    """The 34 prices printed on the O'Hare 2018 cover, re-derived from their yields."""
    import json

    import evaluate_statement as E
    a = json.load(open(E.OHARE, encoding="utf-8"))
    rows = E.bond_math_check(a)
    assert len(rows) == 34 and max(abs(r[6]) for r in rows) <= 0.003
