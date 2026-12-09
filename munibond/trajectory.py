"""Project a bond's price and trading volume forward, quarter by quarter.

Two forces dominate a municipal bond's price path and both are arithmetic
rather than opinion:

* **Pull to par.** Whatever a bond is worth today, it redeems at 100. A premium
  bond must decline to par and a discount bond must rise to it, and the path is
  determined by the remaining cash flows.
* **Roll-down.** As the bond shortens it is valued against a nearer, usually
  lower, point of the yield curve, which supports the price.

On top of those sits the part that is a judgement: a credit spread shift implied
by the news search, which decays over a few quarters because a headline tells
you about the near term, not about 2050. The spread shift is bounded so the news
can tilt the path but never dominate the arithmetic.

Everything is reported indexed to 100 at the first quarter, which is what makes
two bonds with different dollar prices comparable on one chart.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import asdict, dataclass, field
from typing import Any

from .bondmath import price_from_schedule, price_to_worst_scheduled
from .curves import Curve
from .models import Maturity

# How quickly a news-driven spread shift fades. Four quarters means a headline's
# effect is roughly halved within a year and gone within three.
NEWS_HALF_LIFE_QUARTERS = 4.0
# How quickly a news-driven burst of trading fades: faster than the price effect,
# because activity spikes resolve in weeks.
NEWS_VOLUME_HALF_LIFE_QUARTERS = 2.0


def quarter_label(date: dt.date) -> str:
    return f"Q{(date.month - 1) // 3 + 1} {date.year}"


def quarter_starts(start: dt.date, end: dt.date, cap: int = 160) -> list[dt.date]:
    """The first day of each quarter from *start* through *end*."""
    out: list[dt.date] = []
    year, quarter = start.year, (start.month - 1) // 3
    while len(out) < cap:
        day = dt.date(year, quarter * 3 + 1, 1)
        if day > end:
            break
        if day >= dt.date(start.year, (start.month - 1) // 3 * 3 + 1, 1):
            out.append(day)
        quarter += 1
        if quarter > 3:
            quarter = 0
            year += 1
    return out


@dataclass
class PricePoint:
    quarter: str
    date: dt.date
    years_remaining: float
    benchmark_yield: float
    spread_bp: float
    yield_: float
    price: float
    index: float  # price relative to the first quarter, = 100 at the start

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["date"] = self.date.isoformat()
        return d


@dataclass
class VolumePoint:
    quarter: str
    date: dt.date
    years_remaining: float
    expected_trades: float
    expected_par: float
    index: float  # trades relative to the first quarter

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["date"] = self.date.isoformat()
        return d


@dataclass
class Trajectory:
    cusip: str
    series: str
    maturity_year: int
    coupon: float
    par: float
    start_price: float
    redemption_date: dt.date | None
    prices: list[PricePoint] = field(default_factory=list)
    volumes: list[VolumePoint] = field(default_factory=list)
    news_spread_bp: float = 0.0
    news_volume_multiplier: float = 1.0
    drivers: list[str] = field(default_factory=list)

    @property
    def peak(self) -> PricePoint | None:
        return max(self.prices, key=lambda p: p.index) if self.prices else None

    @property
    def trough(self) -> PricePoint | None:
        return min(self.prices, key=lambda p: p.index) if self.prices else None

    def shape(self) -> str:
        """A sentence describing the path, for the report."""
        if len(self.prices) < 3:
            return "too few quarters to describe a path"
        first, last = self.prices[0], self.prices[-1]
        peak, trough = self.peak, self.trough
        bits = [f"indexed to 100 at {first.quarter}"]
        if peak and peak.index > max(first.index, last.index) + 0.5:
            bits.append(f"rising to {peak.index:.0f} by {peak.quarter}")
        if trough and trough.index < min(first.index, last.index) - 0.5:
            bits.append(f"falling to {trough.index:.0f} by {trough.quarter}")
        bits.append(f"ending at {last.index:.0f} at redemption in {last.quarter}")
        return ", ".join(bits)

    def to_dict(self) -> dict[str, Any]:
        return {
            "cusip": self.cusip,
            "series": self.series,
            "maturity_year": self.maturity_year,
            "coupon": self.coupon,
            "par": self.par,
            "start_price": self.start_price,
            "redemption_date": self.redemption_date.isoformat()
            if self.redemption_date else None,
            "news_spread_bp": self.news_spread_bp,
            "news_volume_multiplier": self.news_volume_multiplier,
            "shape": self.shape(),
            "drivers": self.drivers,
            "prices": [p.to_dict() for p in self.prices],
            "volumes": [v.to_dict() for v in self.volumes],
        }


def _decay(quarters: float, half_life: float) -> float:
    return 0.5 ** (quarters / half_life)


def _solve_spread(
    maturity: Maturity,
    curve: Curve,
    target_price: float,
    settle: dt.date,
    redemption: dt.date,
    dated: dt.date,
    first_coupon: dt.date | None,
    call_date: dt.date | None = None,
    lo: float = -300.0,
    hi: float = 2000.0,
) -> float:
    """The credit spread, in bp, that prices *maturity* at *target_price*."""
    years = max(0.01, (redemption - settle).days / 365.25)

    def price_at(spread_bp: float) -> float:
        ytm = curve.at(years) + spread_bp / 10_000.0
        if call_date and call_date > settle:
            price, _which = price_to_worst_scheduled(
                maturity.coupon, ytm, dated, settle, redemption, call_date,
                first_coupon=first_coupon,
            )
            return price
        return price_from_schedule(
            maturity.coupon, ytm, dated, settle, redemption,
            first_coupon=first_coupon,
        )

    # Price falls as the spread widens, so bisect on a decreasing function.
    for _ in range(80):
        mid = (lo + hi) / 2.0
        if price_at(mid) > target_price:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2.0, 2)


def project(
    maturity: Maturity,
    curve: Curve,
    base_spread_bp: float,
    *,
    dated_date: dt.date,
    as_of: dt.date,
    news_spread_bp: float = 0.0,
    news_volume_multiplier: float = 1.0,
    steady_trades_per_year: float = 0.0,
    first_coupon: dt.date | None = None,
    call_date: dt.date | None = None,
    max_quarters: int = 160,
    anchor_price: float | None = None,
) -> Trajectory:
    """Project one CUSIP from *as_of* to redemption.

    ``anchor_price`` pins the first quarter to a price the bond is actually
    worth today -- its fair value, or its last traded price -- by solving for
    the spread that reproduces it. Without it the path still has the right
    shape, but starts wherever the supplied spread happens to put it, which
    makes the index harder to read against a real quote.
    """
    # The path runs to final maturity, which is the bond's length. A callable
    # bond is valued to worst at every quarter instead of being assumed away at
    # its call: if rates rise it will not be called, and the holder is left with
    # the long bond. Ending the path at the call would hide exactly that risk.
    redemption = maturity.maturity_date or dt.date(maturity.maturity_year, 1, 1)
    live_call = call_date if (maturity.priced_to_call and call_date
                              and call_date > as_of) else None

    quarters = quarter_starts(as_of, redemption, cap=max_quarters)
    if not quarters:
        quarters = [as_of]

    if anchor_price is not None and anchor_price > 0:
        base_spread_bp = _solve_spread(
            maturity, curve, anchor_price, quarters[0], redemption,
            dated_date, first_coupon, call_date=live_call,
        )

    traj = Trajectory(
        cusip=maturity.cusip,
        series=maturity.series,
        maturity_year=maturity.maturity_year,
        coupon=maturity.coupon,
        par=maturity.par,
        start_price=maturity.price,
        redemption_date=redemption,
        news_spread_bp=round(news_spread_bp, 2),
        news_volume_multiplier=round(news_volume_multiplier, 4),
    )

    first_price: float | None = None
    for i, day in enumerate(quarters):
        years_left = max(0.0, (redemption - day).days / 365.25)
        spread = base_spread_bp + news_spread_bp * _decay(i, NEWS_HALF_LIFE_QUARTERS)
        benchmark = curve.at(years_left)
        ytm = benchmark + spread / 10_000.0
        if years_left <= 0.01:
            price = 100.0
        else:
            price, _which = price_to_worst_scheduled(
                coupon=maturity.coupon,
                ytm=ytm,
                dated=dated_date,
                settle=day,
                maturity_date=redemption,
                call_date=live_call if (live_call and live_call > day) else None,
                first_coupon=first_coupon,
            )
        if first_price is None:
            first_price = price or 1.0
        traj.prices.append(
            PricePoint(
                quarter=quarter_label(day),
                date=day,
                years_remaining=round(years_left, 2),
                benchmark_yield=round(benchmark, 6),
                spread_bp=round(spread, 1),
                yield_=round(ytm, 6),
                price=round(price, 3),
                index=round(price / first_price * 100.0, 2),
            )
        )

    _project_volume(traj, quarters, maturity, dated_date, steady_trades_per_year,
                    news_volume_multiplier, live_call)
    _describe(traj, news_spread_bp)
    return traj


def _project_volume(
    traj: Trajectory,
    quarters: list[dt.date],
    maturity: Maturity,
    dated_date: dt.date,
    steady_per_year: float,
    news_multiplier: float,
    call_date: dt.date | None,
) -> None:
    """Expected trades per quarter over the bond's remaining life.

    Activity falls as a bond seasons into buy-and-hold hands, lifts around a
    call date as refunding is decided, and lifts again in the final year as
    holders roll out of a maturing position.
    """
    base_quarter = max(0.0, steady_per_year) / 4.0
    first: float | None = None
    for i, day in enumerate(quarters):
        age_years = max(0.0, (day - dated_date).days / 365.25)
        years_left = max(0.0, (traj.redemption_date - day).days / 365.25) \
            if traj.redemption_date else 0.0

        # Seasoning: activity decays with age toward a floor of about 45% of
        # the steady rate, which is where a well-held muni settles.
        seasoning = 0.45 + 0.55 * _decay(age_years, 6.0)
        # Call-date attention, within a year either side.
        call_bump = 1.0
        if call_date:
            gap = abs((call_date - day).days) / 365.25
            if gap < 1.0:
                call_bump = 1.0 + 0.45 * (1.0 - gap)
        # Maturity roll-out in the final year.
        maturity_bump = 1.0 + 0.35 * max(0.0, 1.0 - years_left) if years_left < 1 else 1.0
        news = 1.0 + (news_multiplier - 1.0) * _decay(i, NEWS_VOLUME_HALF_LIFE_QUARTERS)

        trades = base_quarter * seasoning * call_bump * maturity_bump * news
        if first is None:
            first = trades or 1.0
        avg_size = max(1.0, maturity.par / max(1.0, steady_per_year or 1.0)) \
            if steady_per_year else 0.0
        traj.volumes.append(
            VolumePoint(
                quarter=quarter_label(day),
                date=day,
                years_remaining=round(years_left, 2),
                expected_trades=round(trades, 2),
                expected_par=round(trades * min(avg_size, maturity.par), 0),
                index=round(trades / first * 100.0, 1) if first else 0.0,
            )
        )


def _describe(traj: Trajectory, news_bp: float) -> None:
    """Explain the path in terms of where it starts *today*, not at issue."""
    if not traj.prices:
        return
    start = traj.prices[0].price
    if start > 100.5:
        traj.drivers.append(
            f"Pull to par: the bond is worth {start:.2f} today and must redeem at "
            "100, which drags the price down over its remaining life even if "
            "nothing changes in the credit."
        )
    elif start < 99.5:
        traj.drivers.append(
            f"Pull to par: the bond is worth {start:.2f} today and is carried up "
            "toward 100 as redemption approaches."
        )
    else:
        traj.drivers.append(
            f"The bond is worth {start:.2f} today, close to par, so pull to par "
            "is a small effect."
        )
    traj.drivers.append(
        "Roll-down supports the price as the bond shortens and is valued against "
        "a nearer point of the yield curve."
    )
    if abs(news_bp) >= 1.0:
        direction = "tighter" if news_bp < 0 else "wider"
        traj.drivers.append(
            f"News moves the credit spread {abs(news_bp):.0f} bp {direction} in the "
            f"near quarters, fading with a {NEWS_HALF_LIFE_QUARTERS:.0f}-quarter "
            "half-life."
        )
    else:
        traj.drivers.append("News left the spread effectively unchanged.")


# ---------------------------------------------------------------------------
# Probability of profit
# ---------------------------------------------------------------------------
def _normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


@dataclass
class ProfitOdds:
    cusip: str
    horizon_years: float
    entry_price: float
    expected_price: float
    carry: float
    round_trip_cost: float
    expected_gain: float
    price_volatility: float
    probability: float
    basis: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def probability_of_profit(
    traj: Trajectory,
    entry_price: float,
    coupon: float,
    round_trip_cost_bp: float,
    yield_volatility_bp: float = 70.0,
    horizon_years: float = 1.0,
    observed_price_sd: float | None = None,
) -> ProfitOdds:
    """Odds that buying at *entry_price* shows a gain over the horizon.

    Profit means total return over the horizon -- the modelled price change plus
    the coupon earned -- exceeding the round-trip cost of getting in and out.
    The uncertainty is the bond's own price volatility, taken from the observed
    dispersion of its trades where there are enough of them, and otherwise from
    duration times a yield volatility assumption.

    This is a model statement about a single bond under a normal approximation,
    not a backtested frequency.
    """
    # A bond that redeems inside the horizon is held only until then: it pays
    # coupon for that shorter period and is repaid at par, so measuring a full
    # year of carry on it would invent income that is never received.
    years_left = traj.prices[0].years_remaining if traj.prices else horizon_years
    effective = max(0.01, min(horizon_years, years_left))

    target_index = min(len(traj.prices) - 1, max(1, int(round(effective * 4))))
    expected = traj.prices[target_index].price if traj.prices else entry_price
    carry = coupon * 100.0 * effective
    cost = entry_price * round_trip_cost_bp / 10_000.0
    gain = (expected - entry_price) + carry - cost

    if observed_price_sd and observed_price_sd > 0.05:
        sd = observed_price_sd * math.sqrt(effective)
        basis = "observed dispersion of this CUSIP's trades"
    else:
        # Modified duration approximated from remaining life to final
        # maturity. For a callable bond that is deliberately the long leg: the
        # risk that matters is rates rising, the call not happening and the
        # holder being left with the long bond.
        duration = min(years_left, 25.0) * 0.75
        sd = duration * (yield_volatility_bp / 100.0) * math.sqrt(effective)
        basis = (
            f"duration {duration:.1f} times a {yield_volatility_bp:.0f} bp "
            "yield-volatility assumption"
        )
    sd = max(sd, 0.25)

    return ProfitOdds(
        cusip=traj.cusip,
        horizon_years=round(effective, 3),
        entry_price=round(entry_price, 3),
        expected_price=round(expected, 3),
        carry=round(carry, 3),
        round_trip_cost=round(cost, 3),
        expected_gain=round(gain, 3),
        price_volatility=round(sd, 3),
        probability=round(_normal_cdf(gain / sd), 4),
        basis=basis,
    )
