"""CSV exports, one file per table, for spreadsheet work."""

from __future__ import annotations

import csv
import os

from ..models import AnalysisResult
from .common import WORDS


def write_csvs(result: AnalysisResult, out_dir: str, prefix: str = "") -> list[str]:
    os.makedirs(out_dir, exist_ok=True)
    written: list[str] = []

    written.append(
        _write(
            os.path.join(out_dir, f"{prefix}indicators.csv"),
            [
                "n", "indicator_id", "category", "name", "found", "value_in_filing",
                "price_direction", "price_verdict", "price_score", "price_bp_effect",
                "volume_direction", "volume_verdict", "volume_score", "volume_multiplier",
                "hypothesis", "price_rationale", "volume_rationale",
                "evidence_page", "evidence_quote", "note",
            ],
            [
                [
                    sc.n, sc.indicator_id, sc.category, sc.name, sc.found, sc.display_value,
                    sc.price_direction, WORDS[sc.price_direction], sc.price_score,
                    sc.price_bp_effect,
                    sc.volume_direction, WORDS[sc.volume_direction], sc.volume_score,
                    sc.volume_multiplier,
                    sc.hypothesis, sc.price_rationale, sc.volume_rationale,
                    sc.evidence[0].page if sc.evidence else "",
                    sc.evidence[0].quote if sc.evidence else "",
                    sc.note or "",
                ]
                for sc in result.scores
            ],
        )
    )

    by_cusip = {v.cusip: v for v in result.volumes}
    mats = {m.cusip: m for m in result.maturities}
    written.append(
        _write(
            os.path.join(out_dir, f"{prefix}predictions.csv"),
            [
                "cusip", "series", "tax_status", "maturity_year", "kind", "par", "coupon",
                "os_price", "os_yield", "priced_to_call", "insurer",
                "years_to_maturity", "years_to_worst", "size_bucket",
                "benchmark_yield", "credit_spread_bp", "structure_adjust_bp",
                "predicted_yield", "predicted_price", "predicted_bid", "predicted_ask",
                "transaction_cost_bp", "residual_vs_os_bp",
                "expected_trades_steady", "expected_trades_year1",
                "expected_par_volume_steady", "expected_par_volume_year1",
                "turnover_steady", "odd_lot_share", "avg_trade_size", "liquidity_tier",
            ],
            [
                [
                    p.cusip, p.series,
                    mats[p.cusip].tax_status if p.cusip in mats else "",
                    p.maturity_year,
                    mats[p.cusip].kind if p.cusip in mats else "",
                    p.par, p.coupon, p.os_price, p.os_yield,
                    mats[p.cusip].priced_to_call if p.cusip in mats else "",
                    (mats[p.cusip].insurer or "") if p.cusip in mats else "",
                    round(mats[p.cusip].years_to_maturity or 0, 3) if p.cusip in mats else "",
                    p.years_to_worst,
                    (mats[p.cusip].size_bucket or "") if p.cusip in mats else "",
                    p.benchmark_yield, p.credit_spread_bp, p.structure_adjust_bp,
                    p.predicted_yield, p.predicted_price,
                    p.predicted_bid_price, p.predicted_ask_price,
                    p.transaction_cost_bp, p.residual_vs_os_bp,
                    v.expected_trades_steady, v.expected_trades_year1,
                    v.expected_par_volume_steady, v.expected_par_volume_year1,
                    v.turnover_steady, v.odd_lot_share, v.avg_trade_size, v.liquidity_tier,
                ]
                for p in result.prices
                for v in [by_cusip.get(p.cusip)]
                if v is not None
            ],
        )
    )
    return written


def _write(path: str, header: list[str], rows: list[list]) -> str:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)
    return path
