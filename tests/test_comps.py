"""
Tests for comps.py, the comparable-bonds view added after the practitioner review.

Authors: Anubhav Awasthi, Ibukun Agbaje, Eno Okon
"""
import os
import sys

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import comps as C  # noqa: E402


@pytest.fixture(scope="module")
def pricer():
    from predict import MuniPricer
    return MuniPricer(os.path.join(ROOT, "models"))


def test_comps_are_similar_and_exclude_the_bond(pricer):
    bond = pricer.ref.iloc[0].to_dict()
    c = C.find_comps(pricer.ref, bond, pricer.as_of, n=12)
    assert len(c) == 12
    assert bond["cusip"] not in set(c["cusip"])
    assert (c["sector"] == bond["sector"]).all()                  # enough same-sector bonds in the universe
    assert c["distance"].is_monotonic_increasing
    years = (pd.Timestamp(bond["maturity_date"]) - pricer.as_of).days / 365.25
    assert (c["years_to_maturity"] - years).abs().median() < 5


def test_matured_bonds_are_never_comps(pricer):
    bond = pricer.ref.iloc[0].to_dict()
    late = pricer.as_of + pd.DateOffset(years=6)
    c = C.find_comps(pricer.ref, bond, late, n=50)
    assert (pd.to_datetime(c["maturity_date"]) > late).all()


def test_sector_falls_back_with_a_penalty_when_too_few(pricer):
    bond = dict(pricer.ref.iloc[0].to_dict(), sector="Stadiums")    # a sector nobody has
    c = C.find_comps(pricer.ref, bond, pricer.as_of, n=12)
    assert len(c) == 12 and (c["distance"] >= C.SECTOR_PENALTY).all()


def test_comps_price_moves_with_the_comp_spreads(pricer):
    bond = pricer.ref.iloc[0].to_dict()
    c = C.find_comps(pricer.ref, bond, pricer.as_of, n=12)
    base = C.comps_price(c, bond, 3.0, pricer.as_of)
    wider = C.comps_price(c.assign(last_spread=c["last_spread"] + 0.5), bond, 3.0, pricer.as_of)
    assert base["price_low"] <= base["price"] <= base["price_high"]
    assert wider["price"] < base["price"]                          # wider spreads, cheaper bond
    assert C.comps_price(c.head(2), bond, 3.0, pricer.as_of) is None


def test_category_summary_and_activity(pricer):
    bond = pricer.ref.iloc[0].to_dict()
    s = C.category_summary(C.find_comps(pricer.ref, bond, pricer.as_of))
    assert s["n"] == 12 and 0 <= s["share_traded_30d"] <= 1 and s["median_trades_per_year"] >= 1
    trades = pd.DataFrame({"cusip": ["A", "A", "A", "B"],
                           "trade_date": pd.to_datetime(["2026-01-01", "2026-09-01", "2026-09-20", "2025-01-01"])})
    a = C.activity_from_trades(trades, "2026-10-01").set_index("cusip")
    assert a.loc["A", "n_trades_90d"] == 2 and a.loc["A", "n_trades_365d"] == 3 and a.loc["B", "n_trades_365d"] == 0
