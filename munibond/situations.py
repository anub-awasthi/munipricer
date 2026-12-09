"""Decide what to produce from whatever the user supplied, and produce it.

The tool takes an official statement, a list of CUSIPs, or both, and the output
follows the input:

===========================  ==========================================
Supplied                     Produced
===========================  ==========================================
Statement **and** CUSIPs     Full per-CUSIP view: price and volume
                             trajectories to redemption, a reasonable
                             price, the last reported trade, and a
                             buy signal
CUSIPs only                  Reasonable price and last reported trade
                             with a buy signal
Statement only               A table over every CUSIP in the issue
===========================  ==========================================

With CUSIPs alone there is no statement to read, so the credit inputs that
would normally come from the filing are absent. The tool says so rather than
quietly substituting defaults: every figure carries the basis it was computed
from.
"""

from __future__ import annotations

import datetime as dt
import statistics
from dataclasses import asdict, dataclass, field
from typing import Any

from .config import ModelConfig
from .costs import effective_spread_bp
from .curves import Curve, CurveSet
from .marketdata import LastTrade, emma_url, resolve
from .models import Maturity, PricePrediction
from .news import NewsSignal
from .trades import CusipTrades, Trade, aggregate
from .trajectory import ProfitOdds, Trajectory, probability_of_profit, project

SITUATION_BOTH = "statement_and_cusips"
SITUATION_CUSIP_ONLY = "cusips_only"
SITUATION_STATEMENT_ONLY = "statement_only"

# A CUSIP's trading measured against the typical municipal bond. The default
# stands in until a trade extract supplies a real median.
DEFAULT_MEDIAN_MUNI_TRADES_PER_YEAR = 8.0


def classify(has_statement: bool, cusips: list[str]) -> str:
    if has_statement and cusips:
        return SITUATION_BOTH
    if cusips:
        return SITUATION_CUSIP_ONLY
    return SITUATION_STATEMENT_ONLY


def normalise_cusips(raw: list[str] | None) -> list[str]:
    """Accept repeated flags, comma or whitespace separated lists, any case."""
    out: list[str] = []
    for chunk in raw or []:
        for piece in str(chunk).replace(",", " ").split():
            piece = piece.strip().upper()
            if piece and piece not in out:
                out.append(piece)
    return out


# ---------------------------------------------------------------------------
@dataclass
class BuySignal:
    verdict: str          # "buy" | "do not buy" | "no view"
    reasoning: str
    edge_points: float | None = None
    edge_bp: float | None = None
    reasonable_price: float | None = None
    market_price: float | None = None
    round_trip_cost: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CusipView:
    """Everything the tool can say about one CUSIP."""

    cusip: str
    in_statement: bool
    matured: bool = False
    series: str | None = None
    maturity_year: int | None = None
    coupon: float | None = None
    par: float | None = None
    issue_par: float | None = None
    yield_at_issue: float | None = None
    reasonable_price: float | None = None
    reasonable_yield: float | None = None
    reasonable_basis: str = ""
    last_trade: LastTrade | None = None
    buy: BuySignal | None = None
    trajectory: Trajectory | None = None
    profit_odds: ProfitOdds | None = None
    observed: CusipTrades | None = None
    expected_trades_per_year: float | None = None
    volume_vs_muni_average: float | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "cusip": self.cusip,
            "in_statement": self.in_statement,
            "matured": self.matured,
            "series": self.series,
            "maturity_year": self.maturity_year,
            "coupon": self.coupon,
            "par": self.par,
            "issue_par": self.issue_par,
            "yield_at_issue": self.yield_at_issue,
            "reasonable_price": self.reasonable_price,
            "reasonable_yield": self.reasonable_yield,
            "reasonable_basis": self.reasonable_basis,
            "last_trade": self.last_trade.to_dict() if self.last_trade else None,
            "buy": self.buy.to_dict() if self.buy else None,
            "trajectory": self.trajectory.to_dict() if self.trajectory else None,
            "profit_odds": self.profit_odds.to_dict() if self.profit_odds else None,
            "observed_trades": self.observed.to_dict() if self.observed else None,
            "expected_trades_per_year": self.expected_trades_per_year,
            "volume_vs_muni_average": self.volume_vs_muni_average,
            "emma_url": emma_url(self.cusip),
            "notes": self.notes,
        }


@dataclass
class SituationResult:
    situation: str
    cusips_requested: list[str] = field(default_factory=list)
    views: list[CusipView] = field(default_factory=list)
    news: NewsSignal | None = None
    as_of: dt.date | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "situation": self.situation,
            "cusips_requested": self.cusips_requested,
            "as_of": self.as_of.isoformat() if self.as_of else None,
            "news": self.news.to_dict() if self.news else None,
            "views": [v.to_dict() for v in self.views],
            "notes": self.notes,
        }


# ---------------------------------------------------------------------------
def build_views(
    *,
    situation: str,
    cusips: list[str],
    maturities: list[Maturity],
    prices: list[PricePrediction],
    volumes: list,
    trades: list[Trade] | None,
    news: NewsSignal | None,
    cfg: ModelConfig,
    curves: CurveSet,
    as_of: dt.date,
    dated_date: dt.date | None,
    first_coupon: dt.date | None,
    call_date: dt.date | None,
    price_provider: str | None = None,
    provider=None,
    median_muni_trades: float | None = None,
) -> SituationResult:
    """Assemble the per-CUSIP views this situation calls for."""
    result = SituationResult(
        situation=situation, cusips_requested=list(cusips), news=news, as_of=as_of
    )
    by_cusip = {m.cusip.upper(): m for m in maturities}
    price_by = {p.cusip.upper(): p for p in prices}
    vol_by = {v.cusip.upper(): v for v in volumes}
    observed = aggregate(trades) if trades else {}
    issue_par = sum(m.par for m in maturities) or None

    median_muni = median_muni_trades or _median_muni_trades(observed, trades)

    targets = cusips or [m.cusip for m in maturities]
    news_bp = news.price_spread_bp if news else 0.0
    news_vol = news.volume_multiplier if news else 1.0

    for cusip in targets:
        key = cusip.upper()
        maturity = by_cusip.get(key)
        view = CusipView(cusip=key, in_statement=maturity is not None)

        view.last_trade = resolve(
            key, trades, provider_command=price_provider, provider=provider
        )
        view.observed = observed.get(key)

        if maturity is None:
            _view_without_statement(view, cfg, news, trades or [], provider)
        else:
            _view_with_statement(
                view, maturity, price_by.get(key), vol_by.get(key), issue_par,
                cfg, curves, as_of, dated_date, first_coupon, call_date,
                news_bp, news_vol, situation, median_muni,
            )
        _buy_signal(view, cfg)
        result.views.append(view)

    _situation_notes(result, situation, news)
    return result


def _median_muni_trades(
    observed: dict[str, CusipTrades], trades: list[Trade] | None
) -> float:
    """The typical municipal CUSIP's annual trade count, for comparison."""
    if not observed or not trades:
        return DEFAULT_MEDIAN_MUNI_TRADES_PER_YEAR
    dates = [t.trade_date for t in trades if t.trade_date]
    if not dates:
        return DEFAULT_MEDIAN_MUNI_TRADES_PER_YEAR
    window = max(1, (max(dates) - min(dates)).days + 1)
    counts = [s.annualised_trades(window) for s in observed.values()]
    return statistics.median(counts) if counts else DEFAULT_MEDIAN_MUNI_TRADES_PER_YEAR


def _view_with_statement(
    view: CusipView,
    maturity: Maturity,
    prediction: PricePrediction | None,
    volume,
    issue_par: float | None,
    cfg: ModelConfig,
    curves: CurveSet,
    as_of: dt.date,
    dated_date: dt.date | None,
    first_coupon: dt.date | None,
    call_date: dt.date | None,
    news_bp: float,
    news_vol: float,
    situation: str,
    median_muni: float,
) -> None:
    view.series = maturity.series
    view.maturity_year = maturity.maturity_year
    view.coupon = maturity.coupon
    view.par = maturity.par
    view.issue_par = issue_par
    view.yield_at_issue = maturity.yield_at_issue

    # A statement describes the bonds as issued, and an older one will contain
    # maturities that have since redeemed. Those are not investable and must
    # not be priced or scored as though they were.
    redemption = maturity.maturity_date or dt.date(maturity.maturity_year, 1, 1)
    if redemption <= as_of:
        view.matured = True
        view.reasonable_basis = (
            f"matured on {redemption}: this maturity has already redeemed and "
            "is no longer outstanding"
        )
        view.notes.append(
            f"Redeemed {redemption}. Shown because it is in the statement, but "
            "it cannot be bought and carries no forward price or volume."
        )
        return

    curve: Curve
    curve, _warn = curves.pick(
        "taxable" if maturity.is_taxable else "tax_exempt", as_of
    )

    if prediction is not None:
        # The filing's fair value, moved by whatever the news search found.
        spread = prediction.credit_spread_bp + prediction.structure_adjust_bp + news_bp
        view.reasonable_yield = round(
            curve.at(max(0.01, _years(as_of, maturity))) + spread / 10_000.0, 6
        )
        view.reasonable_basis = (
            f"statement fair value at a {spread:.0f} bp spread "
            f"(model {prediction.credit_spread_bp + prediction.structure_adjust_bp:.0f} bp"
            + (f", news {news_bp:+.0f} bp" if abs(news_bp) >= 0.5 else "")
            + ")"
        )

    if volume is not None:
        view.expected_trades_per_year = volume.expected_trades_steady
        if median_muni > 0:
            view.volume_vs_muni_average = round(
                volume.expected_trades_steady / median_muni, 2
            )

    # The projection is built in every situation that has a statement behind
    # it: the summary table needs its one-year point for the odds of profit,
    # even though only the full view charts the whole path.
    anchor = _anchor_price(view, prediction)
    traj = project(
        maturity, curve,
        base_spread_bp=(prediction.credit_spread_bp + prediction.structure_adjust_bp)
        if prediction else 70.0,
        dated_date=dated_date or as_of,
        as_of=as_of,
        news_spread_bp=news_bp,
        news_volume_multiplier=news_vol,
        steady_trades_per_year=view.expected_trades_per_year or 0.0,
        first_coupon=first_coupon,
        call_date=call_date,
        anchor_price=anchor,
    )
    view.reasonable_price = traj.prices[0].price if traj.prices else None
    if situation == SITUATION_BOTH:
        view.trajectory = traj

    # Profit is measured from what it would cost to buy today: the last
    # traded price where one exists, otherwise the model's own value.
    entry = (view.last_trade.price if view.last_trade and view.last_trade.available
             else view.reasonable_price)
    if entry and traj.prices:
        size = cfg.vmap("avg_trade_size").get(maturity.size_bucket or "", 50_000.0)
        view.profit_odds = probability_of_profit(
            traj, entry, maturity.coupon,
            round_trip_cost_bp=effective_spread_bp(cfg, size, entry),
            observed_price_sd=_observed_sd(view.observed),
        )


def _anchor_price(view: CusipView, prediction: PricePrediction | None) -> float | None:
    """Where the trajectory should start.

    Only an observed price anchors it. The filing's fair price is a valuation
    as at the issue date, often years ago, and forcing today's first quarter to
    that figure misprices anything whose remaining life has changed materially
    since -- a bond weeks from redemption would start above par. With no
    observed price the projection simply values the bond at today's curve and
    the model's spread, which is the right default.
    """
    if view.last_trade and view.last_trade.available:
        return view.last_trade.price
    return None


def _observed_sd(observed: CusipTrades | None) -> float | None:
    """Price dispersion for this CUSIP, if enough trades were seen."""
    if observed is None or observed.n_trades < 6 or observed.price_range_bp is None:
        return None
    # A range across a handful of trades is roughly four standard deviations.
    return max(0.05, observed.price_range_bp / 100.0 / 4.0)


RECENT_WINDOW_DAYS = 30
MIN_RECENT_TRADES = 3


def _recent_median_price(
    cusip: str, trades: list[Trade], window_days: int = RECENT_WINDOW_DAYS
) -> tuple[float | None, int, dt.date | None]:
    """Median price over the most recent trades, not the whole history.

    A bond that has drifted over months is not well described by the median of
    the whole period, which is dominated by stale levels. Only the last few
    weeks of trading say where it is now.
    """
    mine = [t for t in trades
            if t.cusip.upper() == cusip.upper() and t.trade_date and t.price]
    if not mine:
        return None, 0, None
    mine.sort(key=lambda t: t.trade_date)  # type: ignore[arg-type,return-value]
    last_date = mine[-1].trade_date
    cutoff = last_date - dt.timedelta(days=window_days)  # type: ignore[operator]
    recent = [t for t in mine if t.trade_date and t.trade_date >= cutoff]
    if len(recent) < MIN_RECENT_TRADES:
        recent = mine[-max(MIN_RECENT_TRADES, 1):]
    prices = [t.price for t in recent if t.price]
    if not prices:
        return None, 0, last_date
    return statistics.median(prices), len(prices), last_date


def _view_without_statement(
    view: CusipView,
    cfg: ModelConfig,
    news: NewsSignal | None,
    trades: list[Trade],
    provider=None,
) -> None:
    """A CUSIP with no filing behind it: say what is missing and why."""
    view.notes.append(
        "No official statement was supplied for this CUSIP, so there is no "
        "coupon, maturity or credit detail to value it from."
    )
    if view.observed and view.observed.n_trades:
        recent, n_recent, last_date = _recent_median_price(view.cusip, trades)
        view.reasonable_price = recent if recent is not None else view.observed.median_price
        view.reasonable_basis = (
            f"median of the {n_recent} most recent trades to {last_date} "
            f"(of {view.observed.n_trades} in the extract); no filing was "
            "available to value the bond independently, so this is where it "
            "has been trading rather than what it is worth"
        )
        if news and abs(news.price_spread_bp) >= 1.0:
            view.notes.append(
                f"News moves the spread {news.price_spread_bp:+.0f} bp, but without "
                "the bond's duration that cannot be turned into a price effect."
            )
    elif provider is not None and hasattr(provider, "recent_level"):
        median, n_recent, as_at = provider.recent_level(view.cusip)
        if median is not None:
            view.reasonable_price = median
            view.reasonable_basis = (
                f"median of the {n_recent} most recent trades to {as_at} in the "
                "configured price source; no filing was available to value the "
                "bond independently, so this is where it has been trading rather "
                "than what it is worth"
            )
        else:
            _no_price_basis(view)
    else:
        _no_price_basis(view)


def _no_price_basis(view: CusipView) -> None:
    view.reasonable_basis = (
        "not computable: no statement to value from and no trades observed"
    )
    view.notes.append(
        "Supply the official statement, or a trade extract or price source "
        "containing this CUSIP, to get a reasonable price."
    )


def _years(as_of: dt.date, maturity: Maturity) -> float:
    target = maturity.maturity_date or dt.date(maturity.maturity_year, 1, 1)
    return max(0.01, (target - as_of).days / 365.25)


def _buy_signal(view: CusipView, cfg: ModelConfig) -> None:
    """Compare the market against the model, net of the cost of trading."""
    if view.matured:
        view.buy = BuySignal(
            verdict="no view",
            reasoning="The bond has already matured, so there is nothing to buy.",
        )
        return
    market = view.last_trade.price if view.last_trade and view.last_trade.available else None
    fair = view.reasonable_price

    if market is None:
        view.buy = BuySignal(
            verdict="no view",
            reasoning=(
                "No recent trade price is available for this CUSIP, so there is "
                "nothing to compare the model's value against. EMMA refuses "
                "automated requests; open the EMMA link to check by hand, or "
                "supply a trade extract that covers it."
            ),
            reasonable_price=fair,
        )
        return
    if fair is None:
        view.buy = BuySignal(
            verdict="no view",
            reasoning=(
                "A traded price is available but there is no independent value "
                "to compare it with: supply the official statement for this CUSIP."
            ),
            market_price=market,
        )
        return

    cost = market * 25.0 / 10_000.0  # half of a 50 bp round trip, as the entry cost
    edge = fair - market - cost
    stale = view.last_trade.staleness_days if view.last_trade else None
    stale_note = (
        f" The last trade was {stale} days ago, on {view.last_trade.trade_date}, "
        f"so the comparison is only as current as that."
        if stale is not None and view.last_trade else ""
    )
    if edge > 0:
        verdict = "buy"
        reasoning = (
            f"The model values this bond at {fair:.3f} against a last traded price "
            f"of {market:.3f}. After an estimated {cost:.3f} point cost of buying, "
            f"that leaves {edge:+.3f} points of value, so the bond screens cheap."
            + stale_note
        )
    else:
        verdict = "do not buy"
        reasoning = (
            f"The model values this bond at {fair:.3f} against a last traded price "
            f"of {market:.3f}. After an estimated {cost:.3f} point cost of buying, "
            f"the margin is {edge:+.3f} points, so the bond does not screen cheap."
            + stale_note
        )
    view.buy = BuySignal(
        verdict=verdict,
        reasoning=reasoning,
        edge_points=round(edge, 3),
        edge_bp=round(edge / market * 10_000, 1) if market else None,
        reasonable_price=round(fair, 3),
        market_price=round(market, 3),
        round_trip_cost=round(cost, 3),
    )


def _situation_notes(
    result: SituationResult, situation: str, news: NewsSignal | None
) -> None:
    if situation == SITUATION_CUSIP_ONLY:
        result.notes.append(
            "Only CUSIPs were supplied. Prices come from observed trades where "
            "available; add the official statement for trajectories, yields and "
            "a model valuation."
        )
    missing = [v.cusip for v in result.views if not v.in_statement]
    if missing and situation == SITUATION_BOTH:
        result.notes.append(
            f"{len(missing)} requested CUSIP(s) are not in this statement: "
            + ", ".join(missing[:8])
        )
    no_price = [v.cusip for v in result.views
                if not (v.last_trade and v.last_trade.available)
                and not v.matured]
    if no_price:
        result.notes.append(
            f"No traded price found for {len(no_price)} CUSIP(s). There is no "
            "public price API to query -- EMMA refuses automated requests -- so "
            "point --price-source at a folder of trade extracts, or at a command "
            "for a subscription feed, to widen coverage."
        )
    if news is not None and not news.found and not news.errors:
        result.notes.append("The news search returned nothing for this credit.")
