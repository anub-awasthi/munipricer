"""Predict a fair secondary-market yield and price for each CUSIP.

The prediction is built up transparently::

    predicted yield = benchmark(tenor)
                    + issue credit spread   (rating, then the framework's
                                             issue-level indicator effects)
                    + structure adjustment  (tax status, insurance, coupon
                                             discount, call, CUSIP liquidity)

Every term is reported alongside the result, so a number can always be traced
back to the indicator and the page of the statement that produced it.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict

from .bondmath import (
    de_minimis_depth,
    price_to_worst,
    price_to_worst_scheduled,
    yield_from_price,
)
from .config import ModelConfig
from .costs import bid_ask, effective_spread_bp
from .curves import Curve, CurveSet
from .models import Maturity, PricePrediction


def measure_amt_penalty(maturities: list[Maturity]) -> float | None:
    """Measure the AMT penalty from the issue's own pricing, in basis points.

    When the same maturity year and coupon appear in both an AMT and a non-AMT
    series, the yield difference is the market's own AMT penalty for this
    credit, which beats any assumed constant.
    """
    by_key: dict[tuple[int, float], dict[str, list[float]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for m in maturities:
        if m.tax_status in ("AMT", "Non-AMT"):
            by_key[(m.maturity_year, round(m.coupon, 5))][m.tax_status].append(
                m.yield_at_issue
            )
    diffs: list[float] = []
    for buckets in by_key.values():
        if "AMT" in buckets and "Non-AMT" in buckets:
            amt = sum(buckets["AMT"]) / len(buckets["AMT"])
            non = sum(buckets["Non-AMT"]) / len(buckets["Non-AMT"])
            diffs.append((amt - non) * 10_000.0)
    if not diffs:
        return None
    return round(sum(diffs) / len(diffs), 1)


class Pricer:
    def __init__(
        self,
        cfg: ModelConfig,
        curves: CurveSet,
        as_of: dt.date | None,
        rating_notch: float | None,
        issue_spread_adjust_bp: float,
        amt_penalty_bp: float | None = None,
        has_make_whole: bool = False,
        dated_date: dt.date | None = None,
        call_date: dt.date | None = None,
        first_coupon_date: dt.date | None = None,
    ) -> None:
        self.cfg = cfg
        self.as_of = as_of
        self.rating_notch = rating_notch
        self.issue_spread_adjust_bp = issue_spread_adjust_bp
        self.has_make_whole = has_make_whole
        # Pricing off the real coupon schedule needs the dated date; without it
        # the model falls back to regular-period annuity math.
        self.dated_date = dated_date
        self.call_date = call_date
        self.first_coupon_date = first_coupon_date
        self.warnings: list[str] = []

        self.tax_exempt_curve, w1 = curves.pick("tax_exempt", as_of)
        self.taxable_curve, w2 = curves.pick("taxable", as_of)
        for w in (w1, w2):
            if w:
                self.warnings.append(w)

        self.amt_penalty_bp = (
            amt_penalty_bp
            if amt_penalty_bp is not None
            else cfg.p("amt_penalty_bp", 24.0)
        )
        # Calibration applied on top of the modelled credit spread. The two
        # benchmark markets are calibrated separately: a tax-exempt spread to the
        # AAA scale and a taxable spread to Treasuries are set by different
        # buyers and do not share an intercept.
        self.spread_shift_bp = 0.0
        self.taxable_shift_bp = 0.0
        self.tenor_slope_bp = cfg.p("tenor_slope_bp_per_year", 0.8)
        self.discount_bp_per_point = cfg.p("discount_risk_bp_per_point", 7.0)

    # -- components ------------------------------------------------------
    def curve_for(self, m: Maturity) -> Curve:
        return self.taxable_curve if m.is_taxable else self.tax_exempt_curve

    def base_credit_spread_bp(self, m: Maturity) -> float:
        """Rating- and tenor-driven credit spread before indicator effects."""
        cfg = self.cfg
        notch = self.rating_notch if self.rating_notch is not None else cfg.p(
            "reference_notch", 6.0
        )
        if m.is_taxable:
            base = cfg.p("taxable_spread_bp_at_A", 150.0)
            slope = cfg.p("taxable_notch_slope_bp", 20.0)
        else:
            base = cfg.p("base_spread_bp_at_A", 62.0)
            slope = cfg.p("notch_slope_bp", 12.0)
        spread = base + slope * (notch - cfg.p("reference_notch", 6.0))
        spread += self.tenor_slope_bp * (
            spread_tenor(m) - cfg.p("reference_tenor_years", 10.0)
        )
        return spread

    def structure_adjust_bp(self, m: Maturity) -> dict[str, float]:
        """Per-CUSIP adjustments, itemised so the report can show the breakdown."""
        cfg = self.cfg
        out: dict[str, float] = {}

        if m.is_amt:
            out["amt_penalty"] = self.amt_penalty_bp
        if m.is_insured:
            out["insurance"] = -cfg.p("insurance_benefit_bp", 10.0)

        # Discount coupons trade wider for two related reasons: the risk of
        # falling under the tax de minimis threshold if rates rise, and the
        # breach itself once the price is already below it.
        tenor = m.years_to_maturity or m.years_to_worst or 10.0
        if m.is_discount:
            out["discount_risk"] = (100.0 - m.price) * self.discount_bp_per_point
        depth = de_minimis_depth(m.price, tenor)
        if depth > 0:
            out["de_minimis"] = depth * cfg.p("de_minimis_bp_per_point", 6.0)

        if m.priced_to_call:
            out["call_option"] = cfg.p("call_premium_bp", 6.0)
        if m.is_taxable and self.has_make_whole:
            out["make_whole"] = -cfg.p("make_whole_discount_bp", 4.0)

        # Liquidity premium for small CUSIPs, by order of magnitude of par.
        ref = cfg.p("liquidity_reference_par", 25_000_000.0)
        if m.par > 0 and ref > 0 and m.par < ref:
            import math

            decades = math.log10(ref / m.par)
            out["liquidity"] = decades * cfg.p("liquidity_bp_per_decade", 9.0)

        return out

    def _price_at(self, m: Maturity, ytm: float, call_price: float) -> float:
        """Price *m* at *ytm*, using the real coupon schedule where possible."""
        if self.dated_date and m.maturity_date:
            call = self.call_date if (m.priced_to_call and self.call_date) else None
            price, _which = price_to_worst_scheduled(
                coupon=m.coupon,
                ytm=ytm,
                dated=self.dated_date,
                settle=self.dated_date,
                maturity_date=m.maturity_date,
                call_date=call,
                call_price=call_price,
                first_coupon=self.first_coupon_date,
            )
            return price
        price, _years = price_to_worst(
            coupon=m.coupon,
            years_to_maturity=m.years_to_maturity or 10.0,
            years_to_call=m.years_to_call if m.priced_to_call else None,
            ytm=ytm,
            call_price=call_price,
        )
        return price

    # -- prediction ------------------------------------------------------
    def predict(self, m: Maturity) -> PricePrediction:
        cfg = self.cfg
        curve = self.curve_for(m)
        # The benchmark is read at the maturity point even for a bond priced to
        # a call: the call sets the cash flows, the maturity sets the credit and
        # curve exposure the buyer is taking.
        tenor = spread_tenor(m)
        benchmark = curve.at(tenor)

        shift = self.taxable_shift_bp if m.is_taxable else self.spread_shift_bp
        credit = self.base_credit_spread_bp(m) + self.issue_spread_adjust_bp + shift
        credit = max(cfg.p("min_credit_spread_bp", 5.0), credit)
        structure = self.structure_adjust_bp(m)
        structure_total = sum(structure.values())

        predicted_yield = benchmark + (credit + structure_total) / 10_000.0

        call_price = cfg.p("call_redemption_price", 100.0)
        price = self._price_at(m, predicted_yield, call_price)

        # Cost of getting in or out, at this CUSIP's typical trade size.
        buckets = cfg.vmap("avg_trade_size")
        typical = buckets.get(m.size_bucket or "", 50_000.0)
        cost_bp = effective_spread_bp(cfg, typical, price)
        bid, ask = bid_ask(price, cost_bp)

        residual_bp = (predicted_yield - m.yield_at_issue) * 10_000.0

        components = {"benchmark_bp": round(benchmark * 10_000.0, 2),
                      "base_credit_bp": round(self.base_credit_spread_bp(m), 2),
                      "indicator_bp": round(self.issue_spread_adjust_bp, 2),
                      "calibration_bp": round(shift, 2),
                      "spread_tenor_years": round(tenor, 2),
                      "cashflow_tenor_years": round(
                          m.years_to_call if (m.priced_to_call and m.years_to_call)
                          else tenor, 2)}
        components.update({k: round(v, 2) for k, v in structure.items()})

        return PricePrediction(
            cusip=m.cusip,
            series=m.series,
            maturity_year=m.maturity_year,
            par=m.par,
            coupon=m.coupon,
            os_price=m.price,
            os_yield=m.yield_at_issue,
            benchmark_yield=round(benchmark, 6),
            credit_spread_bp=round(credit, 2),
            structure_adjust_bp=round(structure_total, 2),
            predicted_yield=round(predicted_yield, 6),
            predicted_price=round(price, 3),
            predicted_bid_price=bid,
            predicted_ask_price=ask,
            transaction_cost_bp=round(cost_bp, 1),
            residual_vs_os_bp=round(residual_bp, 1),
            years_to_worst=round(
                m.years_to_call if (m.priced_to_call and m.years_to_call) else tenor, 3
            ),
            components=components,
        )

    def predict_all(self, maturities: list[Maturity]) -> list[PricePrediction]:
        return [self.predict(m) for m in maturities]

    # -- calibration -----------------------------------------------------
    def fit_to_os(self, maturities: list[Maturity]) -> dict[str, float]:
        """Calibrate the credit spread to the statement's own reoffering yields.

        The statement reports an actual yield for every CUSIP, which makes a
        ready-made validation set. Rather than fit one opaque regression, each
        parameter is estimated from the subset of bonds that identifies it, in
        order, so every fitted number keeps its meaning:

        1. The spread level and its slope in years to maturity, from the
           tax-exempt premium and par bonds. This absorbs the level and shape
           error in an approximate benchmark curve.
        2. The discount-coupon penalty, from the tax-exempt discount bonds --
           the only bonds whose yields carry that effect.
        3. The taxable spread level, from the taxable series, which is priced
           against Treasuries rather than the municipal scale.

        The model's structure (rating, tax status, insurance, call and liquidity
        effects) is left untouched throughout.
        """
        if not maturities:
            return {}
        self.spread_shift_bp = 0.0
        self.taxable_shift_bp = 0.0
        before = self.predict_all(maturities)
        ref = self.cfg.p("reference_tenor_years", 10.0)
        fitted: dict[str, float] = {}

        exempt = [m for m in maturities if not m.is_taxable]
        non_discount = [m for m in exempt if not m.is_discount]
        discount = [m for m in exempt if m.is_discount]

        # 1. Level and slope, from the bonds with no discount effect in them.
        basis = non_discount or exempt
        if len(basis) >= 3:
            residuals = {m.cusip: p for m, p in zip(maturities, before)}
            xs = [spread_tenor(m) - ref for m in basis]
            ys = [-residuals[m.cusip].residual_vs_os_bp for m in basis]
            ws = [m.par for m in basis]
            intercept, slope_delta = _weighted_least_squares(xs, ys, ws)
            self.spread_shift_bp = round(intercept, 2)
            self.tenor_slope_bp = round(self.tenor_slope_bp + slope_delta, 4)
        elif basis:
            residuals = {m.cusip: p for m, p in zip(maturities, before)}
            self.spread_shift_bp = round(
                -sum(residuals[m.cusip].residual_vs_os_bp for m in basis) / len(basis), 2
            )
        fitted["spread_shift_bp"] = self.spread_shift_bp
        fitted["tenor_slope_bp_per_year"] = round(self.tenor_slope_bp, 4)

        # 2. Discount-coupon penalty, from the discount bonds' remaining error.
        if discount:
            mid = {m.cusip: p for m, p in zip(maturities, self.predict_all(maturities))}
            par = sum(m.par for m in discount) or 1.0
            mean_resid = sum(
                mid[m.cusip].residual_vs_os_bp * m.par for m in discount
            ) / par
            mean_depth = sum((100.0 - m.price) * m.par for m in discount) / par
            if mean_depth > 0.1:
                self.discount_bp_per_point = round(
                    max(0.0, self.discount_bp_per_point - mean_resid / mean_depth), 3
                )
        fitted["discount_risk_bp_per_point"] = round(self.discount_bp_per_point, 3)

        # 3. Taxable level, fitted last so it sees the final tenor slope.
        taxable = [m for m in maturities if m.is_taxable]
        if taxable:
            late = {m.cusip: p for m, p in zip(maturities, self.predict_all(maturities))}
            par = sum(m.par for m in taxable) or 1.0
            self.taxable_shift_bp = round(
                -sum(late[m.cusip].residual_vs_os_bp * m.par for m in taxable) / par, 2
            )
        fitted["taxable_shift_bp"] = self.taxable_shift_bp

        after = self.predict_all(maturities)
        fitted.update(
            {
                "mae_bp_before": _mae(before),
                "mae_bp_after": _mae(after),
                "rmse_bp_after": _rmse(after),
                "max_abs_bp_after": round(max(abs(p.residual_vs_os_bp) for p in after), 1),
                "n_cusips": len(after),
            }
        )
        return fitted


def spread_tenor(m: Maturity) -> float:
    """The tenor the credit spread is quoted against: years to final maturity.

    A premium bond priced to an earlier call still exposes the holder to the
    credit until maturity if it is not called, and the market quotes it off the
    maturity point of the scale, so that is the tenor used for the benchmark and
    for the tenor slope. The call date only shortens the cash flows.
    """
    return m.years_to_maturity or m.years_to_worst or 10.0


def _weighted_least_squares(
    xs: list[float], ys: list[float], ws: list[float]
) -> tuple[float, float]:
    """Par-weighted fit of ``y = a + b x``; returns (a, b)."""
    sw = sum(ws)
    if sw <= 0:
        return 0.0, 0.0
    mx = sum(w * x for w, x in zip(ws, xs)) / sw
    my = sum(w * y for w, y in zip(ws, ys)) / sw
    sxx = sum(w * (x - mx) ** 2 for w, x in zip(ws, xs))
    sxy = sum(w * (x - mx) * (y - my) for w, x, y in zip(ws, xs, ys))
    b = sxy / sxx if sxx > 1e-9 else 0.0
    return my - b * mx, b


def _mae(predictions: list[PricePrediction]) -> float:
    return round(sum(abs(p.residual_vs_os_bp) for p in predictions) / len(predictions), 2)


def _rmse(predictions: list[PricePrediction]) -> float:
    return round(
        (sum(p.residual_vs_os_bp ** 2 for p in predictions) / len(predictions)) ** 0.5, 2
    )


def implied_spread_to_benchmark(m: Maturity, curve: Curve) -> float:
    """The statement's own spread to the benchmark, in basis points."""
    return round((m.yield_at_issue - curve.at(spread_tenor(m))) * 10_000.0, 1)


def reprice_at_yield(m: Maturity, ytm: float, call_price: float = 100.0) -> float:
    price, _ = price_to_worst(
        m.coupon, m.years_to_maturity or 10.0,
        m.years_to_call if m.priced_to_call else None, ytm, call_price,
    )
    return round(price, 3)


def os_implied_yield_check(m: Maturity) -> float:
    """Recompute the yield from the statement's price, as a parser sanity check."""
    years = m.years_to_call if (m.priced_to_call and m.years_to_call) else (
        m.years_to_maturity or 10.0
    )
    return round(yield_from_price(m.coupon, years, m.price), 6)
