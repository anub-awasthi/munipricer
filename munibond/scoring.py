"""Turn extracted readings into "more positive or more negative" verdicts.

Every indicator is scored on the same -2..+2 scale, where a positive score means
the evidence in the filing is supportive of a *higher price* (for the price
score) or of *more trading* (for the volume score). The score then converts into
two model inputs:

* ``price_bp_effect`` -- signed basis points added to the credit spread. A
  positive score tightens the spread, so the basis-point effect is negative.
* ``volume_multiplier`` -- a multiplicative effect on the expected trade count.
"""

from __future__ import annotations

from typing import Any

from .framework import Framework, Indicator
from .models import (
    NEGATIVE,
    NEUTRAL,
    POSITIVE,
    UNKNOWN,
    IndicatorScore,
    Reading,
)

NEUTRAL_BAND = 0.25  # |score| at or below this reads as neutral


def direction(score: float, found: bool) -> str:
    if not found:
        return UNKNOWN
    if score > NEUTRAL_BAND:
        return POSITIVE
    if score < -NEUTRAL_BAND:
        return NEGATIVE
    return NEUTRAL


def score_reading(indicator: Indicator, reading: Reading) -> IndicatorScore:
    price_score = _apply(indicator.price, reading)
    volume_score = _apply(indicator.volume, reading)

    price_bp = 0.0
    if price_score is not None and not indicator.is_per_cusip:
        # A positive score is supportive of price, i.e. a tighter spread.
        price_bp = -price_score * float(indicator.price.get("bp_scale", 0.0))

    volume_mult = 1.0
    if volume_score is not None and not indicator.is_per_cusip:
        pct = float(indicator.volume.get("pct_scale", 0.0)) / 100.0
        if pct:
            volume_mult = (1.0 + pct) ** volume_score

    ps = price_score if price_score is not None else 0.0
    vs = volume_score if volume_score is not None else 0.0
    scored = reading.found and (price_score is not None or volume_score is not None)

    return IndicatorScore(
        indicator_id=indicator.id,
        n=indicator.n,
        category=indicator.category,
        name=indicator.name,
        display_value=reading.display_value,
        found=reading.found,
        price_score=round(ps, 3),
        volume_score=round(vs, 3),
        price_direction=direction(ps, scored),
        volume_direction=direction(vs, scored),
        price_bp_effect=round(price_bp, 2),
        volume_multiplier=round(volume_mult, 4),
        price_rationale=indicator.price_rationale,
        volume_rationale=indicator.volume_rationale,
        hypothesis=indicator.hypothesis,
        evidence=reading.evidence,
        note=reading.note,
    )


def _apply(block: dict[str, Any], reading: Reading) -> float | None:
    """Evaluate one scoring block against a reading. None = not scoreable."""
    kind = block.get("type", "none")
    if kind == "none":
        return None
    if not reading.found:
        return None

    if kind == "fixed":
        return float(block.get("score", 0.0))

    metric = block.get("metric")
    value = reading.metrics.get(metric) if metric else None

    if kind == "bool":
        if value is None:
            return None
        return float(block["true_score"] if value else block["false_score"])

    if kind == "map":
        if value is None:
            return None
        table = block.get("map", {})
        return float(table.get(str(value), block.get("default", 0.0)))

    if kind == "bands":
        if value is None or isinstance(value, bool):
            return None
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            return None
        for low, high, score in block["bands"]:
            lo = float("-inf") if low is None else float(low)
            hi = float("inf") if high is None else float(high)
            if lo <= numeric < hi:
                return float(score)
        return None

    return None


def score_all(
    framework: Framework, readings: list[Reading]
) -> list[IndicatorScore]:
    by_id = {r.indicator_id: r for r in readings}
    out: list[IndicatorScore] = []
    for indicator in framework.indicators:
        reading = by_id.get(indicator.id) or Reading(
            indicator_id=indicator.id, found=False
        )
        out.append(score_reading(indicator, reading))
    return out


def composite(scores: list[IndicatorScore]) -> tuple[float, float]:
    """Average the scored indicators into an issue-level price and volume score.

    Only indicators that produced a non-neutral, scoreable verdict count, so a
    statement that does not discuss half the framework is not dragged toward
    zero by the silence.
    """
    price = [s.price_score for s in scores if s.found and s.price_direction != UNKNOWN]
    volume = [s.volume_score for s in scores if s.found and s.volume_direction != UNKNOWN]
    p = sum(price) / len(price) if price else 0.0
    v = sum(volume) / len(volume) if volume else 0.0
    return round(p, 3), round(v, 3)


def verdict(score: float, kind: str = "price") -> str:
    """Phrase a composite score the way the report states it."""
    noun = "pricing" if kind == "price" else "trading activity"
    if score >= 1.0:
        return f"clearly supportive of {noun}"
    if score >= 0.35:
        return f"mildly supportive of {noun}"
    if score > -0.35:
        return f"balanced for {noun}"
    if score > -1.0:
        return f"mildly adverse for {noun}"
    return f"clearly adverse for {noun}"


def total_spread_adjustment(scores: list[IndicatorScore]) -> float:
    """Sum the issue-level basis-point effects."""
    return round(sum(s.price_bp_effect for s in scores), 2)


def total_volume_multiplier(scores: list[IndicatorScore]) -> float:
    mult = 1.0
    for s in scores:
        mult *= s.volume_multiplier
    return round(mult, 4)
