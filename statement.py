"""
Bridge between the two halves of MuniPricer.

The market model (features.py, train.py, predict.py) prices a bond from trade
history. It needs reference fields for the bond: coupon, maturity, rating,
issue size, call and insurance flags. MSRB trade files do not carry most of
those (see load_msrb.py), which was the main known gap in the v2 handoff.

The statement reader (the `munibond` package, Ibukun Agbaje's tool) reads the
bond's official statement PDF and extracts exactly those fields, each with the
page it came from, plus a 31-indicator credit scorecard and a fundamentals-based
fair value calibrated to the statement's own reoffering yields.

This module joins them:

  * `analyze_statement`   runs the statement reader on a PDF (or cached text).
  * `bonds_from_statement` turns each CUSIP on the cover into a bond dict the
                           market model can price, recording where every field
                           came from. Nothing is invented: a field the statement
                           does not state is marked as a default.
  * `price_bond`           prices a bond with the market model and, when the
                           statement gives a call date, converts the predicted
                           yield to a price *to worst* with the statement
                           reader's verified bond math.
  * `cross_check`          sets the market model's price against the
                           statement-based fair value so a user can see when
                           the two independent methods disagree.

Authors: Anubhav Awasthi, Ibukun Agbaje
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from features import RATING_ORDER
from munibond import bondmath
from munibond.indicators import RATING_NOTCH
from munibond.models import AnalysisResult, Maturity
from munibond.pdf import load_pdf, load_text
from munibond.pipeline import AnalysisOptions, analyze_document

# statement reader sector -> market model sector
SECTOR_MAP = {
    "airport": "Transportation",
    "toll road": "Transportation",
    "transit": "Transportation",
    "water & sewer": "Water & Sewer",
    "electric utility": "Electric Utility",
    "healthcare": "Healthcare",
    "higher education": "Higher Ed",
    "housing": "Housing",
}

STATE_CODES = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA", "Colorado": "CO",
    "Connecticut": "CT", "Delaware": "DE", "District of Columbia": "DC", "Florida": "FL", "Georgia": "GA",
    "Hawaii": "HI", "Idaho": "ID", "Illinois": "IL", "Indiana": "IN", "Iowa": "IA", "Kansas": "KS",
    "Kentucky": "KY", "Louisiana": "LA", "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA",
    "Michigan": "MI", "Minnesota": "MN", "Mississippi": "MS", "Missouri": "MO", "Montana": "MT",
    "Nebraska": "NE", "Nevada": "NV", "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM",
    "New York": "NY", "North Carolina": "NC", "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK",
    "Oregon": "OR", "Pennsylvania": "PA", "Puerto Rico": "PR", "Rhode Island": "RI", "South Carolina": "SC",
    "South Dakota": "SD", "Tennessee": "TN", "Texas": "TX", "Utah": "UT", "Vermont": "VT", "Virginia": "VA",
    "Washington": "WA", "West Virginia": "WV", "Wisconsin": "WI", "Wyoming": "WY",
}


# ----------------------------------------------------------------------------- run the statement reader
def analyze_statement(path: str | None = None, text: str | None = None, *, cusips: list[str] | None = None,
                      use_news: bool = False, as_of: dt.date | None = None, cache_dir: str | None = None,
                      trades_path: str | None = None) -> AnalysisResult:
    """Run the statement reader. Pass a PDF path, or `text` (a cached page dump) with a display name in `path`."""
    opts = AnalysisOptions(use_news=use_news, cusips=list(cusips or []), as_of=as_of or dt.date.today(),
                           cache_dir=cache_dir, trades_path=trades_path)
    if text is not None:
        doc = load_text(path or "statement.txt", text)
    elif path is not None:
        doc = load_pdf(path)
    else:
        raise ValueError("give a PDF path or its text")
    return analyze_document(doc, opts)


def _date(v):
    return dt.date.fromisoformat(v[:10]) if isinstance(v, str) and v[:4].isdigit() else v


def load_analysis_json(path: str) -> AnalysisResult:
    """Rebuild a saved analysis (`munibond analyze ... -f json`) so the app can show a real statement without the
    PDF. The bundled example is the 462-page Chicago O'Hare 2018 statement."""
    import json

    from munibond.models import (
        Evidence,
        IndicatorScore,
        IssueSummary,
        PricePrediction,
        Reading,
        VolumePrediction,
    )
    a = json.load(open(path, encoding="utf-8"))

    def ev(items):
        return [Evidence(**e) for e in items or []]

    summary = IssueSummary(**{k: _date(v) if k.endswith("_date") else v for k, v in a["summary"].items()})
    mats = [Maturity(**{k: _date(v) if k == "maturity_date" else v for k, v in m.items()}) for m in a["maturities"]]
    scores = [IndicatorScore(**{**x, "evidence": ev(x.get("evidence"))}) for x in a["indicator_scores"]]
    readings = [Reading(**{**r, "evidence": ev(r.get("evidence"))}) for r in a["readings"]]
    for r in readings:
        r.metrics = {k: _date(v) if k.endswith("_date") else v for k, v in r.metrics.items()}
    cal = {k: _date(v) if k.endswith("_date") else v for k, v in a.get("calibration", {}).items()}
    return AnalysisResult(source_path=a["source_path"], n_pages=a["n_pages"], summary=summary, scores=scores,
                          maturities=mats, prices=[PricePrediction(**x) for x in a["price_predictions"]],
                          volumes=[VolumePrediction(**x) for x in a["volume_predictions"]], readings=readings,
                          calibration=cal, warnings=a.get("warnings", []))


# ----------------------------------------------------------------------------- statement -> bond dicts
@dataclass
class StatementBond:
    """One CUSIP from the statement, in the market model's bond layout, with the source of every field."""
    cusip: str
    bond: dict
    sources: dict = field(default_factory=dict)
    call_date: dt.date | None = None
    call_price: float = 100.0
    matured: bool = False
    taxable: bool = False

    @property
    def priceable(self) -> str | None:
        """None if the market model can price this bond, otherwise the reason it will not."""
        if self.matured:
            return "matured"
        if self.taxable:
            # the market model learns tax-exempt spreads; a taxable bond's yield sits on a different curve
            return "taxable: outside the market model"
        return None

    @property
    def defaulted(self) -> list[str]:
        return [k for k, v in self.sources.items() if v.startswith("default")]


def _reading(result: AnalysisResult, ind: str):
    return next((r for r in result.readings if r.indicator_id == ind), None)


def _page(reading) -> str:
    pages = sorted({e.page for e in (reading.evidence if reading else []) if e.page})
    return f"p. {pages[0]}" if pages else "statement"


def statement_rating(result: AnalysisResult) -> tuple[str, str]:
    """Average underlying rating as an S&P-style letter the market model knows, with its source."""
    r = _reading(result, "underlying_ratings")
    notch = r.metric("rating_notch") if r and r.found else None
    if notch is None:
        return "NR", "default NR (no rating found in the statement)"
    letter = min(RATING_NOTCH.items(), key=lambda kv: abs(kv[1] - notch))[0]
    if letter not in RATING_ORDER:
        return "NR", f"statement rating {letter} is outside the model's range; treated as NR"
    return letter, f"statement {_page(r)}: {r.display_value}"


def statement_state(result: AnalysisResult) -> tuple[str | None, str]:
    r = _reading(result, "state_tax_exempt")
    name = r.metric("state") if r and r.found else None
    code = STATE_CODES.get(name or "")
    if code:
        return code, f"statement {_page(r)}: {name} tax status"
    return None, "default (no state named in the tax section)"


def bonds_from_statement(result: AnalysisResult, as_of: dt.date | None = None) -> list[StatementBond]:
    """Every CUSIP on the cover, as a bond dict for `predict.MuniPricer.price`."""
    as_of = as_of or dt.date.today()
    rating, rating_src = statement_rating(result)
    state, state_src = statement_state(result)
    pledge = _reading(result, "pledge_type")
    sector_raw = result.summary.sector
    if sector_raw in SECTOR_MAP:
        sector, sector_src = SECTOR_MAP[sector_raw], f"statement {_page(pledge)}: {sector_raw} revenue pledge"
    elif pledge is not None and pledge.found and not pledge.metric("is_revenue_bond", True):
        sector, sector_src = "General Obligation", f"statement {_page(pledge)}: {pledge.display_value}"
    else:
        sector, sector_src = "General Obligation", "default General Obligation (sector not identified)"
    total_par = result.summary.total_par
    call_date = result.calibration.get("call_date")

    out = []
    for m in result.maturities:
        mat_date = m.maturity_date or dt.date(m.maturity_year, 1, 1)
        callable_ = bool(call_date and mat_date > call_date)
        page = f"p. {m.source_page}" if m.source_page else "cover"
        bond = {
            "cusip": m.cusip,
            "coupon": round(m.coupon * 100, 4),
            "maturity_date": mat_date,
            "dated_date": result.summary.delivery_date,
            "rating": rating,
            "state": state or "IL",
            "sector": sector,
            "issue_size_mm": (total_par or 20e6) / 1e6,
            "callable": callable_,
            "insured": m.is_insured,
            "bank_qualified": False,
            "series": m.series,
            "tax_status": m.tax_status,
            "os_price": m.price,
            "os_yield": m.yield_at_issue * 100,
        }
        sources = {
            "coupon": f"statement {page}, cover table",
            "maturity_date": f"statement {page}, cover table",
            "rating": rating_src,
            "state": state_src if state else "default IL (no state named in the tax section)",
            "sector": sector_src,
            "issue_size_mm": "statement: sum of par on the cover" if total_par else "default 20 ($M)",
            "callable": (f"statement: optional call {call_date:%b %d, %Y}" if call_date
                         else "default False (no optional call found)"),
            "insured": f"statement {page}: {m.insurer}" if m.insurer else f"statement {page}: no insurer marked",
            "bank_qualified": "default False (bank qualification is not read from the statement)",
        }
        out.append(StatementBond(cusip=m.cusip, bond=bond, sources=sources,
                                 call_date=call_date if callable_ else None,
                                 matured=mat_date <= as_of, taxable=m.is_taxable))
    return out


# ----------------------------------------------------------------------------- pricing
def _years(a: dt.date, b: dt.date) -> float:
    return max((b - a).days / 365.25, 0.0)


def price_to_worst(coupon_pct: float, yield_pct: float, as_of: dt.date, maturity: dt.date,
                   call_date: dt.date | None, call_price: float = 100.0) -> tuple[float, str]:
    """Price at a yield, to the worse of call and maturity, with the statement reader's bond math."""
    ytm = _years(as_of, maturity)
    ytc = _years(as_of, call_date) if call_date and call_date > as_of else None
    px, used = bondmath.price_to_worst(coupon_pct / 100, ytm, ytc, yield_pct / 100, call_price)
    return px, ("call" if ytc is not None and abs(used - ytc) < 1e-9 else "maturity")


def price_bond(pricer, sb: StatementBond, *, as_of=None, trade_type: str = "S", par_traded: float = 25_000,
               last_trade: dict | None = None) -> dict:
    """Price a statement CUSIP with the market model. With a call date, the price is to worst.

    `last_trade` may carry `last_yield` and `last_trade_date` (from a price feed or the user)."""
    if sb.priceable:
        raise ValueError(f"{sb.cusip} is not priced by the market model: {sb.priceable}")
    as_of = as_of or pricer.as_of.date()
    b = dict(sb.bond, trade_type=trade_type, par_traded=par_traded, as_of=as_of)
    if last_trade:
        b.update({k: v for k, v in last_trade.items() if v is not None})
    res = pricer.price(b)
    res["priced_to"] = "maturity"
    if sb.call_date:
        mat = sb.bond["maturity_date"]
        c = sb.bond["coupon"]
        res["price_to_maturity"] = res["price"]
        res["price"], res["priced_to"] = price_to_worst(c, res["yield"], as_of, mat, sb.call_date, sb.call_price)
        res["price_low"], _ = price_to_worst(c, res["yield_high"], as_of, mat, sb.call_date, sb.call_price)
        res["price_high"], _ = price_to_worst(c, res["yield_low"], as_of, mat, sb.call_date, sb.call_price)
    res["bond"] = b
    return res


@dataclass
class CrossCheck:
    cusip: str
    market_price: float
    market_low: float
    market_high: float
    statement_price: float | None
    statement_basis: str
    gap: float | None
    agrees: bool | None
    note: str


def cross_check(result: AnalysisResult, sb: StatementBond, market: dict) -> CrossCheck:
    """Compare the market model's price with the statement reader's fundamentals value for the same CUSIP.

    The statement reader's value is calibrated to the reoffering yields on the statement's date, so it is only
    comparable when that date is close to the pricing date. The note says when it is not."""
    pred = next((p for p in result.prices if p.cusip == sb.cusip), None)
    if pred is None:
        return CrossCheck(sb.cusip, market["price"], market["price_low"], market["price_high"], None,
                          "no statement-based price for this CUSIP", None, None,
                          "The statement reader could not price this CUSIP, so there is nothing to compare.")
    os_date = result.summary.os_date
    basis = f"statement fundamentals, calibrated to reoffering yields on {os_date or 'the statement date'}"
    gap = market["price"] - pred.predicted_price
    inside = market["price_low"] <= pred.predicted_price <= market["price_high"]
    as_of = market.get("bond", {}).get("as_of")
    stale = os_date and as_of and abs((dt.date.fromisoformat(str(as_of)[:10]) - os_date).days) > 180
    if stale:
        note = (f"The statement value is as of {os_date}, more than six months before the pricing date, so rates "
                "have moved since. Use it to judge the bond's relative credit, not today's level.")
    elif inside:
        note = "The two methods agree: the statement-based value falls inside the market model's 80% range."
    else:
        note = (f"The two methods disagree by {abs(gap):.2f} points. Check the statement scorecard for a credit "
                "factor the market model cannot see, or recent trades the statement cannot know about.")
    return CrossCheck(sb.cusip, market["price"], market["price_low"], market["price_high"], pred.predicted_price,
                      basis, gap, None if stale else inside, note)
