"""HTML and Markdown rendering for the per-CUSIP situation output."""

from __future__ import annotations

import html

from ..charts import Series, line_chart
from ..situations import (
    SITUATION_BOTH,
    SITUATION_CUSIP_ONLY,
    SITUATION_STATEMENT_ONLY,
    CusipView,
    SituationResult,
)
from .common import compact_money, money, pct

HEADINGS = {
    SITUATION_BOTH: "CUSIP view",
    SITUATION_CUSIP_ONLY: "CUSIP view (no statement supplied)",
    SITUATION_STATEMENT_ONLY: "Issue table",
}

VERDICT_CLASS = {"buy": "pos", "do not buy": "neg", "no view": "neu"}


def render_html(result: SituationResult) -> str:
    e = html.escape
    out: list[str] = [f"<h2>{e(HEADINGS[result.situation])}</h2>"]
    if result.as_of:
        out.append(f"<p class='sub'>Valued as at {result.as_of}.</p>")
    out.append(_news_html(result))

    if result.situation == SITUATION_STATEMENT_ONLY:
        out.append(_table_html(result))
    else:
        for view in result.views:
            out.append(_view_html(view))

    if result.notes:
        out.append("<div class='note'><ul>")
        for note in result.notes:
            out.append(f"<li>{e(note)}</li>")
        out.append("</ul></div>")
    return "\n".join(out)


def _news_html(result: SituationResult) -> str:
    e = html.escape
    news = result.news
    if news is None:
        return ""
    if not news.found:
        return f"<div class='note'>News: {e(news.note)}</div>"
    rows = []
    for item in news.top(10):
        date = item.published.isoformat() if item.published else ""
        cls = "pos" if item.price_score > 0 else "neg" if item.price_score < 0 else "neu"
        link = (f"<a href='{e(item.url)}' target='_blank' rel='noopener'>"
                f"{e(item.title)}</a>") if item.url else e(item.title)
        rows.append(
            f"<tr><td class='pg'>{date}</td><td>{link}"
            f"<div class='quote'>{e(item.source)} &middot; "
            f"{e(', '.join(item.matched))}</div></td>"
            f"<td class='num'><span class='tag {cls}'>"
            f"{item.price_score:+.2f}</span></td>"
            f"<td class='num'>{item.volume_score:+.2f}</td></tr>"
        )
    searched = news.searched_at.strftime("%Y-%m-%d %H:%M") if news.searched_at else ""
    return (
        "<h3>News</h3>"
        f"<div class='note'>Searched {e(searched)}: {len(news.items)} headlines, "
        f"{sum(1 for i in news.items if i.matched)} matched a scoring term. "
        f"Price signal <strong>{news.price_signal:+.2f}</strong> "
        f"&rarr; <strong>{news.price_spread_bp:+.1f} bp</strong> on the spread; "
        f"volume <strong>&times;{news.volume_multiplier:.2f}</strong>. "
        "Scores come from an editable keyword lexicon, so read the stories "
        "rather than relying on the number.</div>"
        "<table><thead><tr><th>Date</th><th>Headline</th>"
        "<th class='num'>Price</th><th class='num'>Volume</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _view_html(view: CusipView) -> str:
    e = html.escape
    out: list[str] = []
    title = e(view.cusip)
    if view.series and view.maturity_year:
        title += (f" &middot; {e(view.series)} {view.maturity_year} "
                  f"{(view.coupon or 0) * 100:.3f}%")
    out.append(f"<h3>{title}</h3>")
    if view.matured:
        out.append("<div class='note warn'>This maturity has already redeemed.</div>")

    cards = []
    if view.reasonable_price is not None:
        cards.append(_card(
            "Reasonable price", f"{view.reasonable_price:.3f}",
            f"yield {pct(view.reasonable_yield, 3)}" if view.reasonable_yield else ""))
    lt = view.last_trade
    if lt and lt.available:
        cards.append(_card(
            "Last traded price", f"{lt.price:.3f}",
            f"on {lt.trade_date}" + (f", {lt.staleness_days} days ago"
                                     if lt.staleness_days is not None else "")))
    else:
        cards.append(_card("Last traded price", "not available",
                           "no public price source reachable"))
    if view.buy:
        cards.append(_card("Signal", view.buy.verdict.upper(),
                           f"{view.buy.edge_points:+.3f} points of value"
                           if view.buy.edge_points is not None else ""))
    if view.profit_odds:
        cards.append(_card(
            "Probability of profit", f"{view.profit_odds.probability:.0%}",
            f"over {view.profit_odds.horizon_years:.2g} year"))
    out.append("<div class='cards'>" + "".join(cards) + "</div>")

    if view.reasonable_basis:
        out.append(f"<p class='quote'>Basis: {e(view.reasonable_basis)}</p>")
    if lt:
        link = (f" <a href='{e(lt.source_url)}' target='_blank' rel='noopener'>"
                f"verify on EMMA</a>") if lt.source_url else ""
        out.append(f"<p class='quote'>Price source: {e(lt.source)}.{link}</p>")
    if view.buy:
        cls = VERDICT_CLASS.get(view.buy.verdict, "neu")
        out.append(f"<div class='note {cls}-note'>{e(view.buy.reasoning)}</div>")

    traj = view.trajectory
    if traj and traj.prices:
        labels = [p.quarter for p in traj.prices]
        out.append("<h4>Expected price trajectory</h4>")
        out.append(line_chart(
            labels,
            [Series("Price index", [p.index for p in traj.prices],
                    colour="var(--accent)")],
            y_label="Index (100 = today)", x_label="Quarter",
            baseline=100.0, baseline_label="100",
        ))
        out.append(f"<p class='quote'>{e(traj.shape())}</p>")
        out.append("<ul class='drivers'>"
                   + "".join(f"<li>{e(d)}</li>" for d in traj.drivers) + "</ul>")
    if traj and traj.volumes:
        out.append("<h4>Expected trade volume trajectory</h4>")
        out.append(line_chart(
            [v.quarter for v in traj.volumes],
            [Series("Trades per quarter",
                    [v.expected_trades for v in traj.volumes],
                    colour="var(--pos)")],
            y_label="Trades per quarter", x_label="Quarter",
        ))
    if view.profit_odds:
        o = view.profit_odds
        out.append(
            f"<p class='quote'>Buying at {o.entry_price:.3f}, the model expects "
            f"{o.expected_price:.3f} plus {o.carry:.2f} of coupon less "
            f"{o.round_trip_cost:.2f} of cost: a {o.expected_gain:+.2f} point gain "
            f"against a {o.price_volatility:.2f} point standard deviation from "
            f"{e(o.basis)}.</p>"
        )
    for note in view.notes:
        out.append(f"<p class='quote'>{e(note)}</p>")
    return "\n".join(out)


def _card(key: str, value: str, note: str = "") -> str:
    e = html.escape
    return (f"<div class='card'><div class='k'>{e(key)}</div>"
            f"<div class='v'>{e(value)}</div>"
            + (f"<div class='n'>{e(note)}</div>" if note else "") + "</div>")


def _table_html(result: SituationResult) -> str:
    rows = []
    for v in result.views:
        if v.matured:
            prob = vol = "<span class='tag neu'>matured</span>"
        else:
            prob = (f"{v.profit_odds.probability:.0%}" if v.profit_odds else "n/a")
            vol = (f"{v.volume_vs_muni_average:.1f}&times;"
                   if v.volume_vs_muni_average is not None else "n/a")
        rows.append(
            f"<tr><td>{html.escape(v.cusip)}</td>"
            f"<td class='num'>{money(v.issue_par)}</td>"
            f"<td class='num'>{compact_money(v.par)}</td>"
            f"<td class='num'>{pct(v.yield_at_issue, 3)}</td>"
            f"<td class='num'>{(v.coupon or 0) * 100:.3f}%</td>"
            f"<td class='num'>{prob}</td><td class='num'>{vol}</td></tr>"
        )
    return (
        "<table><thead><tr><th>CUSIP</th><th class='num'>Issue total</th>"
        "<th class='num'>CUSIP par</th><th class='num'>Yield to maturity</th>"
        "<th class='num'>Coupon</th><th class='num'>P(profit)</th>"
        "<th class='num'>Volume vs average</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
        "<div class='note'>Issue total is the par of the whole offering; CUSIP par "
        "is this maturity's share. Yield to maturity is the reoffering yield from "
        "the statement. Probability of profit is a one-year model estimate net of "
        "trading costs. Volume versus average compares the expected annual trade "
        "count with the median municipal CUSIP.</div>"
    )


# ---------------------------------------------------------------------------
def render_markdown(result: SituationResult) -> str:
    out: list[str] = [f"## {HEADINGS[result.situation]}", ""]
    if result.as_of:
        out.append(f"Valued as at {result.as_of}.")
        out.append("")

    news = result.news
    if news is not None and news.found:
        out.append(
            f"News searched "
            f"{news.searched_at:%Y-%m-%d %H:%M}: {len(news.items)} headlines, "
            f"{sum(1 for i in news.items if i.matched)} scored. Price signal "
            f"{news.price_signal:+.2f} ({news.price_spread_bp:+.1f} bp), volume "
            f"x{news.volume_multiplier:.2f}."
        )
        out.append("")
        out.append("| Date | Headline | Source | Price | Volume |")
        out.append("|---|---|---|---:|---:|")
        for item in news.top(10):
            date = item.published.isoformat() if item.published else ""
            title = f"[{item.title}]({item.url})" if item.url else item.title
            out.append(
                f"| {date} | {title.replace('|', '-')} | {item.source} | "
                f"{item.price_score:+.2f} | {item.volume_score:+.2f} |"
            )
        out.append("")
    elif news is not None:
        out.append(f"News: {news.note}")
        out.append("")

    if result.situation == SITUATION_STATEMENT_ONLY:
        out.append("| CUSIP | Issue total | CUSIP par | YTM | Coupon | P(profit) | Volume vs avg |")
        out.append("|---|---:|---:|---:|---:|---:|---:|")
        for v in result.views:
            if v.matured:
                prob = vol = "matured"
            else:
                prob = f"{v.profit_odds.probability:.0%}" if v.profit_odds else "n/a"
                vol = (f"{v.volume_vs_muni_average:.1f}x"
                       if v.volume_vs_muni_average is not None else "n/a")
            out.append(
                f"| {v.cusip} | {money(v.issue_par)} | {compact_money(v.par)} | "
                f"{pct(v.yield_at_issue, 3)} | {(v.coupon or 0) * 100:.3f}% | "
                f"{prob} | {vol} |"
            )
        out.append("")
    else:
        for v in result.views:
            out.append(f"### {v.cusip}")
            out.append("")
            if v.reasonable_price is not None:
                out.append(f"- **Reasonable price:** {v.reasonable_price:.3f}"
                           + (f" (yield {pct(v.reasonable_yield, 3)})"
                              if v.reasonable_yield else ""))
            out.append(f"- **Basis:** {v.reasonable_basis or 'n/a'}")
            lt = v.last_trade
            if lt and lt.available:
                out.append(f"- **Last traded price:** {lt.price:.3f} on "
                           f"{lt.trade_date} ([verify]({lt.source_url}))")
                out.append(f"- **Price source:** {lt.source}")
            else:
                out.append("- **Last traded price:** not available"
                           + (f" ([check on EMMA]({lt.source_url}))" if lt else ""))
            if v.buy:
                out.append(f"- **Signal:** {v.buy.verdict.upper()} - {v.buy.reasoning}")
            if v.profit_odds:
                out.append(f"- **Probability of profit:** "
                           f"{v.profit_odds.probability:.0%} over "
                           f"{v.profit_odds.horizon_years:.2g} year")
            traj = v.trajectory
            if traj and traj.prices:
                out.append("")
                out.append(f"**Price trajectory.** {traj.shape()}")
                out.append("")
                out.append("| Quarter | Years left | Yield | Price | Index |")
                out.append("|---|---:|---:|---:|---:|")
                for p in _sample(traj.prices, 14):
                    out.append(f"| {p.quarter} | {p.years_remaining:.1f} | "
                               f"{p.yield_ * 100:.3f}% | {p.price:.3f} | "
                               f"{p.index:.1f} |")
                out.append("")
                for driver in traj.drivers:
                    out.append(f"- {driver}")
            if traj and traj.volumes:
                out.append("")
                out.append("**Trade volume trajectory.**")
                out.append("")
                out.append("| Quarter | Expected trades |")
                out.append("|---|---:|")
                for vp in _sample(traj.volumes, 14):
                    out.append(f"| {vp.quarter} | {vp.expected_trades:.1f} |")
            out.append("")

    for note in result.notes:
        out.append(f"> {note}")
    return "\n".join(out)


def _sample(points: list, count: int) -> list:
    """Thin a long series down to about *count* rows, keeping both ends."""
    if len(points) <= count:
        return points
    step = max(1, len(points) // (count - 1))
    sampled = points[::step]
    if sampled[-1] is not points[-1]:
        sampled.append(points[-1])
    return sampled
