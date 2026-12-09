"""Render the per-CUSIP output for whichever situation the run fell into."""

from __future__ import annotations

import textwrap

from ..situations import (
    SITUATION_BOTH,
    SITUATION_CUSIP_ONLY,
    SITUATION_STATEMENT_ONLY,
    CusipView,
    SituationResult,
)
from .common import compact_money, money, pct

THIN = "-" * 100


def _wrap(text: str, prefix: str = "    ", width: int = 98) -> str:
    return textwrap.fill(
        text, width=width, initial_indent=prefix, subsequent_indent=prefix
    )


def _sparkline(values: list[float], width: int = 48) -> str:
    """A text sketch of a path, so the terminal report shows the shape too."""
    blocks = "▁▂▃▄▅▆▇█"
    if not values:
        return ""
    step = max(1, len(values) // width)
    sampled = values[::step][:width]
    lo, hi = min(sampled), max(sampled)
    if hi - lo < 1e-9:
        return blocks[len(blocks) // 2] * len(sampled)
    return "".join(
        blocks[min(len(blocks) - 1, int((v - lo) / (hi - lo) * (len(blocks) - 1)))]
        for v in sampled
    )


def render_console(result: SituationResult) -> str:
    out: list[str] = []
    w = out.append

    heading = {
        SITUATION_BOTH: "CUSIP VIEW  (statement and CUSIPs supplied)",
        SITUATION_CUSIP_ONLY: "CUSIP VIEW  (CUSIPs only, no statement supplied)",
        SITUATION_STATEMENT_ONLY: "ISSUE TABLE  (statement only)",
    }[result.situation]
    w(heading)
    w(THIN)
    if result.as_of:
        w(f"  Valued as at {result.as_of}")

    if result.news is not None:
        w(_news_block(result))

    if result.situation == SITUATION_STATEMENT_ONLY:
        w(_table(result))
    else:
        for view in result.views:
            w("")
            w(_view_block(view, result.situation))

    if result.notes:
        w("")
        for note in result.notes:
            w(_wrap(note, "  ! "))
    return "\n".join(out)


def _news_block(result: SituationResult) -> str:
    news = result.news
    out: list[str] = [""]
    w = out.append
    if news is None or (not news.found and not news.errors):
        w(f"  News: {news.note if news else 'not searched'}")
        return "\n".join(out)
    w(f"  News search: {len(news.items)} headlines, "
      f"{sum(1 for i in news.items if i.matched)} scored  "
      f"(searched {news.searched_at:%Y-%m-%d %H:%M})"
      if news.searched_at else f"  News: {news.note}")
    if news.found:
        w(f"    price signal {news.price_signal:+.2f} -> "
          f"{news.price_spread_bp:+.1f} bp on the spread; "
          f"volume x{news.volume_multiplier:.2f}")
        for item in news.top(5):
            date = item.published.isoformat() if item.published else "          "
            w(f"    {date}  p{item.price_score:+.2f} v{item.volume_score:+.2f}  "
              f"{item.title[:62]}")
            w(f"                {', '.join(item.matched)} - {item.source[:40]}")
            if item.url:
                w(f"                {item.url[:92]}")
    for err in news.errors:
        w(f"    ! {err}")
    return "\n".join(out)


def _view_block(view: CusipView, situation: str) -> str:
    out: list[str] = []
    w = out.append
    title = f"  {view.cusip}"
    if view.series and view.maturity_year:
        title += (f"   {view.series} {view.maturity_year} "
                  f"{(view.coupon or 0) * 100:.3f}%  par {compact_money(view.par)}")
    w(title)
    w("  " + "-" * 96)

    # 1. Reasonable price.
    if view.reasonable_price is not None:
        w(f"    Reasonable price   {view.reasonable_price:.3f}"
          + (f"   (yield {pct(view.reasonable_yield, 3)})"
             if view.reasonable_yield else ""))
        if view.reasonable_basis:
            w(_wrap(f"basis: {view.reasonable_basis}", "      "))
    else:
        w("    Reasonable price   not computable")
        if view.reasonable_basis:
            w(_wrap(view.reasonable_basis, "      "))

    # 2. Last reported trade.
    lt = view.last_trade
    if lt and lt.available:
        w(f"    Last traded price  {lt.price:.3f} on {lt.trade_date}"
          + (f"  (yield {pct(lt.yield_, 3)})" if lt.yield_ else "")
          + (f"  par {compact_money(lt.par)}" if lt.par else ""))
        w(f"      source: {lt.source}"
          + (f"; {lt.n_trades_in_window} trades in the extract"
             if lt.n_trades_in_window else ""))
        if lt.source_url:
            w(f"      verify at {lt.source_url}")
    else:
        w("    Last traded price  not available")
        w(_wrap(lt.source if lt else "no price source", "      "))
        if lt and lt.source_url:
            w(f"      check by hand at {lt.source_url}")

    # 3. Buy signal.
    if view.buy:
        w(f"    Signal             {view.buy.verdict.upper()}")
        w(_wrap(view.buy.reasoning, "      "))

    # 4. Trajectories.
    traj = view.trajectory
    if traj and traj.prices:
        w("")
        w(f"    Price trajectory to redemption ({len(traj.prices)} quarters, "
          f"indexed to 100 at {traj.prices[0].quarter})")
        w(f"      {_sparkline([p.index for p in traj.prices])}")
        w(f"      {traj.prices[0].quarter}"
          + " " * max(0, 44 - len(traj.prices[0].quarter))
          + traj.prices[-1].quarter)
        w(_wrap(traj.shape(), "      "))
        for driver in traj.drivers:
            w(_wrap("- " + driver, "      "))
        marks = _milestones(traj)
        w("      " + "  ".join(marks))
    if traj and traj.volumes:
        w("")
        w(f"    Trade volume trajectory ({len(traj.volumes)} quarters, "
          f"indexed to 100 at {traj.volumes[0].quarter})")
        w(f"      {_sparkline([v.index for v in traj.volumes])}")
        first, last = traj.volumes[0], traj.volumes[-1]
        w(f"      {first.expected_trades:.1f} trades in {first.quarter} "
          f"-> {last.expected_trades:.1f} in {last.quarter}")

    if view.profit_odds:
        o = view.profit_odds
        w("")
        w(f"    Probability of profit over {o.horizon_years:.0f} year: "
          f"{o.probability:.0%}")
        w(_wrap(
            f"buying at {o.entry_price:.3f}, the model expects {o.expected_price:.3f} "
            f"plus {o.carry:.2f} of coupon less {o.round_trip_cost:.2f} of cost, "
            f"a {o.expected_gain:+.2f} point gain against a {o.price_volatility:.2f} "
            f"point standard deviation from {o.basis}.", "      "))

    for note in view.notes:
        w(_wrap(note, "      ! "))
    return "\n".join(out)


def _milestones(traj) -> list[str]:
    """A few labelled points along the path for the terminal report."""
    pts = traj.prices
    picks = {0, len(pts) // 4, len(pts) // 2, 3 * len(pts) // 4, len(pts) - 1}
    return [f"{pts[i].quarter}:{pts[i].index:.0f}" for i in sorted(picks) if i < len(pts)]


def _table(result: SituationResult) -> str:
    """The statement-only summary: one row per CUSIP in the issue."""
    out: list[str] = [""]
    w = out.append
    w(f"  {'CUSIP':<10} {'ISSUE TOTAL':>13} {'CUSIP PAR':>12} {'YTM':>8} "
      f"{'COUPON':>8} {'P(PROFIT)':>10} {'VOL vs AVG':>11}")
    for v in result.views:
        ytm = pct(v.yield_at_issue, 3) if v.yield_at_issue is not None else "n/a"
        coupon = f"{v.coupon * 100:.3f}%" if v.coupon is not None else "n/a"
        if v.matured:
            prob = vol = "matured"
        else:
            prob = f"{v.profit_odds.probability:.0%}" if v.profit_odds else "n/a"
            vol = (f"{v.volume_vs_muni_average:.1f}x"
                   if v.volume_vs_muni_average is not None else "n/a")
        w(f"  {v.cusip:<10} {money(v.issue_par):>13} {compact_money(v.par):>12} "
          f"{ytm:>8} {coupon:>8} {prob:>10} {vol:>11}")
    w("")
    w(_wrap(
        "Issue total is the par of the whole offering; CUSIP par is this "
        "maturity's share of it. YTM is the reoffering yield from the statement. "
        "Volume vs average compares this CUSIP's expected annual trade count "
        "with the median municipal CUSIP. Maturities that have already redeemed "
        "are marked and not scored.", "  "))
    return "\n".join(out)
