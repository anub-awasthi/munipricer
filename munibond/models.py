"""Core data structures shared across extraction, scoring and prediction."""

from __future__ import annotations

import datetime as _dt
from dataclasses import asdict, dataclass, field
from typing import Any

Direction = str  # one of: "positive", "negative", "neutral", "unknown"

POSITIVE = "positive"
NEGATIVE = "negative"
NEUTRAL = "neutral"
UNKNOWN = "unknown"


def _jsonable(value: Any) -> Any:
    if isinstance(value, _dt.date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


@dataclass
class Page:
    """One page of the official statement."""

    number: int  # 1-based PDF page number
    raw: str
    text: str  # normalised, single-line

    def __len__(self) -> int:  # pragma: no cover - convenience only
        return len(self.text)


@dataclass
class Document:
    """A parsed official statement."""

    path: str
    pages: list[Page]
    full_text: str
    page_offsets: list[int]  # start offset of each page within full_text

    def page_for_offset(self, offset: int) -> int:
        """Map a full_text offset back to a 1-based PDF page number."""
        lo, hi = 0, len(self.page_offsets) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.page_offsets[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1

    @property
    def n_pages(self) -> int:
        return len(self.pages)


@dataclass
class Maturity:
    """A single CUSIP in the issue."""

    series: str
    tax_status: str  # "AMT" | "Non-AMT" | "Taxable" | "Unknown"
    maturity_year: int
    kind: str  # "Serial" | "Term"
    par: float
    coupon: float  # decimal, e.g. 0.05
    price: float  # percent of par, e.g. 107.607
    yield_at_issue: float  # decimal, e.g. 0.0407
    cusip: str
    isin: str | None = None
    priced_to_call: bool = False
    insurer: str | None = None
    source_page: int | None = None

    # Derived (filled by the pipeline)
    maturity_date: _dt.date | None = None
    years_to_maturity: float | None = None
    years_to_call: float | None = None
    years_to_worst: float | None = None
    share_of_issue: float | None = None
    size_bucket: str | None = None

    @property
    def is_discount(self) -> bool:
        return self.price < 100.0

    @property
    def is_premium(self) -> bool:
        return self.price > 100.0

    @property
    def is_taxable(self) -> bool:
        return self.tax_status.lower() == "taxable"

    @property
    def is_amt(self) -> bool:
        return self.tax_status.upper() == "AMT"

    @property
    def is_insured(self) -> bool:
        return bool(self.insurer)

    def to_dict(self) -> dict[str, Any]:
        return _jsonable(asdict(self))


@dataclass
class Evidence:
    """Where in the PDF a reading came from."""

    page: int | None
    quote: str


@dataclass
class Reading:
    """What the extractor found in the PDF for one indicator."""

    indicator_id: str
    found: bool
    display_value: str = "not found"
    metrics: dict[str, Any] = field(default_factory=dict)
    evidence: list[Evidence] = field(default_factory=list)
    note: str | None = None

    def metric(self, name: str, default: Any = None) -> Any:
        return self.metrics.get(name, default)

    def to_dict(self) -> dict[str, Any]:
        return {
            "indicator_id": self.indicator_id,
            "found": self.found,
            "display_value": self.display_value,
            "metrics": _jsonable(self.metrics),
            "evidence": [asdict(e) for e in self.evidence],
            "note": self.note,
        }


@dataclass
class IndicatorScore:
    """Scored verdict for one indicator: the "more positive or negative" call."""

    indicator_id: str
    n: int
    category: str
    name: str
    display_value: str
    found: bool
    price_score: float  # -2 .. +2, positive = supportive of a higher price
    volume_score: float  # -2 .. +2, positive = supportive of more trading
    price_direction: Direction
    volume_direction: Direction
    price_bp_effect: float  # signed bp added to the credit spread
    volume_multiplier: float  # multiplicative effect on expected trade count
    price_rationale: str
    volume_rationale: str
    hypothesis: str
    evidence: list[Evidence] = field(default_factory=list)
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return _jsonable(d)


@dataclass
class PricePrediction:
    cusip: str
    series: str
    maturity_year: int
    par: float
    coupon: float
    os_price: float
    os_yield: float
    benchmark_yield: float
    credit_spread_bp: float
    structure_adjust_bp: float
    predicted_yield: float
    predicted_price: float
    predicted_bid_price: float
    predicted_ask_price: float
    transaction_cost_bp: float
    residual_vs_os_bp: float
    years_to_worst: float
    components: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _jsonable(asdict(self))


@dataclass
class VolumePrediction:
    cusip: str
    series: str
    maturity_year: int
    par: float
    expected_trades_year1: float
    expected_trades_steady: float
    expected_par_volume_year1: float
    expected_par_volume_steady: float
    turnover_year1: float
    turnover_steady: float
    odd_lot_share: float
    avg_trade_size: float
    liquidity_tier: str
    components: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _jsonable(asdict(self))


@dataclass
class IssueSummary:
    issuer: str | None
    obligor: str | None
    os_date: _dt.date | None
    delivery_date: _dt.date | None
    total_par: float | None
    n_cusips: int
    n_series: int
    sector: str | None
    composite_price_score: float
    composite_volume_score: float
    price_verdict: str
    volume_verdict: str
    indicators_found: int
    indicators_total: int

    def to_dict(self) -> dict[str, Any]:
        return _jsonable(asdict(self))


@dataclass
class AnalysisResult:
    """Everything the tool produces for one official statement."""

    source_path: str
    n_pages: int
    summary: IssueSummary
    scores: list[IndicatorScore]
    maturities: list[Maturity]
    prices: list[PricePrediction]
    volumes: list[VolumePrediction]
    readings: list[Reading]
    calibration: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    # Set when a trade extract was supplied: realised activity for the CUSIPs
    # that traded, plus the market calibration the file supports.
    trades: Any | None = None
    # The per-CUSIP output: which of the three input situations applied, the
    # views built for it, and the news behind them.
    situation: Any | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "n_pages": self.n_pages,
            "summary": self.summary.to_dict(),
            "indicator_scores": [s.to_dict() for s in self.scores],
            "maturities": [m.to_dict() for m in self.maturities],
            "price_predictions": [p.to_dict() for p in self.prices],
            "volume_predictions": [v.to_dict() for v in self.volumes],
            "readings": [r.to_dict() for r in self.readings],
            "calibration": _jsonable(self.calibration),
            "warnings": self.warnings,
            "trades": self.trades.to_dict() if self.trades is not None else None,
            "situation": self.situation.to_dict() if self.situation is not None else None,
        }
