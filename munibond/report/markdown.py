"""Markdown report, suitable for a repository artefact or a PR comment."""

from __future__ import annotations

from ..models import UNKNOWN, AnalysisResult
from ..scoring import total_spread_adjustment
from .common import (
    SYMBOLS,
    WORDS,
    compact_money,
    disclaimer_lines,
    money,
    pct,
    signed_bp,
    volume_totals,
)


def render_markdown(result: AnalysisResult) -> str:
    s = result.summary
    cal = result.calibration
    out: list[str] = []
    w = out.append

    w("# Muni Bond Tool - Official Statement Analysis")
    w("")
    title = s.obligor or s.issuer or "Municipal bond issue"
    w(f"**{title}**")
    w("")
    w("| | |")
    w("|---|---|")
    w(f"| Source | `{result.source_path}` ({result.n_pages} pages) |")
    if s.issuer:
        w(f"| Issuer | {s.issuer} |")
    if s.sector:
        w(f"| Sector | {s.sector} |")
    w(f"| Par amount | {money(s.total_par)} |")
    w(f"| Structure | {s.n_series} series, {s.n_cusips} CUSIPs |")
    w(f"| Official statement date | {s.os_date or 'n/a'} |")
    w(f"| Delivery date | {s.delivery_date or 'n/a'} |")
    if cal.get("rating_label"):
        w(f"| Underlying rating | {cal['rating_label']} |")
    w(f"| Framework coverage | {s.indicators_found} of {s.indicators_total} indicators found |")
    w("")

    w("## Verdict")
    w("")
    w("| Dimension | Composite score | Reading |")
    w("|---|---:|---|")
    w(f"| Price / yield | {s.composite_price_score:+.2f} | {s.price_verdict} |")
    w(f"| Trade volume | {s.composite_volume_score:+.2f} | {s.volume_verdict} |")
    w("")
    w("Scores run from -2 (clearly adverse) to +2 (clearly supportive) and are the mean "
      "of the indicators the document actually answered.")
    w("")

    if result.situation is not None:
        from .situation_html import render_markdown as render_situation

        w(render_situation(result.situation))
        w("")

    w("## Indicator scorecard")
    w("")
    w("Whether each data point in the framework reads as more positive or more negative "
      "for this filing, with the value found and the page it came from.")
    w("")
    w("| # | Category | Indicator | Price | Volume | Spread effect | Value found in the filing | Page |")
    w("|---:|---|---|:--:|:--:|---:|---|---:|")
    for sc in result.scores:
        page = sc.evidence[0].page if sc.evidence else ""
        bp = f"{sc.price_bp_effect:+.1f} bp" if sc.price_bp_effect else ""
        value = sc.display_value.replace("|", "\\|")
        w(
            f"| {sc.n} | {sc.category} | {sc.name} | "
            f"{SYMBOLS[sc.price_direction]} {WORDS[sc.price_direction]} | "
            f"{SYMBOLS[sc.volume_direction]} {WORDS[sc.volume_direction]} | {bp} | "
            f"{value} | {page} |"
        )
    w("")
    w(f"Issue-level indicator effect on the credit spread: "
      f"**{signed_bp(total_spread_adjustment(result.scores))} bp**. "
      f"Issue-level effect on expected trade count: "
      f"**x{cal.get('issue_volume_multiplier', 1.0):.3f}**.")
    w("")
    w("Tax status, insurance, coupon, call features and CUSIP size are scored at issue "
      "level for direction but applied per CUSIP in the price model, so their effect "
      "appears in the structure adjustment rather than in the issue spread.")
    w("")

    w("### Rationale behind each verdict")
    w("")
    for sc in result.scores:
        if sc.price_direction == UNKNOWN and sc.volume_direction == UNKNOWN:
            continue
        w(f"**{sc.n}. {sc.name}** - {sc.display_value}")
        w("")
        w(f"- Hypothesis: {sc.hypothesis}")
        w(f"- Price ({WORDS[sc.price_direction]}): {sc.price_rationale}")
        w(f"- Volume ({WORDS[sc.volume_direction]}): {sc.volume_rationale}")
        if sc.evidence:
            w(f"- Evidence, PDF p.{sc.evidence[0].page}: \"{sc.evidence[0].quote}\"")
        w("")

    w("## Price prediction")
    w("")
    fit = cal.get("fit") or {}
    w(f"Benchmarks: {cal.get('tax_exempt_curve')} (tax-exempt) and "
      f"{cal.get('taxable_curve')} (taxable).")
    if cal.get("amt_penalty_bp_measured") is not None:
        w("")
        w(f"AMT penalty of **{cal['amt_penalty_bp_measured']:.1f} bp** measured from this "
          f"issue's own pricing, by comparing matching maturities across the AMT and "
          f"non-AMT series.")
    if fit:
        w("")
        w("Calibrated against the statement's own reoffering yields:")
        w("")
        w("| Fitted parameter | Value |")
        w("|---|---:|")
        w(f"| Spread level shift | {fit.get('spread_shift_bp'):+.2f} bp |")
        w(f"| Tenor slope | {fit.get('tenor_slope_bp_per_year'):.2f} bp per year |")
        w(f"| Discount-coupon penalty | {fit.get('discount_risk_bp_per_point'):.2f} bp per point |")
        w(f"| Taxable level shift | {fit.get('taxable_shift_bp'):+.2f} bp |")
        w(f"| Mean absolute error | {fit.get('mae_bp_after')} bp (from {fit.get('mae_bp_before')} bp) |")
        w(f"| RMSE | {fit.get('rmse_bp_after')} bp |")
        w(f"| Worst CUSIP | {fit.get('max_abs_bp_after')} bp |")
        w(f"| CUSIPs | {fit.get('n_cusips')} |")
    w("")
    w("| CUSIP | Series | Maturity | Coupon | Par | OS price | Fair price | Bid | Ask | "
      "Fair yield | Cost (bp) | Residual |")
    w("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for p in result.prices:
        w(
            f"| {p.cusip} | {p.series} | {p.maturity_year} | {p.coupon * 100:.3f}% | "
            f"{compact_money(p.par)} | {p.os_price:.3f} | {p.predicted_price:.3f} | "
            f"{p.predicted_bid_price:.3f} | {p.predicted_ask_price:.3f} | "
            f"{pct(p.predicted_yield, 3)} | {p.transaction_cost_bp:.0f} | "
            f"{p.residual_vs_os_bp:+.1f} bp |"
        )
    w("")

    w("## Trade volume prediction")
    w("")
    totals = volume_totals(result)
    if totals:
        w("| Issue total | First year | Steady year |")
        w("|---|---:|---:|")
        w(f"| Trades | {totals['expected_trades_year1']:,.0f} | "
          f"{totals['expected_trades_steady']:,.0f} |")
        w(f"| Par traded | {compact_money(totals['expected_par_volume_year1'])} | "
          f"{compact_money(totals['expected_par_volume_steady'])} |")
        w(f"| Turnover | {totals['turnover_year1'] * 100:.0f}% | "
          f"{totals['turnover_steady'] * 100:.0f}% |")
        w("")
        w(f"Par-weighted odd-lot share: {totals['par_weighted_odd_lot_share'] * 100:.0f}%.")
        w("")
    w("| CUSIP | Series | Maturity | Par | Trades/yr | Year 1 | Par traded/yr | Turnover | "
      "Odd lot | Avg trade | Liquidity |")
    w("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    for v in result.volumes:
        w(
            f"| {v.cusip} | {v.series} | {v.maturity_year} | {compact_money(v.par)} | "
            f"{v.expected_trades_steady:.1f} | {v.expected_trades_year1:.0f} | "
            f"{compact_money(v.expected_par_volume_steady)} | {v.turnover_steady * 100:.0f}% | "
            f"{v.odd_lot_share * 100:.0f}% | {compact_money(v.avg_trade_size)} | "
            f"{v.liquidity_tier} |"
        )
    w("")

    missing = [sc for sc in result.scores
               if sc.price_direction == UNKNOWN and sc.volume_direction == UNKNOWN]
    if missing:
        w("## Not found in this document")
        w("")
        for sc in missing:
            w(f"- **{sc.name}**" + (f" - {sc.note}" if sc.note else ""))
        w("")

    if result.warnings:
        w("## Warnings")
        w("")
        for warn in result.warnings:
            w(f"- {warn}")
        w("")

    w("---")
    w("")
    for line in disclaimer_lines():
        w(line)
    return "\n".join(out)
