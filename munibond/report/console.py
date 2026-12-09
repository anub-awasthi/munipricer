"""Human-readable terminal report."""

from __future__ import annotations

from ..models import UNKNOWN, AnalysisResult
from ..scoring import total_spread_adjustment
from .common import (
    SYMBOLS,
    compact_money,
    disclaimer_lines,
    money,
    pct,
    score_bar,
    signed_bp,
    volume_totals,
)

RULE = "=" * 100
THIN = "-" * 100


def _cell(direction: str, score: float) -> str:
    """Direction symbol plus the score, e.g. "\u25b2 +2.0"."""
    from ..models import UNKNOWN as _UNKNOWN

    if direction == _UNKNOWN:
        return f"{SYMBOLS[direction]}  n/a"
    return f"{SYMBOLS[direction]} {score:+.1f}"


def render_console(result: AnalysisResult, show_evidence: bool = False,
                   max_cusips: int = 0) -> str:
    out: list[str] = []
    w = out.append
    s = result.summary

    w(RULE)
    w("MUNI BOND TOOL - OFFICIAL STATEMENT ANALYSIS")
    w(RULE)
    w(f"Source           : {result.source_path} ({result.n_pages} pages)")
    if s.issuer:
        w(f"Issuer           : {s.issuer}")
    if s.obligor:
        w(f"Obligor / system : {s.obligor}" + (f"  [sector: {s.sector}]" if s.sector else ""))
    w(f"Par amount       : {money(s.total_par)} across {s.n_series} series, {s.n_cusips} CUSIPs")
    w(f"Dates            : OS {s.os_date or 'n/a'}, delivery {s.delivery_date or 'n/a'}")
    rating = result.calibration.get("rating_label")
    if rating:
        w(f"Underlying rating: {rating} (notch {result.calibration.get('rating_notch'):.2f})")

    w("")
    w("VERDICT")
    w(THIN)
    w(f"  Price / yield   {score_bar(s.composite_price_score)}  "
      f"{s.composite_price_score:+.2f}  {s.price_verdict}")
    w(f"  Trade volume    {score_bar(s.composite_volume_score)}  "
      f"{s.composite_volume_score:+.2f}  {s.volume_verdict}")
    w(f"  Framework coverage: {s.indicators_found} of {s.indicators_total} indicators "
      f"found in the document")

    w("")
    w("INDICATOR SCORECARD  (\u25b2 more positive   \u25bc more negative   "
      "\u25cf neutral   \u2014 not found)")
    w(THIN)
    w(f"  {'#':>2}  {'INDICATOR':<34} {'PRICE':^7} {'VOL':^7}  {'bp':>7}  VALUE FOUND IN FILING")
    current_category = None
    for sc in result.scores:
        if sc.category != current_category:
            current_category = sc.category
            w(f"  {current_category.upper()}")
        price_cell = _cell(sc.price_direction, sc.price_score)
        vol_cell = _cell(sc.volume_direction, sc.volume_score)
        bp = signed_bp(sc.price_bp_effect) if sc.price_bp_effect else "  -  "
        value = sc.display_value if len(sc.display_value) <= 46 else sc.display_value[:43] + "..."
        w(f"  {sc.n:>2}  {sc.name[:34]:<34} {price_cell:^7} {vol_cell:^7}  {bp:>7}  {value}")
        if show_evidence and sc.evidence:
            for ev in sc.evidence[:1]:
                w(f"      p.{ev.page}: {ev.quote[:150]}")

    w("")
    w(f"  Issue-level indicator effect on the credit spread: "
      f"{signed_bp(total_spread_adjustment(result.scores))} bp")
    w(f"  Issue-level indicator effect on trade count      : "
      f"x{result.calibration.get('issue_volume_multiplier', 1.0):.3f}")

    w("")
    w("PRICE MODEL")
    w(THIN)
    cal = result.calibration
    w(f"  Benchmarks      : {cal.get('tax_exempt_curve')} / {cal.get('taxable_curve')}")
    amt = cal.get("amt_penalty_bp_measured")
    if amt is not None:
        w(f"  AMT penalty     : {amt:.1f} bp, measured from this issue's own pricing")
    fit = cal.get("fit") or {}
    if fit:
        w("  Calibrated to the statement's reoffering yields:")
        w(f"    spread level {fit.get('spread_shift_bp'):+.2f} bp, "
          f"tenor slope {fit.get('tenor_slope_bp_per_year'):.2f} bp/yr, "
          f"discount penalty {fit.get('discount_risk_bp_per_point'):.2f} bp/pt, "
          f"taxable level {fit.get('taxable_shift_bp'):+.2f} bp")
        w(f"    fit quality: mean abs error {fit.get('mae_bp_after')} bp "
          f"(was {fit.get('mae_bp_before')} bp), RMSE {fit.get('rmse_bp_after')} bp, "
          f"worst {fit.get('max_abs_bp_after')} bp over {fit.get('n_cusips')} CUSIPs")

    rows = list(zip(result.prices, result.volumes))
    if max_cusips:
        rows = rows[:max_cusips]
    if rows:
        w("")
        w(f"  {'CUSIP':<10} {'SER':<6} {'MAT':>5} {'COUPON':>7} {'PAR':>8} "
          f"{'OS PX':>8} {'FAIR PX':>8} {'BID':>8} {'ASK':>8} {'FAIR Y':>7} {'RESID':>7}")
        for p, _v in rows:
            w(f"  {p.cusip:<10} {p.series:<6} {p.maturity_year:>5} "
              f"{p.coupon * 100:>6.3f}% {compact_money(p.par):>8} "
              f"{p.os_price:>8.3f} {p.predicted_price:>8.3f} "
              f"{p.predicted_bid_price:>8.3f} {p.predicted_ask_price:>8.3f} "
              f"{pct(p.predicted_yield, 3):>7} {p.residual_vs_os_bp:>+6.1f}")

    w("")
    w("TRADE VOLUME MODEL  (expected secondary-market activity)")
    w(THIN)
    totals = volume_totals(result)
    if totals:
        w(f"  Issue total, first year : {totals['expected_trades_year1']:,.0f} trades, "
          f"{compact_money(totals['expected_par_volume_year1'])} par "
          f"({totals['turnover_year1'] * 100:.0f}% turnover)")
        w(f"  Issue total, steady year: {totals['expected_trades_steady']:,.0f} trades, "
          f"{compact_money(totals['expected_par_volume_steady'])} par "
          f"({totals['turnover_steady'] * 100:.0f}% turnover)")
        w(f"  Par-weighted odd-lot share: {totals['par_weighted_odd_lot_share'] * 100:.0f}%")
    if rows:
        w("")
        w(f"  {'CUSIP':<10} {'SER':<6} {'MAT':>5} {'PAR':>8} {'TRADES/YR':>10} "
          f"{'YEAR 1':>8} {'PAR VOL/YR':>11} {'TURN':>6} {'ODD LOT':>8}  LIQUIDITY")
        for _p, v in rows:
            w(f"  {v.cusip:<10} {v.series:<6} {v.maturity_year:>5} "
              f"{compact_money(v.par):>8} {v.expected_trades_steady:>10.1f} "
              f"{v.expected_trades_year1:>8.0f} "
              f"{compact_money(v.expected_par_volume_steady):>11} "
              f"{v.turnover_steady * 100:>5.0f}% {v.odd_lot_share * 100:>7.0f}%  "
              f"{v.liquidity_tier}")

    if result.situation is not None:
        from .situation import render_console as render_situation

        w("")
        w(render_situation(result.situation))

    if result.trades is not None:
        w("")
        w(_trades_section(result))

    missing = [sc for sc in result.scores if sc.price_direction == UNKNOWN
               and sc.volume_direction == UNKNOWN]
    if missing:
        w("")
        w("NOT FOUND IN THIS DOCUMENT")
        w(THIN)
        for sc in missing:
            w(f"  {sc.n:>2}  {sc.name}" + (f" - {sc.note}" if sc.note else ""))

    if result.warnings:
        w("")
        w("WARNINGS")
        w(THIN)
        for warn in result.warnings:
            w(f"  ! {warn}")

    w("")
    w(RULE)
    for line in disclaimer_lines():
        w(line)
    w(RULE)
    return "\n".join(out)


def _trades_section(result) -> str:
    """Realised trading from an executed-trade extract, against the model."""
    tm = result.trades
    cal = tm.calibration
    out: list[str] = []
    w = out.append
    w("EXECUTED TRADES  (from " + (tm.source or "the supplied trade file") + ")")
    w(THIN)
    if cal:
        w(f"  Sample          : {cal.n_trades:,} trades in {cal.n_cusips:,} CUSIPs, "
          f"{cal.window_start} to {cal.window_end} ({cal.window_days} days)")
        w(f"  Trade size      : median {compact_money(cal.median_trade_size)}, "
          f"mean {compact_money(cal.mean_trade_size)}")
        w(f"  Odd lots        : {cal.odd_lot_trade_share:.1%} of trades but only "
          f"{cal.odd_lot_par_share:.2%} of par")
        if cal.seasoning_shares:
            w("  Seasoning       : of a new issue's first 90 days of trading, "
              + ", ".join(f"{v:.0%} {k}" for k, v in cal.seasoning_shares.items()
                          if k != "after the first year"))

    if tm.matched:
        acc = tm.accuracy()
        w("")
        w(f"  Matched {tm.n_matched} of {tm.n_matched + len(tm.unmatched_cusips)} "
          f"CUSIPs in this statement.")
        if acc.get("median_trade_count_ratio") is not None:
            w(f"  Trade count     : median actual/predicted "
              f"{acc['median_trade_count_ratio']:.2f}x, "
              f"{acc.get('within_2x', 0):.0%} within a factor of two")
        if acc.get("median_abs_price_error") is not None:
            w(f"  Price           : median absolute error "
              f"{acc['median_abs_price_error']:.3f} points")
        if acc.get("median_abs_yield_error_bp") is not None:
            w(f"  Yield           : median absolute error "
              f"{acc['median_abs_yield_error_bp']:.1f} bp")
        w("")
        w(f"  {'CUSIP':<10} {'MAT':>5} {'PRED/YR':>8} {'ACTUAL/YR':>10} {'RATIO':>6} "
          f"{'TRADED PX':>10} {'PRED PX':>8} {'ERR':>7}")
        for m in tm.matched:
            ratio = f"{m.trade_count_ratio:.2f}" if m.trade_count_ratio else "   -"
            px = f"{m.actual_median_price:.3f}" if m.actual_median_price else "     -"
            err = f"{m.price_error:+.3f}" if m.price_error is not None else "     -"
            w(f"  {m.cusip:<10} {m.maturity_year:>5} {m.predicted_trades_year:>8.1f} "
              f"{m.actual_trades_annualised:>10.1f} {ratio:>6} {px:>10} "
              f"{m.predicted_price:>8.3f} {err:>7}")
    else:
        w("")
        w("  No CUSIP from this statement appears in the trade file, so there is no")
        w("  realised-versus-predicted comparison. The file is still used as a market")
        w("  sample to calibrate the volume model.")

    if cal and cal.caveats:
        w("")
        w("  What this sample can and cannot support:")
        for caveat in cal.caveats:
            w(_wrap(caveat, "    - "))
    return "\n".join(out)


def _wrap(text: str, prefix: str, width: int = 96) -> str:
    import textwrap

    return textwrap.fill(
        text, width=width, initial_indent=prefix,
        subsequent_indent=" " * len(prefix),
    )
