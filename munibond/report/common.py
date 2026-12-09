"""Shared formatting helpers for the report writers."""

from __future__ import annotations

from ..models import NEGATIVE, NEUTRAL, POSITIVE, UNKNOWN, AnalysisResult

ARROWS = {POSITIVE: "+", NEGATIVE: "-", NEUTRAL: "=", UNKNOWN: "?"}
WORDS = {
    POSITIVE: "more positive",
    NEGATIVE: "more negative",
    NEUTRAL: "neutral",
    UNKNOWN: "not found",
}
SYMBOLS = {POSITIVE: "▲", NEGATIVE: "▼", NEUTRAL: "●", UNKNOWN: "—"}


def money(value: float | None, decimals: int = 0) -> str:
    if value is None:
        return "n/a"
    return f"${value:,.{decimals}f}"


def compact_money(value: float | None) -> str:
    if value is None:
        return "n/a"
    for cutoff, suffix, scale in ((1e9, "B", 1e9), (1e6, "M", 1e6), (1e3, "K", 1e3)):
        if abs(value) >= cutoff:
            return f"${value / scale:,.1f}{suffix}"
    return f"${value:,.0f}"


def pct(value: float | None, decimals: int = 2) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.{decimals}f}%"


def signed_bp(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:+.1f}"


def score_bar(score: float, width: int = 9) -> str:
    """A small text gauge from -2 to +2 with the midpoint marked."""
    mid = width // 2
    cells = ["·"] * width
    cells[mid] = "|"
    pos = int(round(mid + (score / 2.0) * mid))
    pos = max(0, min(width - 1, pos))
    cells[pos] = "#"
    return "".join(cells)


def volume_totals(result: AnalysisResult) -> dict[str, float]:
    from ..volume import issue_totals

    return issue_totals(result.volumes)


def disclaimer_lines() -> list[str]:
    return [
        "This tool reads a disclosure document and applies a documented, editable",
        "scoring framework to it. The price and volume figures are model estimates,",
        "not quotes, forecasts or investment advice. Indicator directions are",
        "hypotheses drawn from the framework spreadsheet, not findings. Verify every",
        "extracted value against the cited page before relying on it.",
    ]
