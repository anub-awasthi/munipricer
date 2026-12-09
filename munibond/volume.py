"""Predict secondary-market trading activity for each CUSIP.

Trade frequency in the municipal market is driven mostly by how big a CUSIP is:
a $400M term bond is held by many institutions and quoted by many dealers, while
a $655,000 serial maturity may change hands a handful of times a year. The model
is a log-linear size relationship with multipliers for the characteristics the
framework flags as affecting turnover -- tax status, insurance, coupon, call
features and term-bond structure -- scaled by the issue-level volume score.

Levels are order-of-magnitude estimates. The shape (what trades more than what,
and by roughly how much) is the part to rely on; recalibrate the intercept
against EMMA trade history before treating a count as a forecast.
"""

from __future__ import annotations

import math

from .config import ModelConfig
from .costs import effective_spread_bp
from .models import Maturity, VolumePrediction

LIQUIDITY_TIERS = (
    (250.0, "very liquid - institutional block market"),
    (60.0, "liquid - regular two-way flow"),
    (15.0, "moderate - periodic trading"),
    (4.0, "thin - occasional odd-lot trades"),
    (0.0, "very thin - may go months without a trade"),
)


def liquidity_tier(trades_per_year: float) -> str:
    for cutoff, label in LIQUIDITY_TIERS:
        if trades_per_year >= cutoff:
            return label
    return LIQUIDITY_TIERS[-1][1]


class VolumeModel:
    def __init__(self, cfg: ModelConfig, issue_multiplier: float = 1.0) -> None:
        self.cfg = cfg
        self.issue_multiplier = issue_multiplier

    def base_trades(self, par: float) -> float:
        """Expected trades per year from CUSIP size alone."""
        if par <= 0:
            return 0.0
        cfg = self.cfg
        log_trades = cfg.v("log_par_intercept", -4.198) + cfg.v(
            "log_par_slope", 0.80
        ) * math.log10(par)
        return max(0.0, 10.0 ** log_trades)

    def multipliers(self, m: Maturity) -> dict[str, float]:
        cfg = self.cfg
        out: dict[str, float] = {}
        tax = cfg.vmap("tax_status_multiple").get(m.tax_status)
        if tax:
            out["tax_status"] = tax
        if m.is_insured:
            out["insured"] = cfg.v("insured_multiple", 1.10)
        if m.is_discount:
            out["discount_coupon"] = cfg.v("discount_multiple", 0.85)
        if m.priced_to_call:
            out["priced_to_call"] = cfg.v("priced_to_call_multiple", 1.10)
        if m.kind == "Term":
            out["term_bond"] = cfg.v("term_bond_multiple", 1.15)
        if self.issue_multiplier != 1.0:
            out["issue_indicators"] = self.issue_multiplier
        return out

    def avg_trade_size(self, m: Maturity) -> float:
        cfg = self.cfg
        size = cfg.vmap("avg_trade_size").get(m.size_bucket or "", 50_000.0)
        if m.is_taxable:
            # Taxable municipals are bought by insurers and pension funds, which
            # deal in larger clips than the tax-exempt retail market.
            size *= cfg.v("taxable_trade_size_multiple", 2.0)
        return size

    def predict(self, m: Maturity) -> VolumePrediction:
        cfg = self.cfg
        base = self.base_trades(m.par)
        mults = self.multipliers(m)
        steady = base
        for value in mults.values():
            steady *= value

        # Issuance seasons: the first year after a deal prices carries far more
        # trading than the steady state as bonds settle into final hands.
        year1 = steady * cfg.v("first_year_multiple", 2.5)

        size = self.avg_trade_size(m)
        odd_lot = cfg.vmap("odd_lot_share").get(m.size_bucket or "", 0.6)

        par_year1 = year1 * size
        par_steady = steady * size

        components = {"base_from_size": round(base, 2), "avg_trade_size": size,
                      "odd_lot_share": odd_lot}
        components.update({f"x_{k}": round(v, 3) for k, v in mults.items()})
        components["est_transaction_cost_bp"] = round(
            effective_spread_bp(cfg, size, m.price), 1
        )

        return VolumePrediction(
            cusip=m.cusip,
            series=m.series,
            maturity_year=m.maturity_year,
            par=m.par,
            expected_trades_year1=round(year1, 1),
            expected_trades_steady=round(steady, 1),
            expected_par_volume_year1=round(par_year1, 0),
            expected_par_volume_steady=round(par_steady, 0),
            turnover_year1=round(par_year1 / m.par, 4) if m.par else 0.0,
            turnover_steady=round(par_steady / m.par, 4) if m.par else 0.0,
            odd_lot_share=odd_lot,
            avg_trade_size=size,
            liquidity_tier=liquidity_tier(steady),
            components=components,
        )

    def predict_all(self, maturities: list[Maturity]) -> list[VolumePrediction]:
        return [self.predict(m) for m in maturities]


def issue_totals(predictions: list[VolumePrediction]) -> dict[str, float]:
    """Roll the per-CUSIP predictions up to the issue."""
    if not predictions:
        return {}
    par = sum(p.par for p in predictions) or 1.0
    return {
        "expected_trades_year1": round(sum(p.expected_trades_year1 for p in predictions), 0),
        "expected_trades_steady": round(sum(p.expected_trades_steady for p in predictions), 0),
        "expected_par_volume_year1": round(
            sum(p.expected_par_volume_year1 for p in predictions), 0
        ),
        "expected_par_volume_steady": round(
            sum(p.expected_par_volume_steady for p in predictions), 0
        ),
        "turnover_year1": round(
            sum(p.expected_par_volume_year1 for p in predictions) / par, 4
        ),
        "turnover_steady": round(
            sum(p.expected_par_volume_steady for p in predictions) / par, 4
        ),
        "par_weighted_odd_lot_share": round(
            sum(p.odd_lot_share * p.par for p in predictions) / par, 4
        ),
    }
