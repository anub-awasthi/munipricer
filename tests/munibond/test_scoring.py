"""Scoring: turning a reading into a positive or negative verdict."""

import pytest

from munibond.framework import Indicator, load_framework, validate
from munibond.models import NEGATIVE, NEUTRAL, POSITIVE, UNKNOWN, Reading
from munibond.scoring import (
    composite,
    direction,
    score_all,
    score_reading,
    total_spread_adjustment,
    total_volume_multiplier,
    verdict,
)


def make_indicator(**overrides) -> Indicator:
    base = dict(
        n=1, id="test", category="Test", name="Test indicator", feature="x",
        hypothesis="h", framework_link="l", applies="issue", sector=None, os_hint=None,
        price_rationale="pr", volume_rationale="vr",
        price={"type": "none"}, volume={"type": "none"},
    )
    base.update(overrides)
    return Indicator(**base)


def test_direction_thresholds():
    assert direction(1.0, True) == POSITIVE
    assert direction(-1.0, True) == NEGATIVE
    assert direction(0.0, True) == NEUTRAL
    assert direction(0.2, True) == NEUTRAL  # inside the neutral band
    assert direction(2.0, False) == UNKNOWN


def test_bands_scoring_picks_the_right_band():
    ind = make_indicator(price={"type": "bands", "metric": "v",
                                "bands": [[0, 10, -2], [10, 100, 0], [100, None, 2]],
                                "bp_scale": 5.0})
    for value, expected in ((5, -2.0), (50, 0.0), (1000, 2.0)):
        sc = score_reading(ind, Reading("test", True, "v", {"v": value}))
        assert sc.price_score == expected


def test_a_positive_score_tightens_the_spread():
    """Positive is good for price, so the basis-point effect is negative."""
    ind = make_indicator(price={"type": "bands", "metric": "v",
                                "bands": [[0, None, 2]], "bp_scale": 6.0})
    sc = score_reading(ind, Reading("test", True, "v", {"v": 1}))
    assert sc.price_score == 2.0
    assert sc.price_bp_effect == -12.0
    assert sc.price_direction == POSITIVE


def test_a_negative_score_widens_the_spread():
    ind = make_indicator(price={"type": "bands", "metric": "v",
                                "bands": [[0, None, -1.5]], "bp_scale": 4.0})
    sc = score_reading(ind, Reading("test", True, "v", {"v": 1}))
    assert sc.price_bp_effect == 6.0
    assert sc.price_direction == NEGATIVE


def test_bool_scoring():
    ind = make_indicator(volume={"type": "bool", "metric": "flag",
                                 "true_score": 1.0, "false_score": -1.0,
                                 "pct_scale": 10.0})
    yes = score_reading(ind, Reading("test", True, "y", {"flag": True}))
    no = score_reading(ind, Reading("test", True, "n", {"flag": False}))
    assert yes.volume_multiplier == pytest.approx(1.10)
    assert no.volume_multiplier == pytest.approx(1 / 1.10, rel=1e-3)


def test_per_cusip_indicators_report_direction_without_an_issue_level_effect():
    """Tax status and the like are applied per CUSIP in the price model."""
    ind = make_indicator(
        applies="per_cusip",
        price={"type": "bool", "metric": "f", "true_score": -1.0, "false_score": 0.0,
               "bp_scale": 24.0},
        volume={"type": "bool", "metric": "f", "true_score": -1.0, "false_score": 0.0,
                "pct_scale": 15.0},
    )
    sc = score_reading(ind, Reading("test", True, "AMT", {"f": True}))
    assert sc.price_direction == NEGATIVE
    assert sc.price_score == -1.0
    assert sc.price_bp_effect == 0.0
    assert sc.volume_multiplier == 1.0


def test_a_missing_reading_scores_as_unknown():
    ind = make_indicator(price={"type": "bands", "metric": "v",
                                "bands": [[0, None, 2]], "bp_scale": 5.0})
    sc = score_reading(ind, Reading("test", False))
    assert sc.price_direction == UNKNOWN
    assert sc.price_bp_effect == 0.0


def test_a_missing_metric_scores_as_unknown():
    """Found in the document, but the specific number was not parsed."""
    ind = make_indicator(price={"type": "bands", "metric": "absent",
                                "bands": [[0, None, 2]], "bp_scale": 5.0})
    sc = score_reading(ind, Reading("test", True, "found but unparsed", {}))
    assert sc.price_direction == UNKNOWN


def test_value_outside_every_band_is_unknown():
    ind = make_indicator(price={"type": "bands", "metric": "v",
                                "bands": [[0, 10, 1]], "bp_scale": 5.0})
    sc = score_reading(ind, Reading("test", True, "v", {"v": 999}))
    assert sc.price_direction == UNKNOWN


def test_composite_ignores_indicators_the_document_did_not_answer():
    framework = load_framework()
    readings = [Reading(i.id, False) for i in framework.indicators]
    scores = score_all(framework, readings)
    assert composite(scores) == (0.0, 0.0)
    assert total_spread_adjustment(scores) == 0.0
    assert total_volume_multiplier(scores) == 1.0


def test_verdict_wording():
    assert "clearly supportive" in verdict(1.5, "price")
    assert "mildly supportive" in verdict(0.5, "price")
    assert "balanced" in verdict(0.0, "price")
    assert "mildly adverse" in verdict(-0.5, "volume")
    assert "clearly adverse" in verdict(-1.5, "volume")
    assert "trading activity" in verdict(0.0, "volume")


def test_framework_validation_rejects_a_bad_scoring_block():
    with pytest.raises(ValueError, match="unknown scoring type"):
        validate([make_indicator(price={"type": "nonsense"})])
    with pytest.raises(ValueError, match="needs metric and bands"):
        validate([make_indicator(price={"type": "bands"})])
    with pytest.raises(ValueError, match="low, high, score"):
        validate([make_indicator(price={"type": "bands", "metric": "v",
                                        "bands": [[0, 1]]})])


def test_framework_validation_rejects_duplicate_ids():
    with pytest.raises(ValueError, match="duplicate indicator id"):
        validate([make_indicator(), make_indicator()])


def test_shipped_framework_is_valid_and_complete():
    framework = load_framework()
    assert len(framework.indicators) == 31
    assert all(i.price_rationale and i.volume_rationale for i in framework.indicators)
    assert all(i.hypothesis for i in framework.indicators)
    # Every indicator must be scoreable on at least one dimension.
    assert all(i.price["type"] != "none" or i.volume["type"] != "none"
               for i in framework.indicators)
