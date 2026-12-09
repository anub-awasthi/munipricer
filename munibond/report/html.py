"""Self-contained HTML dashboard for an analysis result."""

from __future__ import annotations

import html

from ..models import NEGATIVE, NEUTRAL, POSITIVE, UNKNOWN, AnalysisResult
from ..scoring import total_spread_adjustment
from .common import SYMBOLS, WORDS, compact_money, disclaimer_lines, money, pct, volume_totals

# A brand-neutral palette that holds up in light and dark, with direction
# carried by both colour and an icon so it does not rely on hue alone.
CSS = """
:root {
  --bg: #ffffff; --fg: #15202b; --muted: #5b6b7c; --line: #dfe6ec;
  --card: #f7f9fb; --pos: #0b6b4f; --pos-bg: #e4f3ec;
  --neg: #9c2b2b; --neg-bg: #fbe9e9; --neu: #5b6b7c; --neu-bg: #eef2f5;
  --accent: #1f4e79;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #11171d; --fg: #e8eef4; --muted: #9bacbd; --line: #26313c;
    --card: #19212a; --pos: #5fd1a8; --pos-bg: #14302a;
    --neg: #f1958f; --neg-bg: #32191a; --neu: #9bacbd; --neu-bg: #1d262f;
    --accent: #7eb6e6;
  }
}
* { box-sizing: border-box; }
body { margin: 0; padding: 2rem 1.5rem 4rem; background: var(--bg); color: var(--fg);
  font: 15px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
.wrap { max-width: 1180px; margin: 0 auto; }
h1 { font-size: 1.6rem; margin: 0 0 .25rem; letter-spacing: -.01em; }
h2 { font-size: 1.15rem; margin: 2.5rem 0 .75rem; padding-bottom: .4rem;
  border-bottom: 1px solid var(--line); }
h3 { font-size: .95rem; margin: 1.5rem 0 .5rem; color: var(--muted);
  text-transform: uppercase; letter-spacing: .06em; }
.sub { color: var(--muted); margin: 0 0 1.5rem; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: .75rem; margin-bottom: 1.5rem; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  padding: .85rem 1rem; }
.card .k { font-size: .72rem; text-transform: uppercase; letter-spacing: .07em;
  color: var(--muted); margin-bottom: .3rem; }
.card .v { font-size: 1.3rem; font-weight: 600; font-variant-numeric: tabular-nums; }
.card .n { font-size: .78rem; color: var(--muted); margin-top: .2rem; }
.verdict { display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr));
  gap: .75rem; }
.gauge { background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  padding: 1rem 1.1rem; }
.gauge .lbl { font-size: .72rem; text-transform: uppercase; letter-spacing: .07em;
  color: var(--muted); }
.gauge .num { font-size: 1.9rem; font-weight: 650; font-variant-numeric: tabular-nums;
  margin: .2rem 0; }
.gauge .say { font-size: .9rem; color: var(--muted); }
.track { position: relative; height: 8px; background: var(--neu-bg); border-radius: 99px;
  margin: .7rem 0 .35rem; }
.track i { position: absolute; top: 50%; width: 1px; height: 14px; margin-top: -7px;
  background: var(--line); }
.track b { position: absolute; top: -3px; width: 14px; height: 14px; border-radius: 50%;
  margin-left: -7px; border: 2px solid var(--bg); }
.scale { display: flex; justify-content: space-between; font-size: .7rem;
  color: var(--muted); }
table { width: 100%; border-collapse: collapse; font-size: .85rem; margin-bottom: .5rem; }
th { text-align: left; font-size: .7rem; text-transform: uppercase; letter-spacing: .06em;
  color: var(--muted); font-weight: 600; padding: .45rem .5rem; border-bottom: 1px solid var(--line); }
td { padding: .45rem .5rem; border-bottom: 1px solid var(--line); vertical-align: top; }
tbody tr:hover { background: var(--card); }
.num, th.num, td.num { text-align: right; font-variant-numeric: tabular-nums; }
.tag { display: inline-block; padding: .1rem .45rem; border-radius: 5px; font-size: .78rem;
  white-space: nowrap; }
.pos { color: var(--pos); background: var(--pos-bg); }
.neg { color: var(--neg); background: var(--neg-bg); }
.neu { color: var(--neu); background: var(--neu-bg); }
.unk { color: var(--muted); background: transparent; }
.cat { font-weight: 600; background: var(--card); }
.quote { color: var(--muted); font-size: .8rem; font-style: italic; }
.pg { color: var(--muted); font-size: .78rem; white-space: nowrap; }
details { margin: .3rem 0; border: 1px solid var(--line); border-radius: 8px;
  padding: .5rem .75rem; background: var(--card); }
summary { cursor: pointer; font-weight: 560; }
details p { margin: .45rem 0; font-size: .87rem; }
.note { background: var(--card); border-left: 3px solid var(--accent); padding: .8rem 1rem;
  border-radius: 0 8px 8px 0; font-size: .85rem; color: var(--muted); margin: 1.5rem 0; }
.warn { border-left-color: var(--neg); }
footer { margin-top: 3rem; padding-top: 1rem; border-top: 1px solid var(--line);
  font-size: .8rem; color: var(--muted); }
"""


def _cls(direction: str) -> str:
    return {POSITIVE: "pos", NEGATIVE: "neg", NEUTRAL: "neu", UNKNOWN: "unk"}[direction]


def _gauge(label: str, score: float, saying: str) -> str:
    # Map -2..+2 onto 0..100% of the track.
    left = max(0.0, min(100.0, (score + 2.0) / 4.0 * 100.0))
    cls = _cls(POSITIVE if score > 0.25 else NEGATIVE if score < -0.25 else NEUTRAL)
    colour = {"pos": "var(--pos)", "neg": "var(--neg)", "neu": "var(--neu)"}[cls]
    return f"""
    <div class="gauge">
      <div class="lbl">{html.escape(label)}</div>
      <div class="num" style="color:{colour}">{score:+.2f}</div>
      <div class="track"><i style="left:25%"></i><i style="left:50%"></i><i style="left:75%"></i>
        <b style="left:{left:.1f}%;background:{colour}"></b></div>
      <div class="scale"><span>-2 adverse</span><span>0</span><span>+2 supportive</span></div>
      <div class="say">{html.escape(saying)}</div>
    </div>"""


def render_html(result: AnalysisResult) -> str:
    s = result.summary
    cal = result.calibration
    fit = cal.get("fit") or {}
    e = html.escape
    rows: list[str] = []
    w = rows.append

    title = s.obligor or s.issuer or "Municipal bond issue"

    w("<!doctype html><html lang='en'><head><meta charset='utf-8'>")
    w("<meta name='viewport' content='width=device-width,initial-scale=1'>")
    w(f"<title>Muni Bond Tool - {e(title)}</title>")
    w(f"<style>{CSS}</style></head><body><div class='wrap'>")

    w(f"<h1>{e(title)}</h1>")
    w(f"<p class='sub'>{e(s.issuer or '')}"
      f"{' &middot; ' + e(s.sector) if s.sector else ''}"
      f" &middot; official statement {s.os_date or 'n/a'}"
      f" &middot; {result.n_pages} pages analysed</p>")

    w("<div class='cards'>")
    w(_card("Par amount", money(s.total_par), f"{s.n_series} series, {s.n_cusips} CUSIPs"))
    w(_card("Underlying rating", cal.get("rating_label") or "n/a",
            f"notch {cal['rating_notch']:.2f}" if cal.get("rating_notch") else ""))
    w(_card("Framework coverage", f"{s.indicators_found}/{s.indicators_total}",
            "indicators found in the filing"))
    if fit:
        w(_card("Model fit", f"{fit.get('mae_bp_after')} bp",
                f"mean abs error vs the issue's own yields (from {fit.get('mae_bp_before')} bp)"))
    totals = volume_totals(result)
    if totals:
        w(_card("Expected trades / yr", f"{totals['expected_trades_steady']:,.0f}",
                f"{compact_money(totals['expected_par_volume_steady'])} par, "
                f"{totals['turnover_steady'] * 100:.0f}% turnover"))
    w("</div>")

    w("<h2>Verdict</h2>")
    w("<div class='verdict'>")
    w(_gauge("Price / yield", s.composite_price_score, s.price_verdict))
    w(_gauge("Trade volume", s.composite_volume_score, s.volume_verdict))
    w("</div>")
    w("<div class='note'>Scores run from -2 (clearly adverse) to +2 (clearly supportive) "
      "and average the indicators this document actually answered. "
      f"Issue-level indicator effect on the credit spread: "
      f"<strong>{total_spread_adjustment(result.scores):+.1f} bp</strong>; on expected trade "
      f"count: <strong>&times;{cal.get('issue_volume_multiplier', 1.0):.3f}</strong>.</div>")

    if result.situation is not None:
        from .situation_html import render_html as render_situation

        w(render_situation(result.situation))

    w("<h2>Indicator scorecard</h2>")
    w("<table><thead><tr><th class='num'>#</th><th>Indicator</th><th>Price</th>"
      "<th>Volume</th><th class='num'>Spread</th><th>Value found in the filing</th>"
      "<th class='num'>Page</th></tr></thead><tbody>")
    current = None
    for sc in result.scores:
        if sc.category != current:
            current = sc.category
            w(f"<tr class='cat'><td></td><td colspan='6'>{e(current)}</td></tr>")
        page = sc.evidence[0].page if sc.evidence else ""
        bp = f"{sc.price_bp_effect:+.1f}" if sc.price_bp_effect else ""
        w(
            f"<tr><td class='num'>{sc.n}</td><td>{e(sc.name)}</td>"
            f"<td><span class='tag {_cls(sc.price_direction)}'>{SYMBOLS[sc.price_direction]} "
            f"{WORDS[sc.price_direction]}</span></td>"
            f"<td><span class='tag {_cls(sc.volume_direction)}'>{SYMBOLS[sc.volume_direction]} "
            f"{WORDS[sc.volume_direction]}</span></td>"
            f"<td class='num'>{bp}</td><td>{e(sc.display_value)}</td>"
            f"<td class='num pg'>{page}</td></tr>"
        )
    w("</tbody></table>")

    w("<h3>Why each indicator reads the way it does</h3>")
    for sc in result.scores:
        if sc.price_direction == UNKNOWN and sc.volume_direction == UNKNOWN:
            continue
        w(f"<details><summary>{sc.n}. {e(sc.name)} &mdash; {e(sc.display_value)}</summary>")
        w(f"<p><strong>Hypothesis:</strong> {e(sc.hypothesis)}</p>")
        w(f"<p><strong>Price ({WORDS[sc.price_direction]}):</strong> {e(sc.price_rationale)}</p>")
        w(f"<p><strong>Volume ({WORDS[sc.volume_direction]}):</strong> {e(sc.volume_rationale)}</p>")
        if sc.evidence:
            w(f"<p class='quote'>PDF p.{sc.evidence[0].page}: &ldquo;"
              f"{e(sc.evidence[0].quote)}&rdquo;</p>")
        w("</details>")

    w("<h2>Price prediction</h2>")
    w(f"<div class='note'>Benchmarks: {e(str(cal.get('tax_exempt_curve')))} (tax-exempt) "
      f"and {e(str(cal.get('taxable_curve')))} (taxable).")
    if cal.get("amt_penalty_bp_measured") is not None:
        w(f" AMT penalty of {cal['amt_penalty_bp_measured']:.1f} bp measured from this issue's "
          f"own pricing by comparing matching maturities across the AMT and non-AMT series.")
    if fit:
        w(f" Calibrated to the statement's reoffering yields: spread level "
          f"{fit.get('spread_shift_bp'):+.2f} bp, tenor slope "
          f"{fit.get('tenor_slope_bp_per_year'):.2f} bp/yr, discount penalty "
          f"{fit.get('discount_risk_bp_per_point'):.2f} bp/pt, taxable level "
          f"{fit.get('taxable_shift_bp'):+.2f} bp &mdash; mean absolute error "
          f"{fit.get('mae_bp_after')} bp, worst {fit.get('max_abs_bp_after')} bp.")
    w("</div>")
    w("<table><thead><tr><th>CUSIP</th><th>Series</th><th class='num'>Maturity</th>"
      "<th class='num'>Coupon</th><th class='num'>Par</th><th class='num'>OS price</th>"
      "<th class='num'>Fair price</th><th class='num'>Bid</th><th class='num'>Ask</th>"
      "<th class='num'>Fair yield</th><th class='num'>Cost bp</th>"
      "<th class='num'>Residual</th></tr></thead><tbody>")
    for p in result.prices:
        rich = "pos" if p.predicted_price > p.os_price else "neg"
        w(
            f"<tr><td>{p.cusip}</td><td>{e(p.series)}</td><td class='num'>{p.maturity_year}</td>"
            f"<td class='num'>{p.coupon * 100:.3f}%</td>"
            f"<td class='num'>{compact_money(p.par)}</td>"
            f"<td class='num'>{p.os_price:.3f}</td>"
            f"<td class='num'><strong>{p.predicted_price:.3f}</strong></td>"
            f"<td class='num'>{p.predicted_bid_price:.3f}</td>"
            f"<td class='num'>{p.predicted_ask_price:.3f}</td>"
            f"<td class='num'>{pct(p.predicted_yield, 3)}</td>"
            f"<td class='num'>{p.transaction_cost_bp:.0f}</td>"
            f"<td class='num'><span class='tag {rich}'>{p.residual_vs_os_bp:+.1f}</span></td></tr>"
        )
    w("</tbody></table>")

    w("<h2>Trade volume prediction</h2>")
    w("<table><thead><tr><th>CUSIP</th><th>Series</th><th class='num'>Maturity</th>"
      "<th class='num'>Par</th><th class='num'>Trades/yr</th><th class='num'>Year 1</th>"
      "<th class='num'>Par traded/yr</th><th class='num'>Turnover</th>"
      "<th class='num'>Odd lot</th><th class='num'>Avg trade</th>"
      "<th>Liquidity</th></tr></thead><tbody>")
    for v in result.volumes:
        w(
            f"<tr><td>{v.cusip}</td><td>{e(v.series)}</td><td class='num'>{v.maturity_year}</td>"
            f"<td class='num'>{compact_money(v.par)}</td>"
            f"<td class='num'><strong>{v.expected_trades_steady:.1f}</strong></td>"
            f"<td class='num'>{v.expected_trades_year1:.0f}</td>"
            f"<td class='num'>{compact_money(v.expected_par_volume_steady)}</td>"
            f"<td class='num'>{v.turnover_steady * 100:.0f}%</td>"
            f"<td class='num'>{v.odd_lot_share * 100:.0f}%</td>"
            f"<td class='num'>{compact_money(v.avg_trade_size)}</td>"
            f"<td>{e(v.liquidity_tier)}</td></tr>"
        )
    w("</tbody></table>")

    missing = [sc for sc in result.scores
               if sc.price_direction == UNKNOWN and sc.volume_direction == UNKNOWN]
    if missing:
        w("<h2>Not found in this document</h2><ul>")
        for sc in missing:
            w(f"<li>{e(sc.name)}" + (f" &mdash; {e(sc.note)}" if sc.note else "") + "</li>")
        w("</ul>")

    if result.warnings:
        w("<div class='note warn'><strong>Warnings</strong><ul>")
        for warn in result.warnings:
            w(f"<li>{e(warn)}</li>")
        w("</ul></div>")

    w("<footer>")
    for line in disclaimer_lines():
        w(e(line) + " ")
    w("</footer>")
    w("</div></body></html>")
    return "\n".join(rows)


def _card(key: str, value: str, note: str = "") -> str:
    return (
        f"<div class='card'><div class='k'>{html.escape(key)}</div>"
        f"<div class='v'>{html.escape(value)}</div>"
        + (f"<div class='n'>{html.escape(note)}</div>" if note else "")
        + "</div>"
    )
