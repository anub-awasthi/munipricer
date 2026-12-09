"""Load executed-trade data and compare it with the model's predictions.

The input is an MSRB RTRS-style trade extract -- one row per trade with a CUSIP,
trade date, par traded, dollar price and yield. Two things are done with it:

* **Realised versus predicted.** Where a CUSIP in the analysed statement also
  appears in the trade file, the actual trade count, par volume, trade size,
  odd-lot share and traded price are set against what the model predicted.
* **Market calibration.** The file as a whole is a sample of how municipal
  bonds actually trade, which is used to fit the volume model's parameters.
  Before this, those parameters were reasoned estimates with nothing to check
  them against.

What can be calibrated depends on what the extract covers, and the summary says
so rather than quietly fitting a parameter the data cannot support. A file of
newly issued bonds, for example, measures the odd-lot share and the seasoning
curve well but says nothing about how a ten-year-old bond trades.
"""

from __future__ import annotations

import csv
import datetime as dt
import math
import os
import re
import statistics
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any

from .models import Maturity, VolumePrediction
from .xlsxread import excel_date, iter_records

BLOCK_PAR = 100_000.0


# ---------------------------------------------------------------------------
# Column mapping
# ---------------------------------------------------------------------------
# RTRS extracts label columns either with a bare name or with the field name in
# parentheses ("(par_traded) The par value of the trade"), and EMMA downloads
# use their own wording. Each field lists the tokens that identify it, tried in
# order, so all three shapes load without configuration.
FIELD_TOKENS: dict[str, tuple[str, ...]] = {
    "cusip": ("cusip",),
    "trade_date": ("trade_date", "trade date", "date of trade"),
    "par": ("par_traded", "par value", "par traded", "par amount", "quantity"),
    "price": ("dollar_price", "dollar price", "price"),
    "yield": ("yield",),
    "maturity_date": ("maturity_date", "maturity date", "maturity"),
    "dated_date": ("dated_date", "dated date"),
    "time": ("time_of_trade", "time of trade", "time"),
    "trade_type": ("trade_type", "transaction type", "trade type"),
    "control_number": ("rtrs_control_number", "control number"),
}

_PAREN = re.compile(r"\(([a-z0-9_]+)\)", re.IGNORECASE)


def map_columns(header: list[str]) -> dict[str, str]:
    """Map our field names onto the header's column names."""
    mapping: dict[str, str] = {}
    lowered = {h: h.lower() for h in header}
    tagged = {}
    for h in header:
        m = _PAREN.search(h)
        if m:
            tagged[m.group(1).lower()] = h

    for field_name, tokens in FIELD_TOKENS.items():
        for token in tokens:
            key = token.replace(" ", "_")
            if key in tagged:
                mapping[field_name] = tagged[key]
                break
        else:
            for h, low in lowered.items():
                if any(t in low for t in tokens):
                    mapping[field_name] = h
                    break
    return mapping


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------
@dataclass
class Trade:
    cusip: str
    trade_date: dt.date | None
    par: float
    price: float | None
    yield_: float | None
    dated_date: dt.date | None = None
    maturity_date: dt.date | None = None

    @property
    def is_odd_lot(self) -> bool:
        return 0 < self.par < BLOCK_PAR

    @property
    def age_days(self) -> int | None:
        """Days between the issue's dated date and the trade (negative = when-issued)."""
        if self.trade_date and self.dated_date:
            return (self.trade_date - self.dated_date).days
        return None


def _float(value: str | None) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", "").replace("$", "").strip())
    except ValueError:
        return None


CACHE_HEADER = ["cusip", "trade_date", "par", "price", "yield", "dated_date",
                "maturity_date"]


def _cache_file(path: str, cache_dir: str) -> str:
    stat = os.stat(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    token = f"{int(stat.st_mtime)}-{stat.st_size}"
    return os.path.join(cache_dir, f"{stem}.{token}.trades.csv")


def _write_cache(trades: list[Trade], path: str) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(CACHE_HEADER)
        for t in trades:
            writer.writerow([
                t.cusip,
                t.trade_date.isoformat() if t.trade_date else "",
                t.par,
                "" if t.price is None else t.price,
                "" if t.yield_ is None else t.yield_,
                t.dated_date.isoformat() if t.dated_date else "",
                t.maturity_date.isoformat() if t.maturity_date else "",
            ])
    os.replace(tmp, path)


def _read_cache(path: str) -> list[Trade]:
    out: list[Trade] = []
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        # A truncated or hand-edited cache must be rejected rather than read as
        # an empty trade file, which would silently drop every trade.
        if list(reader.fieldnames or []) != CACHE_HEADER:
            raise ValueError("cache header does not match")
        for row in reader:
            out.append(
                Trade(
                    cusip=row["cusip"],
                    trade_date=dt.date.fromisoformat(row["trade_date"])
                    if row["trade_date"] else None,
                    par=float(row["par"] or 0.0),
                    price=float(row["price"]) if row["price"] else None,
                    yield_=float(row["yield"]) if row["yield"] else None,
                    dated_date=dt.date.fromisoformat(row["dated_date"])
                    if row["dated_date"] else None,
                    maturity_date=dt.date.fromisoformat(row["maturity_date"])
                    if row["maturity_date"] else None,
                )
            )
    return out


def load_trades(
    path: str,
    sheet: int = 1,
    limit: int | None = None,
    cache_dir: str | None = None,
) -> list[Trade]:
    """Read a trade extract from .xlsx or .csv.

    Parsing a large spreadsheet dominates the run time, so ``cache_dir`` keeps a
    flat copy keyed on the source file's size and modification time. Re-running
    the same extract then costs a CSV read instead of an XML parse, which is
    what makes a recurring analysis practical.
    """
    if not os.path.exists(path):
        raise FileNotFoundError(path)

    cached = None
    if cache_dir and limit is None:
        os.makedirs(cache_dir, exist_ok=True)
        cached = _cache_file(path, cache_dir)
        if os.path.exists(cached):
            try:
                return _read_cache(cached)
            except (OSError, ValueError, KeyError):
                pass  # fall through and re-parse

    ext = os.path.splitext(path)[1].lower()
    if ext in (".csv", ".tsv", ".txt"):
        records = _csv_records(path, "\t" if ext == ".tsv" else ",")
    elif ext in (".xlsx", ".xlsm"):
        records = iter_records(path, sheet)
    else:
        raise ValueError(f"unsupported trade file type: {ext or path!r}")

    trades: list[Trade] = []
    mapping: dict[str, str] | None = None
    for record in records:
        if mapping is None:
            mapping = map_columns(list(record))
            missing = [f for f in ("cusip", "trade_date", "par") if f not in mapping]
            if missing:
                raise ValueError(
                    "trade file is missing required column(s): "
                    + ", ".join(missing)
                    + f"; found: {', '.join(list(record)[:12])}"
                )
        cusip = (record.get(mapping["cusip"]) or "").strip().upper()
        if not cusip:
            continue
        par = _float(record.get(mapping["par"])) or 0.0
        trades.append(
            Trade(
                cusip=cusip,
                trade_date=excel_date(record.get(mapping["trade_date"])),
                par=par,
                price=_float(record.get(mapping.get("price", ""))),
                yield_=_pct(_float(record.get(mapping.get("yield", "")))),
                dated_date=excel_date(record.get(mapping.get("dated_date", ""))),
                maturity_date=excel_date(record.get(mapping.get("maturity_date", ""))),
            )
        )
        if limit and len(trades) >= limit:
            break

    if cached:
        try:
            _write_cache(trades, cached)
        except OSError:
            pass  # a cache we cannot write is not an error
    return trades


def _pct(value: float | None) -> float | None:
    """Yields arrive as percentages (2.951); the package works in decimals."""
    return None if value is None else value / 100.0


def _csv_records(path: str, delimiter: str):
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as fh:
        yield from csv.DictReader(fh, delimiter=delimiter)


# ---------------------------------------------------------------------------
# Per-CUSIP aggregation
# ---------------------------------------------------------------------------
@dataclass
class CusipTrades:
    cusip: str
    n_trades: int
    par_traded: float
    median_trade_size: float
    mean_trade_size: float
    largest_trade: float
    odd_lot_trades: int
    odd_lot_share: float
    odd_lot_par_share: float
    first_trade: dt.date | None
    last_trade: dt.date | None
    median_price: float | None
    price_range_bp: float | None
    median_yield: float | None
    dated_date: dt.date | None = None

    @property
    def observed_days(self) -> int:
        if self.first_trade and self.last_trade:
            return max(1, (self.last_trade - self.first_trade).days + 1)
        return 1

    def annualised_trades(self, window_days: int) -> float:
        """Scale the observed count to a yearly rate over the file's window."""
        return self.n_trades * 365.25 / max(1, window_days)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for key in ("first_trade", "last_trade", "dated_date"):
            if isinstance(d[key], dt.date):
                d[key] = d[key].isoformat()
        return d


def aggregate(trades: list[Trade]) -> dict[str, CusipTrades]:
    buckets: dict[str, list[Trade]] = defaultdict(list)
    for t in trades:
        buckets[t.cusip].append(t)
    return {cusip: _summarise(cusip, group) for cusip, group in buckets.items()}


def _summarise(cusip: str, group: list[Trade]) -> CusipTrades:
    pars = [t.par for t in group if t.par > 0]
    prices = [t.price for t in group if t.price]
    yields = [t.yield_ for t in group if t.yield_ is not None]
    dates = [t.trade_date for t in group if t.trade_date]
    odd = [t for t in group if t.is_odd_lot]
    total_par = sum(pars)
    price_range = None
    if len(prices) >= 2:
        lo, hi = min(prices), max(prices)
        mid = (lo + hi) / 2
        if mid > 0:
            price_range = round((hi - lo) / mid * 10_000, 1)
    dated = next((t.dated_date for t in group if t.dated_date), None)
    return CusipTrades(
        cusip=cusip,
        n_trades=len(group),
        par_traded=total_par,
        median_trade_size=statistics.median(pars) if pars else 0.0,
        mean_trade_size=(total_par / len(pars)) if pars else 0.0,
        largest_trade=max(pars) if pars else 0.0,
        odd_lot_trades=len(odd),
        odd_lot_share=round(len(odd) / len(group), 4) if group else 0.0,
        odd_lot_par_share=(
            round(sum(t.par for t in odd) / total_par, 4) if total_par else 0.0
        ),
        first_trade=min(dates) if dates else None,
        last_trade=max(dates) if dates else None,
        median_price=round(statistics.median(prices), 3) if prices else None,
        price_range_bp=price_range,
        median_yield=round(statistics.median(yields), 6) if yields else None,
        dated_date=dated,
    )


# ---------------------------------------------------------------------------
# Market calibration
# ---------------------------------------------------------------------------
SIZE_BUCKETS = (
    (0.0, 5_000_000.0, "Small (<$5M)"),
    (5_000_000.0, 50_000_000.0, "Medium ($5-50M)"),
    (50_000_000.0, float("inf"), "Large (>=$50M)"),
)

SEASONING_BANDS = (
    (-10**6, 0, "when-issued (before settlement)"),
    (0, 31, "days 0-30"),
    (31, 91, "days 31-90"),
    (91, 366, "days 91-365"),
    (366, 10**6, "after the first year"),
)


@dataclass
class MarketCalibration:
    """Volume-model parameters fitted to an observed sample of trades."""

    n_trades: int
    n_cusips: int
    window_start: dt.date | None
    window_end: dt.date | None
    window_days: int
    median_trade_size: float
    mean_trade_size: float
    odd_lot_trade_share: float
    odd_lot_par_share: float
    odd_lot_share_by_bucket: dict[str, float] = field(default_factory=dict)
    avg_trade_size_by_bucket: dict[str, float] = field(default_factory=dict)
    size_slope: float | None = None
    size_intercept: float | None = None
    size_r_squared: float | None = None
    size_n: int = 0
    seasoning_shares: dict[str, float] = field(default_factory=dict)
    seasoning_daily_intensity: dict[str, float] = field(default_factory=dict)
    seasoning_cohort_cusips: int = 0
    median_price_range_bp: float | None = None
    coverage: dict[str, Any] = field(default_factory=dict)
    caveats: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for key in ("window_start", "window_end"):
            if isinstance(d[key], dt.date):
                d[key] = d[key].isoformat()
        return d


def _bucket_for(par: float) -> str:
    for lo, hi, label in SIZE_BUCKETS:
        if lo <= par < hi:
            return label
    return SIZE_BUCKETS[-1][2]


def _ols(points: list[tuple[float, float]]) -> tuple[float, float, float]:
    """Ordinary least squares on (x, y); returns (intercept, slope, r_squared)."""
    n = len(points)
    mx = sum(x for x, _ in points) / n
    my = sum(y for _, y in points) / n
    sxx = sum((x - mx) ** 2 for x, _ in points)
    if sxx <= 1e-12:
        return my, 0.0, 0.0
    sxy = sum((x - mx) * (y - my) for x, y in points)
    slope = sxy / sxx
    intercept = my - slope * mx
    ss_tot = sum((y - my) ** 2 for _, y in points)
    ss_res = sum((y - (intercept + slope * x)) ** 2 for x, y in points)
    r2 = 1 - ss_res / ss_tot if ss_tot > 1e-12 else 0.0
    return intercept, slope, r2


def calibrate(trades: list[Trade], min_cusip_par: float = 50_000.0) -> MarketCalibration:
    """Fit what this sample of trades can support, and record what it cannot."""
    agg = aggregate(trades)
    dates = [t.trade_date for t in trades if t.trade_date]
    start, end = (min(dates), max(dates)) if dates else (None, None)
    window_days = (end - start).days + 1 if start and end else 0

    pars = [t.par for t in trades if t.par > 0]
    odd = [p for p in pars if p < BLOCK_PAR]

    by_bucket_counts: dict[str, list[int]] = defaultdict(list)
    by_bucket_sizes: dict[str, list[float]] = defaultdict(list)
    for summary in agg.values():
        bucket = _bucket_for(summary.par_traded)
        by_bucket_counts[bucket].append(summary.odd_lot_trades * 10**6 // max(1, summary.n_trades))
        by_bucket_sizes[bucket].append(summary.mean_trade_size)

    odd_by_bucket: dict[str, float] = {}
    size_by_bucket: dict[str, float] = {}
    for _lo, _hi, label in SIZE_BUCKETS:
        members = [s for s in agg.values() if _bucket_for(s.par_traded) == label]
        if not members:
            continue
        total = sum(s.n_trades for s in members)
        if total:
            odd_by_bucket[label] = round(
                sum(s.odd_lot_trades for s in members) / total, 4
            )
        sizes = [s.mean_trade_size for s in members if s.mean_trade_size > 0]
        if sizes:
            size_by_bucket[label] = round(statistics.median(sizes), 0)

    # Trade frequency against issue size. Par traded stands in for par
    # outstanding, which is not in a trade extract; see the caveat below.
    points = [
        (math.log10(s.par_traded), math.log10(s.n_trades))
        for s in agg.values()
        if s.par_traded >= min_cusip_par and s.n_trades >= 1
    ]
    intercept = slope = r2 = None
    if len(points) >= 30:
        intercept, slope, r2 = _ols(points)

    calibration = MarketCalibration(
        n_trades=len(trades),
        n_cusips=len(agg),
        window_start=start,
        window_end=end,
        window_days=window_days,
        median_trade_size=round(statistics.median(pars), 0) if pars else 0.0,
        mean_trade_size=round(sum(pars) / len(pars), 0) if pars else 0.0,
        odd_lot_trade_share=round(len(odd) / len(pars), 4) if pars else 0.0,
        odd_lot_par_share=round(sum(odd) / sum(pars), 4) if pars else 0.0,
        odd_lot_share_by_bucket=odd_by_bucket,
        avg_trade_size_by_bucket=size_by_bucket,
        size_slope=round(slope, 4) if slope is not None else None,
        size_intercept=round(intercept, 4) if intercept is not None else None,
        size_r_squared=round(r2, 4) if r2 is not None else None,
        size_n=len(points),
    )
    _add_seasoning(calibration, trades, end)
    ranges = [s.price_range_bp for s in agg.values() if s.price_range_bp is not None]
    if ranges:
        calibration.median_price_range_bp = round(statistics.median(ranges), 1)
    _add_coverage(calibration, trades, agg)
    return calibration


def _add_seasoning(cal: MarketCalibration, trades: list[Trade], end: dt.date | None) -> None:
    """Measure how a new issue's trading decays with age.

    Only issues observed for at least 90 days after their dated date are
    counted. Including the rest would understate the later bands purely because
    the file ends before those bonds reach that age.
    """
    if end is None:
        return
    dated: dict[str, dt.date] = {}
    ages: dict[str, list[int]] = defaultdict(list)
    for t in trades:
        age = t.age_days
        if age is None or t.dated_date is None:
            continue
        dated.setdefault(t.cusip, t.dated_date)
        ages[t.cusip].append(age)
    cohort = {c: v for c, v in ages.items() if (end - dated[c]).days >= 90}
    if not cohort:
        return
    total = sum(len(v) for v in cohort.values())
    if not total:
        return
    cal.seasoning_cohort_cusips = len(cohort)
    for lo, hi, label in SEASONING_BANDS:
        n = sum(1 for v in cohort.values() for a in v if lo <= a < hi)
        if n or lo < 91:
            cal.seasoning_shares[label] = round(n / total, 4)
    for lo, hi, label in ((0, 8, "days 0-7"), (8, 31, "days 8-30"),
                          (31, 61, "days 31-60"), (61, 91, "days 61-90")):
        n = sum(1 for v in cohort.values() for a in v if lo <= a < hi)
        cal.seasoning_daily_intensity[label] = round(n / len(cohort) / (hi - lo), 4)


def _add_coverage(
    cal: MarketCalibration, trades: list[Trade], agg: dict[str, CusipTrades]
) -> None:
    """Record what the sample does and does not support, as explicit caveats."""
    ages = [t.age_days for t in trades if t.age_days is not None]
    seasoned = sum(1 for a in ages if a > 366)
    cal.coverage = {
        "trades_with_age": len(ages),
        "trades_after_first_year": seasoned,
        "seasoned_share": round(seasoned / len(ages), 4) if ages else None,
        "median_trades_per_cusip": statistics.median([s.n_trades for s in agg.values()])
        if agg
        else 0,
    }

    if ages and seasoned / len(ages) < 0.05:
        cal.caveats.append(
            "This extract is almost entirely new-issue and early secondary trading "
            f"({seasoned:,} of {len(ages):,} trades are more than a year after issue). "
            "It measures the odd-lot share, trade size and the first-year seasoning "
            "curve well, but it contains no steady-state trading, so it cannot "
            "calibrate the steady-state trade count or the first-year multiple."
        )
    if cal.size_slope is not None:
        cal.caveats.append(
            "The size-to-frequency slope uses total par traded as a stand-in for par "
            "outstanding, which a trade extract does not carry. Measurement error in "
            "the explanatory variable biases the slope toward zero, so treat "
            f"{cal.size_slope:.3f} as a lower bound on the true size effect."
        )
    if cal.window_days and cal.window_days < 270:
        cal.caveats.append(
            f"The window is {cal.window_days} days, so annualised figures extrapolate "
            "from less than a year and carry whatever seasonality that period had."
        )


# ---------------------------------------------------------------------------
# Realised versus predicted
# ---------------------------------------------------------------------------
@dataclass
class RealisedVsPredicted:
    cusip: str
    series: str
    maturity_year: int
    par: float
    predicted_trades_year: float
    actual_trades_window: int
    actual_trades_annualised: float
    trade_count_ratio: float | None
    predicted_avg_trade_size: float
    actual_median_trade_size: float
    predicted_odd_lot_share: float
    actual_odd_lot_share: float
    predicted_price: float
    actual_median_price: float | None
    price_error: float | None
    actual_median_yield: float | None
    yield_error_bp: float | None
    first_trade: dt.date | None
    last_trade: dt.date | None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for key in ("first_trade", "last_trade"):
            if isinstance(d[key], dt.date):
                d[key] = d[key].isoformat()
        return d


@dataclass
class TradeMatch:
    """How an analysed issue lines up with a trade extract."""

    matched: list[RealisedVsPredicted] = field(default_factory=list)
    unmatched_cusips: list[str] = field(default_factory=list)
    calibration: MarketCalibration | None = None
    source: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def n_matched(self) -> int:
        return len(self.matched)

    def accuracy(self) -> dict[str, Any]:
        """Scoreboard for the matched CUSIPs."""
        if not self.matched:
            return {}
        ratios = [m.trade_count_ratio for m in self.matched if m.trade_count_ratio]
        price_errors = [abs(m.price_error) for m in self.matched if m.price_error is not None]
        yield_errors = [abs(m.yield_error_bp) for m in self.matched if m.yield_error_bp is not None]
        out: dict[str, Any] = {"n_matched": len(self.matched)}
        if ratios:
            out["median_trade_count_ratio"] = round(statistics.median(ratios), 3)
            out["within_2x"] = round(
                sum(1 for r in ratios if 0.5 <= r <= 2.0) / len(ratios), 3
            )
        if price_errors:
            out["median_abs_price_error"] = round(statistics.median(price_errors), 3)
        if yield_errors:
            out["median_abs_yield_error_bp"] = round(statistics.median(yield_errors), 1)
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "n_matched": self.n_matched,
            "unmatched_cusips": self.unmatched_cusips,
            "accuracy": self.accuracy(),
            "matched": [m.to_dict() for m in self.matched],
            "calibration": self.calibration.to_dict() if self.calibration else None,
            "notes": self.notes,
        }


def match_to_analysis(
    maturities: list[Maturity],
    volumes: list[VolumePrediction],
    prices: list[Any],
    trades: list[Trade],
    source: str = "",
) -> TradeMatch:
    """Set the model's per-CUSIP predictions against what actually traded."""
    agg = aggregate(trades)
    dates = [t.trade_date for t in trades if t.trade_date]
    window_days = (max(dates) - min(dates)).days + 1 if dates else 1

    by_volume = {v.cusip: v for v in volumes}
    by_price = {p.cusip: p for p in prices}
    match = TradeMatch(source=source, calibration=calibrate(trades))

    for m in maturities:
        actual = agg.get(m.cusip.upper())
        if actual is None:
            match.unmatched_cusips.append(m.cusip)
            continue
        v = by_volume.get(m.cusip)
        p = by_price.get(m.cusip)
        annualised = actual.annualised_trades(window_days)
        predicted = v.expected_trades_steady if v else 0.0
        price_error = (
            round(p.predicted_price - actual.median_price, 3)
            if p and actual.median_price is not None
            else None
        )
        yield_error = (
            round((p.predicted_yield - actual.median_yield) * 10_000, 1)
            if p and actual.median_yield is not None
            else None
        )
        match.matched.append(
            RealisedVsPredicted(
                cusip=m.cusip,
                series=m.series,
                maturity_year=m.maturity_year,
                par=m.par,
                predicted_trades_year=predicted,
                actual_trades_window=actual.n_trades,
                actual_trades_annualised=round(annualised, 1),
                trade_count_ratio=round(annualised / predicted, 3) if predicted else None,
                predicted_avg_trade_size=v.avg_trade_size if v else 0.0,
                actual_median_trade_size=actual.median_trade_size,
                predicted_odd_lot_share=v.odd_lot_share if v else 0.0,
                actual_odd_lot_share=actual.odd_lot_share,
                predicted_price=p.predicted_price if p else 0.0,
                actual_median_price=actual.median_price,
                price_error=price_error,
                actual_median_yield=actual.median_yield,
                yield_error_bp=yield_error,
                first_trade=actual.first_trade,
                last_trade=actual.last_trade,
            )
        )

    if not match.matched and maturities:
        match.notes.append(
            f"None of the {len(maturities)} CUSIPs in this statement appear in the "
            f"trade file, so there is no realised-versus-predicted comparison. The "
            f"file still calibrates the volume model as a market sample."
        )
    return match


# ---------------------------------------------------------------------------
# Updating the model from a calibration
# ---------------------------------------------------------------------------
def apply_calibration(
    model: dict[str, Any], cal: MarketCalibration, use_size_slope: bool = False
) -> tuple[dict[str, Any], list[str]]:
    """Fold what the trade sample supports into a model config.

    Only parameters the sample can actually identify are changed, and each
    change is returned as a line of provenance. The size slope is left alone by
    default because par traded is a noisy stand-in for par outstanding; pass
    ``use_size_slope=True`` to accept it as a lower bound anyway.
    """
    updated = {k: (dict(v) if isinstance(v, dict) else v) for k, v in model.items()}
    volume = dict(updated.get("volume", {}))
    costs = dict(updated.get("transaction_costs", {}))
    changes: list[str] = []

    if cal.odd_lot_share_by_bucket:
        before = volume.get("odd_lot_share", {})
        merged = dict(before)
        merged.update(cal.odd_lot_share_by_bucket)
        volume["odd_lot_share"] = merged
        changes.append(
            "odd_lot_share: measured per size bucket from "
            f"{cal.n_trades:,} trades ("
            + ", ".join(f"{k} {v:.1%}" for k, v in cal.odd_lot_share_by_bucket.items())
            + ")"
        )

    if cal.avg_trade_size_by_bucket:
        before = volume.get("avg_trade_size", {})
        merged = dict(before)
        merged.update(cal.avg_trade_size_by_bucket)
        volume["avg_trade_size"] = merged
        changes.append(
            "avg_trade_size: median observed trade size per bucket ("
            + ", ".join(
                f"{k} ${v:,.0f}" for k, v in cal.avg_trade_size_by_bucket.items()
            )
            + ")"
        )

    if cal.median_price_range_bp:
        costs["observed_price_range_bp"] = cal.median_price_range_bp
        changes.append(
            f"observed_price_range_bp: {cal.median_price_range_bp:.1f} bp median "
            "intraday price range per CUSIP, recorded for reference (it bounds the "
            "effective spread from above rather than measuring it, since the extract "
            "has no trade-side flag)"
        )

    if cal.seasoning_shares:
        volume["seasoning_shares"] = cal.seasoning_shares
        volume["seasoning_daily_intensity"] = cal.seasoning_daily_intensity
        changes.append(
            "seasoning curve recorded from "
            f"{cal.seasoning_cohort_cusips:,} issues observed 90+ days after issue"
        )

    if use_size_slope and cal.size_slope is not None:
        volume["log_par_slope"] = cal.size_slope
        volume["log_par_intercept"] = cal.size_intercept
        changes.append(
            f"log_par_slope: {cal.size_slope:.3f} (R^2 {cal.size_r_squared:.2f}) - "
            "accepted on request; biased toward zero by the par proxy"
        )

    volume["_calibrated_from"] = {
        "trades": cal.n_trades,
        "cusips": cal.n_cusips,
        "window": f"{cal.window_start} to {cal.window_end}",
    }
    updated["volume"] = volume
    updated["transaction_costs"] = costs
    return updated, changes
