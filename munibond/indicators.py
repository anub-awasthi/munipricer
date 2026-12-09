"""Pull each framework indicator out of an official statement.

One extractor per indicator id. Each returns a :class:`Reading` carrying the
normalised metrics the scoring rules consume, a human-readable value, and the
page plus quote the value came from so every verdict is auditable.

Extractors are deliberately tolerant: an official statement that does not
discuss an indicator yields ``found=False`` rather than an error, and the report
shows how much of the framework the document actually covered.
"""

from __future__ import annotations

import datetime as dt
import re
import statistics
from typing import Callable

from .models import Document, Evidence, Maturity, Reading
from .textutils import loose, loose_re, parse_money, snippet, squeeze

Extractor = Callable[["ExtractionContext"], Reading]

_REGISTRY: dict[str, Extractor] = {}


def extractor(indicator_id: str) -> Callable[[Extractor], Extractor]:
    def deco(fn: Extractor) -> Extractor:
        _REGISTRY[indicator_id] = fn
        return fn

    return deco


class ExtractionContext:
    """Shared state handed to every extractor."""

    def __init__(
        self,
        doc: Document,
        maturities: list[Maturity],
        cover_meta: dict[str, object] | None = None,
    ) -> None:
        self.doc = doc
        self.maturities = maturities
        self.cover_meta = cover_meta or {}
        self.text = doc.full_text

    # -- search helpers --------------------------------------------------
    def search(self, pattern: str | re.Pattern[str], flags: int = re.IGNORECASE):
        rx = pattern if isinstance(pattern, re.Pattern) else re.compile(pattern, flags)
        return rx.search(self.text)

    def finditer(self, pattern: str | re.Pattern[str], flags: int = re.IGNORECASE):
        rx = pattern if isinstance(pattern, re.Pattern) else re.compile(pattern, flags)
        return list(rx.finditer(self.text))

    def phrase(self, text: str):
        return loose_re(text).search(self.text)

    def evidence(self, match: re.Match[str] | None, width: int = 150) -> list[Evidence]:
        if match is None:
            return []
        page = self.doc.page_for_offset(match.start())
        return [Evidence(page=page, quote=snippet(self.text, match.start(), match.end(), width))]

    def not_found(self, indicator_id: str, note: str | None = None) -> Reading:
        return Reading(indicator_id=indicator_id, found=False, display_value="not found", note=note)

    # -- derived views over the maturity schedule ------------------------
    @property
    def total_par(self) -> float:
        return sum(m.par for m in self.maturities)

    def series_list(self) -> list[str]:
        return sorted({m.series for m in self.maturities})

    def par_by(self, predicate) -> float:
        return sum(m.par for m in self.maturities if predicate(m))


# ---------------------------------------------------------------------------
# 1. Issue structure
# ---------------------------------------------------------------------------
_PAR_ON_COVER = re.compile(r"\$\s*([0-9]{1,3}(?:,[0-9]{3}){2,})")


@extractor("total_par")
def _total_par(ctx: ExtractionContext) -> Reading:
    par = ctx.total_par
    source = "maturity schedule"
    ev: list[Evidence] = []
    if not par:
        # Fall back to the largest dollar figure on the cover page.
        cover = ctx.doc.pages[0].text if ctx.doc.pages else ""
        amounts = [parse_money(m.group(0)) or 0.0 for m in _PAR_ON_COVER.finditer(cover)]
        if not amounts:
            return ctx.not_found("total_par")
        par = max(amounts)
        source = "cover page"
    else:
        m = _PAR_ON_COVER.search(ctx.doc.pages[0].text if ctx.doc.pages else "")
        ev = ctx.evidence(m, 80) if m else []
    n_series = len(ctx.series_list())
    return Reading(
        indicator_id="total_par",
        found=True,
        display_value=f"${par:,.0f} across {n_series} series, {len(ctx.maturities)} CUSIPs",
        metrics={"issue_par": par, "n_series": n_series, "n_cusips": len(ctx.maturities),
                 "par_source": source},
        evidence=ev,
    )


# ---------------------------------------------------------------------------
# 2-4. Tax status of the series
# ---------------------------------------------------------------------------
def _tax_reading(ctx: ExtractionContext, indicator_id: str, status: str, key: str) -> Reading:
    hits = [m for m in ctx.maturities if m.tax_status.upper() == status.upper()]
    par = sum(m.par for m in hits)
    series = sorted({m.series for m in hits})
    if not ctx.maturities:
        return ctx.not_found(indicator_id, "no maturity schedule parsed")
    present = bool(hits)
    share = par / ctx.total_par if ctx.total_par else 0.0
    label = (
        f"{', '.join(series)}: ${par:,.0f} ({share:.1%} of par)"
        if present
        else f"no {status} series in this issue"
    )
    return Reading(
        indicator_id=indicator_id,
        found=True,
        display_value=label,
        metrics={key: present, f"{key}_par": par, f"{key}_share": share, "series": series},
    )


@extractor("amt_series")
def _amt(ctx: ExtractionContext) -> Reading:
    r = _tax_reading(ctx, "amt_series", "AMT", "has_amt")
    m = ctx.phrase("item of tax preference")
    if m:
        r.evidence = ctx.evidence(m)
    return r


@extractor("nonamt_series")
def _nonamt(ctx: ExtractionContext) -> Reading:
    r = _tax_reading(ctx, "nonamt_series", "Non-AMT", "has_non_amt")
    m = ctx.phrase("not a specific item of tax preference") or ctx.phrase(
        "excluded from the gross income"
    )
    if m:
        r.evidence = ctx.evidence(m)
    return r


@extractor("taxable_series")
def _taxable(ctx: ExtractionContext) -> Reading:
    r = _tax_reading(ctx, "taxable_series", "Taxable", "has_taxable")
    m = ctx.phrase("is not excluded from gross income")
    if m:
        r.evidence = ctx.evidence(m)
    return r


# ---------------------------------------------------------------------------
# 5. State income tax treatment
# ---------------------------------------------------------------------------
@extractor("state_tax_exempt")
def _state_tax(ctx: ExtractionContext) -> Reading:
    neg = re.compile(
        r"(?:is|are)\s+not\s+exempt\s+from\s+(?:present\s+)?(?:the\s+)?"
        r"(?:State\s+of\s+)?([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+income\s+tax",
        re.IGNORECASE,
    )
    pos = re.compile(
        r"exempt\s+from\s+(?:all\s+)?(?:present\s+)?(?:State\s+of\s+)?"
        r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+(?:personal\s+)?income\s+tax",
        re.IGNORECASE,
    )
    m = ctx.search(neg)
    if m:
        state = m.group(1).strip()
        return Reading(
            indicator_id="state_tax_exempt",
            found=True,
            display_value=f"Interest is NOT exempt from {state} income tax",
            metrics={"state_tax_exempt": False, "state": state},
            evidence=ctx.evidence(m),
        )
    m = ctx.search(pos)
    if m:
        state = m.group(1).strip()
        return Reading(
            indicator_id="state_tax_exempt",
            found=True,
            display_value=f"Interest is exempt from {state} income tax",
            metrics={"state_tax_exempt": True, "state": state},
            evidence=ctx.evidence(m),
        )
    return ctx.not_found("state_tax_exempt")


# ---------------------------------------------------------------------------
# 6. Pledge type
# ---------------------------------------------------------------------------
@extractor("pledge_type")
def _pledge(ctx: ExtractionContext) -> Reading:
    no_taxing = ctx.phrase("taxing power") and re.search(
        r"(?:neither|not)\s+the\s+faith\s+and\s+credit\s+nor\s+the\s+taxing\s+power",
        ctx.text,
        re.IGNORECASE,
    )
    m_rev = ctx.search(
        r"(?:limited\s+obligations?|special\s+(?:limited\s+)?obligations?)[^.]{0,200}"
        r"(?:payable\s+(?:solely\s+)?from|secured\s+by)[^.]{0,200}Revenues?"
    )
    m_go = ctx.search(r"full\s+faith(?:,?\s+credit)?\s+and\s+(?:credit\s+and\s+)?taxing\s+power")

    is_revenue = bool(no_taxing or m_rev)
    sector = _detect_sector(ctx)
    if not (is_revenue or m_go):
        return ctx.not_found("pledge_type")
    if is_revenue:
        label = "Revenue bond - limited obligation; issuer taxing power NOT pledged"
    else:
        label = "General obligation - backed by full faith, credit and taxing power"
    m = no_taxing or m_rev or m_go
    return Reading(
        indicator_id="pledge_type",
        found=True,
        display_value=label + (f" (sector: {sector})" if sector else ""),
        metrics={"is_revenue_bond": is_revenue, "sector": sector},
        evidence=ctx.evidence(m),
    )


_SECTORS = [
    ("airport", [r"\bAirport\b", r"\benplaned?\s+passengers?\b", r"\bAirline\b"]),
    ("toll road", [r"\btoll\s+road\b", r"\btoll\s+revenue\b"]),
    ("water & sewer", [r"\bwater\s+and\s+sewer\b", r"\bwastewater\s+system\b"]),
    ("electric utility", [r"\belectric\s+(?:system|utility)\b", r"\bpower\s+supply\s+system\b"]),
    ("healthcare", [r"\bhospital\b", r"\bhealth\s+system\b"]),
    ("higher education", [r"\buniversity\b", r"\bcollege\b"]),
    ("housing", [r"\bmultifamily\s+housing\b", r"\bsingle\s+family\s+mortgage\b"]),
    ("transit", [r"\btransit\s+authority\b", r"\bfarebox\b"]),
]


def _detect_sector(ctx: ExtractionContext) -> str | None:
    best: tuple[int, str] | None = None
    for name, patterns in _SECTORS:
        score = sum(len(ctx.finditer(p)) for p in patterns)
        if score >= 3 and (best is None or score > best[0]):
            best = (score, name)
    return best[1] if best else None


# ---------------------------------------------------------------------------
# 7. Lien position and parity debt
# ---------------------------------------------------------------------------
@extractor("parity_debt")
def _parity(ctx: ExtractionContext) -> Reading:
    lien = None
    if ctx.phrase("senior lien"):
        lien = "Senior lien"
    elif ctx.phrase("first lien"):
        lien = "First lien"
    elif ctx.phrase("subordinate lien") or ctx.phrase("second lien"):
        lien = "Subordinate lien"

    m = ctx.search(
        r"[Oo]utstanding\s+(?:Senior\s+Lien\s+|First\s+Lien\s+|Second\s+Lien\s+)?"
        r"(?:Bonds|Obligations)[^.]{0,220}?aggregate\s+principal\s+amount\s+of\s+"
        r"\$\s*([0-9][0-9,]{8,})"
    )
    if m is None:
        m = ctx.search(
            r"parity[^.]{0,200}?\$\s*([0-9][0-9,]{8,})"
        )
    if m is None:
        if lien:
            return Reading(
                indicator_id="parity_debt",
                found=True,
                display_value=f"{lien}; parity debt amount not located",
                metrics={"lien": lien},
                evidence=ctx.evidence(ctx.phrase("senior lien")),
                note="lien position found, parity amount not located",
            )
        return ctx.not_found("parity_debt")
    amount = float(m.group(1).replace(",", ""))
    return Reading(
        indicator_id="parity_debt",
        found=True,
        display_value=f"{lien or 'Lien'}; parity debt outstanding ${amount:,.0f}",
        metrics={"parity_debt": amount, "lien": lien,
                 "parity_to_issue": (amount / ctx.total_par) if ctx.total_par else None},
        evidence=ctx.evidence(m),
    )


# ---------------------------------------------------------------------------
# 8. Ratings
# ---------------------------------------------------------------------------
AGENCIES = {
    "S&P": [r"S\s*&\s*P\s*Global\s*Ratings", r"Standard\s*&\s*Poor"],
    "Moody's": [r"Moody'?s\s*Investors\s*Service", r"Moody'?s"],
    "Fitch": [r"Fitch\s*Ratings", r"Fitch"],
    "KBRA": [r"Kroll\s*Bond\s*Rating\s*Agency", r"\bKBRA\b"],
}

_RATING_TOKEN = r"(AAA|AA\+|AA-|AA|A\+|A-|A|BBB\+|BBB-|BBB|BB\+|BB-|BB|B\+|B-|B)"


@extractor("underlying_ratings")
def _ratings(ctx: ExtractionContext) -> Reading:
    # Work inside the RATINGS section where possible: that is where the
    # underlying ratings for the new issue are stated.
    sec = _section(ctx, "RATINGS", max_chars=2600)
    hay = sec[0] if sec else ctx.text
    offset = sec[1] if sec else 0

    found: dict[str, str] = {}
    outlooks: dict[str, str] = {}
    best_match: re.Match[str] | None = None

    pattern = re.compile(
        r'["“]?\s*' + _RATING_TOKEN + r'\s*["”]?\s*'
        r"(?:\(\s*(stable|positive|negative|developing)\s+" + loose("outlook") + r"\s*\)\s*)?"
        r"by\s+(S\s*&\s*P[A-Za-z\s]*|Moody'?s[A-Za-z\s]*|Fitch[A-Za-z\s]*|"
        r"Kroll[A-Za-z\s]*|KBRA)",
        re.IGNORECASE,
    )
    for m in pattern.finditer(hay):
        rating = m.group(1).upper()
        agency_raw = m.group(3)
        agency = _canon_agency(agency_raw)
        if not agency:
            continue
        # Keep the first (underlying) rating per agency; insured ratings follow.
        if agency not in found:
            found[agency] = rating
            if m.group(2):
                outlooks[agency] = m.group(2).lower()
            if best_match is None:
                best_match = m

    if not found:
        return ctx.not_found("underlying_ratings")

    notches = [RATING_NOTCH[r] for r in found.values() if r in RATING_NOTCH]
    notch = statistics.mean(notches) if notches else None
    missing = [a for a in ("S&P", "Moody's", "Fitch") if a not in found]
    label = "; ".join(
        f"{a} {r}" + (f" ({outlooks[a]})" if a in outlooks else "") for a, r in found.items()
    )
    ev = []
    if best_match is not None:
        abs_start = offset + best_match.start()
        page = ctx.doc.page_for_offset(abs_start)
        ev = [Evidence(page=page, quote=snippet(hay, best_match.start(), best_match.end(), 200))]
    return Reading(
        indicator_id="underlying_ratings",
        found=True,
        display_value=label + (f"; no rating from {', '.join(missing)}" if missing else ""),
        metrics={
            "ratings": found,
            "outlooks": outlooks,
            "rating_notch": notch,
            "n_ratings": len(found),
            "missing_agencies": missing,
        },
        evidence=ev,
    )


def _canon_agency(raw: str) -> str | None:
    low = re.sub(r"\s+", " ", raw).strip().lower()
    if low.startswith("s & p") or low.startswith("s&p") or "standard" in low:
        return "S&P"
    if low.startswith("moody"):
        return "Moody's"
    if low.startswith("fitch"):
        return "Fitch"
    if low.startswith("kroll") or low.startswith("kbra"):
        return "KBRA"
    return None


# 1 = AAA, higher = weaker. Used by the framework's rating_notch bands.
RATING_NOTCH = {
    "AAA": 1, "AA+": 2, "AA": 3, "AA-": 4, "A+": 5, "A": 6, "A-": 7,
    "BBB+": 8, "BBB": 9, "BBB-": 10, "BB+": 11, "BB": 12, "BB-": 13,
    "B+": 14, "B": 15, "B-": 16,
}
NOTCH_RATING = {v: k for k, v in RATING_NOTCH.items()}


def _section(ctx: ExtractionContext, heading: str, max_chars: int = 3000):
    """Return (text, offset) for the body following a heading, if present."""
    rx = re.compile(r"(?<![A-Za-z])" + loose(heading) + r"(?![A-Za-z])")
    best = None
    for m in rx.finditer(ctx.text):
        # Prefer an occurrence that reads like a section heading: the following
        # text should mention a rating-ish or sentence-starting construct.
        body = ctx.text[m.end() : m.end() + max_chars]
        if len(body) < 200:
            continue
        best = (body, m.end())
        if re.match(r"\s*(The|Each|In connection)", body):
            break
    return best


# ---------------------------------------------------------------------------
# 9. Bond insurance
# ---------------------------------------------------------------------------
@extractor("bond_insurance")
def _insurance(ctx: ExtractionContext) -> Reading:
    insured = [m for m in ctx.maturities if m.insurer]
    insurers = sorted({m.insurer for m in insured if m.insurer})
    cover_insurers = list((ctx.cover_meta or {}).get("insurers", {}).keys())  # type: ignore[union-attr]
    m = ctx.phrase("bond insurance") or ctx.phrase("insurance policy")
    if not insured and not cover_insurers:
        if m is None:
            return ctx.not_found("bond_insurance")
        return Reading(
            indicator_id="bond_insurance",
            found=True,
            display_value="No insured maturities identified in the maturity schedule",
            metrics={"any_insured": False, "insured_cusips": [], "insured_par": 0.0,
                     "insured_share": 0.0},
            evidence=ctx.evidence(m),
        )
    par = sum(x.par for x in insured)
    share = par / ctx.total_par if ctx.total_par else 0.0
    label = (
        f"{len(insured)} insured CUSIP(s) ({', '.join(insurers) or ', '.join(cover_insurers)}), "
        f"${par:,.0f} = {share:.1%} of par"
    )
    return Reading(
        indicator_id="bond_insurance",
        found=True,
        display_value=label,
        metrics={
            "any_insured": bool(insured),
            "insurers": insurers or cover_insurers,
            "insured_cusips": [x.cusip for x in insured],
            "insured_par": par,
            "insured_share": share,
        },
        evidence=ctx.evidence(m),
    )


# ---------------------------------------------------------------------------
# 10. Coupon structure (premium vs discount)
# ---------------------------------------------------------------------------
@extractor("coupon_structure")
def _coupons(ctx: ExtractionContext) -> Reading:
    if not ctx.maturities:
        return ctx.not_found("coupon_structure", "no maturity schedule parsed")
    disc = [m for m in ctx.maturities if m.is_discount]
    prem = [m for m in ctx.maturities if m.is_premium]
    disc_par = sum(m.par for m in disc)
    share = disc_par / ctx.total_par if ctx.total_par else 0.0
    prices = [m.price for m in ctx.maturities]
    coupons = sorted({round(m.coupon * 100, 3) for m in ctx.maturities})
    return Reading(
        indicator_id="coupon_structure",
        found=True,
        display_value=(
            f"coupons {', '.join(f'{c:g}%' for c in coupons)}; prices "
            f"{min(prices):.3f}-{max(prices):.3f}; {len(disc)} discount / {len(prem)} premium "
            f"CUSIPs ({share:.1%} of par at a discount)"
        ),
        metrics={
            "discount_share": share,
            "n_discount": len(disc),
            "n_premium": len(prem),
            "min_price": min(prices),
            "max_price": max(prices),
            "coupons": coupons,
            "par_weighted_price": sum(m.price * m.par for m in ctx.maturities) / ctx.total_par,
        },
    )


# ---------------------------------------------------------------------------
# 11-13. Redemption features
# ---------------------------------------------------------------------------
_CALL_DATE = re.compile(
    r"on\s+(?:or\s+after\s+)?([A-Z][a-z]+)\s+(\d{1,2}),\s*((?:19|20)\d{2})"
    r"[^.]{0,160}?(?:redemption|redeem)",
    re.IGNORECASE,
)


@extractor("optional_call")
def _optional_call(ctx: ExtractionContext) -> Reading:
    callable_par = sum(m.par for m in ctx.maturities if m.priced_to_call)
    share = callable_par / ctx.total_par if ctx.total_par else 0.0
    call_year = None
    meta_dates = (ctx.cover_meta or {}).get("call_dates") or {}
    if meta_dates:
        call_year = max(int(v) for v in meta_dates.values())  # type: ignore[union-attr]
    m = ctx.phrase("optional redemption") or ctx.search(
        r"subject\s+to\s+redemption\s+(?:prior\s+to\s+maturity\s+)?at\s+the\s+option"
    )
    if m is None and not meta_dates:
        return ctx.not_found("optional_call")
    if call_year is None:
        dm = _CALL_DATE.search(ctx.text)
        if dm:
            call_year = int(dm.group(3))
    label = (
        f"{share:.1%} of par priced to the "
        f"{'Jan 1, ' + str(call_year) if call_year else 'optional'} call date; "
        f"{sum(1 for x in ctx.maturities if x.priced_to_call)} of {len(ctx.maturities)} CUSIPs"
    )
    return Reading(
        indicator_id="optional_call",
        found=True,
        display_value=label,
        metrics={
            "callable_share": share,
            "call_year": call_year,
            "n_priced_to_call": sum(1 for x in ctx.maturities if x.priced_to_call),
        },
        evidence=ctx.evidence(m),
    )


@extractor("make_whole_call")
def _make_whole(ctx: ExtractionContext) -> Reading:
    m = ctx.phrase("make whole")
    if m is None:
        m = ctx.phrase("make-whole")
    if m is None:
        return Reading(
            indicator_id="make_whole_call",
            found=True,
            display_value="No make-whole redemption provision found",
            metrics={"has_make_whole": False, "make_whole_spread_bp": None},
        )
    spread = None
    sm = ctx.search(r"Treasury\s*Rate[^.]{0,120}?plus\s+(\d{1,3})\s*basis\s*points")
    if sm is None:
        sm = ctx.search(r"plus\s+(\d{1,3})\s*basis\s*points")
    if sm:
        spread = int(sm.group(1))
    return Reading(
        indicator_id="make_whole_call",
        found=True,
        display_value=(
            "Make-whole call present"
            + (f" at Treasury + {spread} bp" if spread is not None else "")
        ),
        metrics={"has_make_whole": True, "make_whole_spread_bp": spread},
        evidence=ctx.evidence(sm or m),
    )


@extractor("sinking_fund")
def _sinking(ctx: ExtractionContext) -> Reading:
    m = ctx.phrase("sinking fund payment") or ctx.phrase("mandatory sinking fund")
    terms = [x for x in ctx.maturities if x.kind == "Term"]
    term_par = sum(x.par for x in terms)
    if m is None and not terms:
        return ctx.not_found("sinking_fund")
    share = term_par / ctx.total_par if ctx.total_par else 0.0
    return Reading(
        indicator_id="sinking_fund",
        found=True,
        display_value=(
            f"{len(terms)} term bond(s), ${term_par:,.0f} = {share:.1%} of par"
            + ("; mandatory sinking fund redemption described" if m else "")
        ),
        metrics={
            "has_sinking_fund": bool(m),
            "n_term_bonds": len(terms),
            "term_par_share": share,
        },
        evidence=ctx.evidence(m),
    )


# ---------------------------------------------------------------------------
# 14. Size distribution by CUSIP
# ---------------------------------------------------------------------------
@extractor("size_by_maturity")
def _size_by_maturity(ctx: ExtractionContext) -> Reading:
    if not ctx.maturities:
        return ctx.not_found("size_by_maturity", "no maturity schedule parsed")
    pars = sorted(m.par for m in ctx.maturities)
    large_par = sum(m.par for m in ctx.maturities if m.par >= 50_000_000)
    small_n = sum(1 for m in ctx.maturities if m.par < 5_000_000)
    return Reading(
        indicator_id="size_by_maturity",
        found=True,
        display_value=(
            f"CUSIP par ${pars[0]:,.0f} to ${pars[-1]:,.0f}; median ${statistics.median(pars):,.0f}; "
            f"{small_n} CUSIPs under $5M; {large_par / ctx.total_par:.1%} of par in CUSIPs >= $50M"
        ),
        metrics={
            "min_cusip_par": pars[0],
            "max_cusip_par": pars[-1],
            "median_cusip_par": statistics.median(pars),
            "n_small_cusips": small_n,
            "share_par_in_large_cusips": large_par / ctx.total_par if ctx.total_par else 0.0,
        },
    )


# ---------------------------------------------------------------------------
# 15. Reoffering yields
# ---------------------------------------------------------------------------
@extractor("reoffering_yields")
def _reoffering(ctx: ExtractionContext) -> Reading:
    if not ctx.maturities:
        return ctx.not_found("reoffering_yields", "no maturity schedule parsed")
    ys = sorted(m.yield_at_issue for m in ctx.maturities)
    pw = sum(m.yield_at_issue * m.par for m in ctx.maturities) / ctx.total_par
    return Reading(
        indicator_id="reoffering_yields",
        found=True,
        display_value=(
            f"{ys[0] * 100:.3f}% to {ys[-1] * 100:.3f}%; par-weighted {pw * 100:.3f}%"
        ),
        metrics={
            "min_yield": ys[0],
            "max_yield": ys[-1],
            "par_weighted_yield": pw,
        },
    )


# ---------------------------------------------------------------------------
# 16. Denominations
# ---------------------------------------------------------------------------
@extractor("denominations")
def _denoms(ctx: ExtractionContext) -> Reading:
    m = ctx.search(
        r"denominations?\s+(?:that\s+are\s+|of\s+)?(?:integral\s+multiples?\s+of\s+)?"
        r"\$\s*([0-9][0-9,]{2,})"
    )
    if m is None:
        m = ctx.search(r"\$\s*([0-9][0-9,]{2,})\s+or\s+any\s+integral\s+multiple")
    if m is None:
        return ctx.not_found("denominations")
    denom = float(m.group(1).replace(",", ""))
    return Reading(
        indicator_id="denominations",
        found=True,
        display_value=f"Integral multiples of ${denom:,.0f}",
        metrics={"min_denom": denom},
        evidence=ctx.evidence(m),
    )


# ---------------------------------------------------------------------------
# 17. Underwriting syndicate
# ---------------------------------------------------------------------------
@extractor("underwriting_syndicate")
def _underwriting(ctx: ExtractionContext) -> Reading:
    disc = ctx.search(
        r"underwriters'?\s*discount\s+of\s+\$\s*([0-9][0-9,]*(?:\.[0-9]{2})?)"
    )
    if disc is None:
        disc = ctx.search(
            r"aggregate\s+purchase\s+price\s+of\s+\$\s*[0-9][0-9,.]*[^.]{0,120}?"
            r"discount\s+of\s+\$\s*([0-9][0-9,]*(?:\.[0-9]{2})?)"
        )
    senior = _senior_manager(ctx)
    n_uw = _count_underwriters(ctx)
    if disc is None and senior is None:
        return ctx.not_found("underwriting_syndicate")

    metrics: dict[str, object] = {"n_underwriters": n_uw, "senior_manager": senior}
    bits = []
    if senior:
        bits.append(f"senior manager {senior}")
    if n_uw:
        bits.append(f"{n_uw} firms in the syndicate")
    if disc is not None:
        amount = float(disc.group(1).replace(",", ""))
        metrics["uw_discount"] = amount
        if ctx.total_par:
            per_1000 = amount / ctx.total_par * 1000.0
            metrics["uw_discount_per_1000"] = per_1000
            bits.append(f"underwriters' discount ${amount:,.0f} (${per_1000:.2f} per $1,000)")
    return Reading(
        indicator_id="underwriting_syndicate",
        found=True,
        display_value="; ".join(bits) or "syndicate identified",
        metrics=metrics,
        evidence=ctx.evidence(disc) if disc is not None else [],
    )


# Bookrunners that lead large muni syndicates. The senior manager is printed
# alone on the first line of the cover-page dealer block.
_SENIOR_MANAGER_RX = re.compile(
    r"\b(J\.?\s?P\.?\s*Morgan|Morgan\s+Stanley|BofA\s+(?:Merrill\s+Lynch|Securities)|"
    r"Bank\s+of\s+America|Citigroup|Goldman\s+Sachs|Wells\s+Fargo|Raymond\s+James|"
    r"RBC\s+Capital\s+Markets|Barclays|Jefferies|Siebert\s+Williams\s+Shank|Stifel|"
    r"Piper\s+Sandler|Piper\s+Jaffray|UBS|Loop\s+Capital\s+Markets|Ramirez)\b",
    re.IGNORECASE,
)

_CANON_MANAGER = {
    "jpmorgan": "J.P. Morgan",
    "piperjaffray": "Piper Jaffray",
    "pipersandler": "Piper Sandler",
    "bofasecurities": "BofA Securities",
    "bofamerrilllynch": "BofA Merrill Lynch",
    "rbccapitalmarkets": "RBC Capital Markets",
    "ubs": "UBS",
}


def _senior_manager(ctx: ExtractionContext) -> str | None:
    if not ctx.doc.pages:
        return None
    m = _SENIOR_MANAGER_RX.search(ctx.doc.pages[0].text)
    if m is None:
        return None
    raw = re.sub(r"\s+", " ", m.group(1)).strip()
    key = re.sub(r"[^a-z0-9]", "", raw.lower())
    return _CANON_MANAGER.get(key, raw)


# Tokens that end a dealer's legal name on the cover page. Official statements
# print the syndicate in small caps, which pypdf renders with inconsistent case,
# so matching is case-insensitive and the resulting count is approximate.
_UW_SUFFIX = re.compile(
    r"(?:L\.?\s?L\.?\s?C\.?|Inc\.|Incorporated|LLP|&\s*Co\.|&\s*Company|Company|"
    r"L\.\s?P\.)(?=[\s,]|$)",
    re.IGNORECASE,
)
_UW_BLOCK_END = re.compile(r"Dated\s+[A-Z][a-z]+\s+\d{1,2},\s*(?:19|20)\d{2}", re.IGNORECASE)


def _syndicate_block(cover_raw: str) -> str | None:
    """Isolate the dealer list printed at the foot of the cover page.

    It sits between the last sentence of the cover text and the "Dated <date>."
    line, with the senior manager alone on the first line.
    """
    end = _UW_BLOCK_END.search(cover_raw)
    tail = cover_raw[: end.start()] if end else cover_raw
    # The senior manager is printed alone on the first line of the block.
    senior = _SENIOR_MANAGER_RX.search(tail)
    if senior is None:
        return None
    return tail[senior.start() :]


def _count_underwriters(ctx: ExtractionContext) -> int | None:
    """Approximate the syndicate size from the cover-page dealer list."""
    if not ctx.doc.pages:
        return None
    block = _syndicate_block(ctx.doc.pages[0].raw)
    if not block:
        return None
    # Put a break after every legal-name suffix, then also break on the wide
    # gaps the typesetter uses between columns.
    marked = _UW_SUFFIX.sub(lambda m: m.group(0) + "\x00", block)
    segments: list[str] = []
    for line in marked.splitlines():
        for chunk in re.split(r"\x00|\s{2,}", line):
            chunk = chunk.strip(" .,;\u2010-")
            # A real name has a pronounceable word in it; stray "l.l.C." tails
            # left behind by the split do not.
            if re.search(r"[A-Za-z]{3,}", chunk):
                segments.append(re.sub(r"\s+", " ", chunk).lower())
    return len(segments) or None


# ---------------------------------------------------------------------------
# 18. Retail distribution agreements
# ---------------------------------------------------------------------------
_RETAIL_PLATFORMS = [
    "Charles Schwab", "LPL Financial", "TD Ameritrade", "Fidelity", "Edward Jones",
    "Janney", "Raymond James", "Commonwealth Financial", "GMS Group", "Stifel",
    "Rockfleet", "Oppenheimer", "Wells Fargo Advisors",
]


@extractor("retail_distribution")
def _retail(ctx: ExtractionContext) -> Reading:
    m = (
        ctx.phrase("retail distribution")
        or ctx.phrase("dealer agreement")
        or ctx.phrase("third-party distribution agreement")
        or ctx.phrase("distribution agreement")
    )
    platforms = sorted({p for p in _RETAIL_PLATFORMS if loose_re(p).search(ctx.text)})
    retail_order = bool(ctx.phrase("retail order period"))
    if m is None and not platforms:
        return Reading(
            indicator_id="retail_distribution",
            found=True,
            display_value="No retail distribution agreement identified",
            metrics={"has_retail_distribution": False, "retail_platforms": [],
                     "retail_order_period": retail_order},
        )
    return Reading(
        indicator_id="retail_distribution",
        found=True,
        display_value=(
            "Retail distribution agreements present"
            + (f"; platforms: {', '.join(platforms)}" if platforms else "")
            + ("; retail order period" if retail_order else "")
        ),
        metrics={
            "has_retail_distribution": True,
            "retail_platforms": platforms,
            "n_retail_platforms": len(platforms),
            "retail_order_period": retail_order,
        },
        evidence=ctx.evidence(m),
    )


# ---------------------------------------------------------------------------
# 19. Sources and uses
# ---------------------------------------------------------------------------
# Row labels in a sources-and-uses table. Statements lay the table out with one
# column per series and a total column, so we capture the whole run of figures
# on the row and take the last one.
_USE_LABELS = {
    "project_fund": r"(?:Deposit\s+to\s+)?(?:the\s+)?(?:Project\s+(?:Fund|Account)|"
                    r"Construction\s+(?:Fund|Account))",
    "reserve_fund": r"(?:Deposit\s+to\s+)?(?:the\s+)?[A-Za-z ]{0,24}?"
                    r"(?:Debt\s+Service\s+Reserve|Reserve\s+Sub-?Fund|Reserve\s+Requirement)"
                    r"[A-Za-z \-]{0,16}",
    "capitalized_interest": r"Capitalized\s+Interest",
    "costs_of_issuance": r"Costs?\s+(?:and\s+Expenses\s+)?of\s+Issuance",
    "refunding": r"(?:Deposit\s+to\s+)?(?:Defease|Refund)\w*\s+(?:the\s+)?Refunded\s+Bonds",
    "repay_notes": r"(?:Deposit\s+to\s+)?Repay\s+[A-Za-z ]{0,30}Notes",
}

# A run of currency figures following a row label. Empty columns are printed as
# a dash, and justified text sometimes splits the cents ("5,187,649. 91").
_FIGURE = r"[0-9][0-9,]{4,}(?:\.\s?[0-9]{2})?"
_RUN_ITEM = r"(?:\s*\$?\s*(?:" + _FIGURE + r"|-)\s*\$?)"
_FIGURE_RUN = re.compile(r"\$?\s*(" + _FIGURE + r")\s*\$?")


def _row_total(text: str, label_pattern: str) -> tuple[float, re.Match[str]] | None:
    """Return the total figure on the row labelled by *label_pattern*.

    In a multi-series table the final column is the total and in a single-column
    table the only figure is the total, so in both the total is the largest
    figure on the row. Taking the maximum rather than the last also survives a
    column mangled by the PDF's justification ("45,101,0 86.42").
    """
    rx = re.compile(label_pattern + r"(?P<run>" + _RUN_ITEM + r"+)", re.IGNORECASE)
    best: tuple[float, re.Match[str]] | None = None
    for m in rx.finditer(text):
        figures = [
            float(re.sub(r"[,\s]", "", x)) for x in _FIGURE_RUN.findall(m.group("run"))
        ]
        if not figures:
            continue
        total = max(figures)
        if best is None or total > best[0]:
            best = (total, m)
    return best


@extractor("sources_uses")
def _sources_uses(ctx: ExtractionContext) -> Reading:
    # Confine the search to the sources-and-uses table: elsewhere in the
    # statement the same row labels appear in balance-sheet tables stated in
    # thousands, which would be read as tiny amounts. "USES OF FUNDS" also
    # appears in the table of contents, so try every occurrence and keep the
    # window that actually yields table rows.
    anchors = ctx.finditer(loose("uses of funds")) or ctx.finditer(loose("plan of finance"))
    candidates = [(ctx.text[a.start() : a.start() + 3000], a.start()) for a in anchors]
    candidates.append((ctx.text, 0))  # last resort: the whole statement

    uses: dict[str, float] = {}
    evidence: list[Evidence] = []
    base = 0
    for window, base in candidates:
        uses, evidence = {}, []
        for key, label in _USE_LABELS.items():
            hit = _row_total(window, label)
            if hit is None:
                continue
            total, m = hit
            uses[key] = total
            if len(evidence) < 2:
                page = ctx.doc.page_for_offset(base + m.start())
                evidence.append(Evidence(page=page, quote=snippet(window, m.start(), m.end(), 60)))
        if len(uses) >= 2:
            break
    anchor = anchors[0] if anchors else None

    premium = None
    pm = ctx.search(r"net\s+original\s+issue\s+premium\s+of\s+\$\s*([0-9][0-9,]*(?:\.[0-9]{2})?)")
    if pm:
        premium = float(pm.group(1).replace(",", ""))
    if not uses and anchor is None:
        return ctx.not_found("sources_uses")

    total_sources = ctx.total_par + (premium or 0.0)
    project = uses.get("project_fund", 0.0)
    cushion = uses.get("reserve_fund", 0.0) + uses.get("capitalized_interest", 0.0)
    bits = [f"{k.replace('_', ' ')} ${v:,.0f}" for k, v in uses.items()]
    return Reading(
        indicator_id="sources_uses",
        found=True,
        display_value=(
            (f"net premium ${premium:,.0f}; " if premium else "") + "; ".join(bits)
        ) or "sources and uses located",
        metrics={
            "uses": uses,
            "net_premium": premium,
            "total_sources": total_sources,
            "new_money_share": (project / total_sources) if total_sources else None,
            "reserve_plus_capi_share": (cushion / total_sources) if total_sources else None,
        },
        evidence=evidence or ctx.evidence(anchor),
    )


# ---------------------------------------------------------------------------
# 20. Rate covenant / coverage requirement
# ---------------------------------------------------------------------------
@extractor("rate_covenant")
def _rate_covenant(ctx: ExtractionContext) -> Reading:
    anchor = ctx.phrase("rate covenant") or ctx.phrase("coverage requirement")
    values: list[float] = []
    ev: list[Evidence] = []
    patterns = [
        r"(?:from\s+)?(?:current\s+)?([12]\.\d{2})\s*x\s+coverage\s+to\s+([12]\.\d{2})\s*x",
        r"([12]\.\d{2})\s*(?:x|times)\s+(?:the\s+)?(?:aggregate\s+)?[Dd]ebt\s+[Ss]ervice",
        r"at\s+least\s+([12]\.\d{2})\s*(?:x|times)",
        r"equal\s+to\s+at\s+least\s+([12]\.\d{2})",
    ]
    for pat in patterns:
        for m in ctx.finditer(pat):
            for g in m.groups():
                if g:
                    values.append(float(g))
            if not ev:
                ev = ctx.evidence(m, 180)
        if values:
            break
    if not values:
        if anchor is None:
            return ctx.not_found("rate_covenant")
        return Reading(
            indicator_id="rate_covenant",
            found=True,
            display_value="Rate covenant described; coverage multiple not parsed",
            metrics={},
            evidence=ctx.evidence(anchor),
            note="covenant text found but no numeric coverage requirement parsed",
        )
    final = max(values)
    return Reading(
        indicator_id="rate_covenant",
        found=True,
        display_value=(
            f"Coverage requirement {min(values):.2f}x rising to {final:.2f}x"
            if len(set(values)) > 1
            else f"Coverage requirement {final:.2f}x"
        ),
        metrics={"coverage_covenant": final, "coverage_initial": min(values),
                 "coverage_values": sorted(set(values))},
        evidence=ev,
    )


# ---------------------------------------------------------------------------
# 21. Historical coverage
# ---------------------------------------------------------------------------
# A coverage table prints the label then one ratio per year.
_COVERAGE_ROW = re.compile(
    r"COVERAGE\s+RATIO[^0-9]{0,40}(?P<run>(?:\s*[0-9]\.[0-9]{2}\s*%?)+)",
    re.IGNORECASE,
)
_COVERAGE_SENTENCE = re.compile(
    r"(?:debt\s+service\s+)?coverage[^.]{0,120}?\b([0-9]\.[0-9]{2})\s*(?:x|times)",
    re.IGNORECASE,
)


@extractor("historical_coverage")
def _hist_coverage(ctx: ExtractionContext) -> Reading:
    # Prefer an explicit coverage-ratio row in the statistical appendix.
    best: list[float] = []
    best_match: re.Match[str] | None = None
    for m in _COVERAGE_ROW.finditer(ctx.text):
        ratios = [float(x) for x in re.findall(r"[0-9]\.[0-9]{2}", m.group("run"))]
        ratios = [r for r in ratios if 0.5 <= r <= 9.99]
        if len(ratios) > len(best):
            best, best_match = ratios, m

    if not best:
        # Fall back to a sentence stating a coverage multiple.
        sentence = [float(x) for x in _COVERAGE_SENTENCE.findall(ctx.text)]
        sentence = [r for r in sentence if 0.5 <= r <= 9.99]
        if sentence:
            best = sentence[:8]
            best_match = _COVERAGE_SENTENCE.search(ctx.text)

    anchor = ctx.phrase("debt service coverage") or ctx.phrase("coverage ratio")
    if not best:
        if anchor is None:
            return ctx.not_found("historical_coverage")
        return Reading(
            indicator_id="historical_coverage",
            found=True,
            display_value="Coverage discussion found; no ratio series parsed",
            metrics={},
            evidence=ctx.evidence(anchor),
            note="no numeric coverage series parsed",
        )

    latest = best[-1]
    return Reading(
        indicator_id="historical_coverage",
        found=True,
        display_value=(
            f"Reported senior-lien coverage {min(best):.2f}x-{max(best):.2f}x "
            f"over {len(best)} periods (most recent {latest:.2f}x)"
        ),
        metrics={
            "dscr_actual": statistics.median(best),
            "dscr_latest": latest,
            "dscr_min": min(best),
            "dscr_series": best,
        },
        evidence=ctx.evidence(best_match or anchor, 200),
    )


# ---------------------------------------------------------------------------
# 22. Airline use and lease agreements
# ---------------------------------------------------------------------------
@extractor("airline_agreements")
def _airline_agreements(ctx: ExtractionContext) -> Reading:
    m = ctx.phrase("airline use and lease agreement") or ctx.phrase("use and lease agreement")
    if m is None:
        return ctx.not_found("airline_agreements")
    residual = bool(
        ctx.phrase("residual")
        or ctx.search(r"rates\s+and\s+charges[^.]{0,200}(?:sufficient\s+to\s+meet|cover)")
    )
    eff = ctx.search(
        r"[Uu]se\s+and\s+[Ll]ease\s+Agreements[^.]{0,120}?effective\s+"
        r"([A-Z][a-z]+\s+\d{1,2},\s*(?:19|20)\d{2})"
    )
    expiry = ctx.search(r"[Ee]xpir\w+[^.]{0,80}?((?:19|20)\d{2})")
    return Reading(
        indicator_id="airline_agreements",
        found=True,
        display_value=(
            "Airline use and lease agreements in place"
            + (f", effective {eff.group(1)}" if eff else "")
            + ("; residual / cost-recovery rate setting" if residual else "")
        ),
        metrics={
            "residual_agreement": residual,
            "agreement_effective": eff.group(1) if eff else None,
            "agreement_expiry_year": int(expiry.group(1)) if expiry else None,
        },
        evidence=ctx.evidence(eff or m),
    )


# ---------------------------------------------------------------------------
# 23. Customer / airline concentration
# ---------------------------------------------------------------------------
@extractor("airline_concentration")
def _concentration(ctx: ExtractionContext) -> Reading:
    """Per-carrier share of enplanements.

    Statements give both per-carrier shares ("United Airlines ... accounted for
    45.0 percent") and a combined figure ("United and American ... together
    accounted for approximately 80.5%"). Only the per-carrier sentences are
    usable, so any subject naming two carriers is skipped.
    """
    pattern = re.compile(
        r"\b(?P<subject>(?:[A-Z][a-z]+\s+){0,2}[A-Z][a-z]*\s*"
        r"(?:Airlines?|Air\s*Lines?|Airways))"
        r"(?P<mid>[^.]{0,140}?)accounted\s+for\s+(?:approximately\s+)?"
        r"(?P<pct>[0-9]{1,2}(?:\.[0-9])?)\s*(?:percent|%)",
        re.IGNORECASE,
    )
    shares: dict[str, float] = {}
    names: dict[str, str] = {}
    first: re.Match[str] | None = None
    combined: float | None = None
    for m in pattern.finditer(ctx.text):
        name = re.sub(r"\s+", " ", m.group("subject")).strip()
        context = name + m.group("mid")
        pct = float(m.group("pct")) / 100.0
        if re.search(r"\btogether\b|\band\b\s+[A-Z][A-Za-z]*\s+Airlines?", context, re.I):
            combined = max(combined or 0.0, pct)
            continue
        # Kerning noise splits words ("Uni ted Airlines"); key on the squeezed name.
        key = squeeze(name).lower()
        if key in _NOT_A_CARRIER:
            continue
        if key not in shares:
            shares[key] = pct
            names[key] = _tidy_carrier(name)
            first = first or m
    if not shares and combined is None:
        return ctx.not_found("airline_concentration")

    pretty = {names[k]: v for k, v in shares.items()}
    top = sorted(pretty.items(), key=lambda kv: -kv[1])[:2]
    top2 = sum(v for _, v in top)
    if combined is not None and (not top or combined > top2):
        # A combined disclosure is the better estimate of two-carrier exposure.
        top2 = combined
    label = "; ".join(f"{k} {v:.1%}" for k, v in top) or "combined carrier share"
    if combined is not None:
        label += f" (top 2 combined = {combined:.1%} as disclosed)"
    elif top:
        label += f" (top 2 = {top2:.1%})"
    return Reading(
        indicator_id="airline_concentration",
        found=True,
        display_value=label,
        metrics={"top2_share": top2, "carrier_shares": pretty,
                 "combined_disclosed": combined,
                 "top_carrier": top[0][0] if top else None},
        evidence=ctx.evidence(first, 180),
    )


# Phrases that look like a carrier name but are not one.
_NOT_A_CARRIER = {
    "theairlines", "theairline", "anairline", "majorairlines", "otherairlines",
    "signatoryairlines", "certainairlines", "suchairlines", "theseairlines",
    "domesticairlines", "foreignairlines", "allairlines", "airlines", "airline",
    "theairlineindustry", "usairlines", "u.s.airlines", "connectingairlines",
}


def _tidy_carrier(name: str) -> str:
    """Repair kerning splits in a carrier name ("Uni ted Airlines")."""
    cleaned = re.sub(r"\s+", " ", name).strip()
    for canon in ("United Airlines", "American Airlines", "Delta Air Lines",
                  "Southwest Airlines", "Spirit Airlines", "JetBlue Airways",
                  "Alaska Airlines", "Frontier Airlines", "Allegiant Air"):
        if squeeze(cleaned).lower() == squeeze(canon).lower():
            return canon
    return cleaned


# ---------------------------------------------------------------------------
# 24. Passenger traffic
# ---------------------------------------------------------------------------
# Traffic tables print an explicit compound annual growth rate block, which is
# more reliable than deriving a rate from two sentences.
_CAGR_BLOCK = re.compile(
    r"COMPOUND\s+ANNUAL\s+GROWTH\s+RATE(?P<body>(?:\s*(?:19|20)\d{2}\s*-\s*(?:19|20)\d{2}"
    r"(?:\s*-?[0-9]+(?:\.[0-9])?\s*%)+)+)",
    re.IGNORECASE,
)
_CAGR_ROW = re.compile(
    r"((?:19|20)\d{2})\s*-\s*((?:19|20)\d{2})((?:\s*-?[0-9]+(?:\.[0-9])?\s*%)+)"
)
_ENPLANEMENTS = re.compile(
    r"(?:record\s+high\s+of\s+)?approximately\s+([0-9]{1,3}(?:\.[0-9])?)\s*million\s+"
    r"(?:total\s+)?enplaned\s+passengers\s+in\s+((?:19|20)\d{2})",
    re.IGNORECASE,
)
_OD_SHARE = re.compile(
    r"(?:percent|share)\s+of\s+originating\s+passengers.{0,80}?"
    r"to\s+([0-9]{1,2}(?:\.[0-9])?)\s*(?:percent|%)",
    re.IGNORECASE,
)
_OD_SHARE_ALT = re.compile(
    r"([0-9]{1,2}(?:\.[0-9])?)\s*(?:percent|%)\s+(?:of\s+)?(?:total\s+)?"
    r"(?:enplaned\s+passengers\s+)?(?:were\s+)?origin",
    re.IGNORECASE,
)


@extractor("passenger_traffic")
def _traffic(ctx: ExtractionContext) -> Reading:
    m = _ENPLANEMENTS.search(ctx.text)
    if m is None:
        return ctx.not_found("passenger_traffic")
    latest = float(m.group(1))
    latest_year = int(m.group(2))

    # Prefer the statement's own CAGR table; the longest period is the headline
    # growth rate and the last column of each row is total enplanements.
    cagr = None
    cagr_period = None
    block = _CAGR_BLOCK.search(ctx.text)
    if block:
        spans: list[tuple[int, int, float]] = []
        for row in _CAGR_ROW.finditer(block.group("body")):
            pcts = [float(x) for x in re.findall(r"-?[0-9]+(?:\.[0-9])?", row.group(3))]
            if pcts:
                spans.append((int(row.group(1)), int(row.group(2)), pcts[-1] / 100.0))
        if spans:
            y0, y1, rate = max(spans, key=lambda s: s[1] - s[0])
            cagr, cagr_period = rate, f"{y0}-{y1}"

    if cagr is None:
        # Fall back to deriving a rate from the record-high and prior-low figures.
        low = ctx.search(r"low\s+in\s+((?:19|20)\d{2})\s+of\s+([0-9]{1,3}(?:\.[0-9])?)\s*million")
        if low:
            y0, v0 = int(low.group(1)), float(low.group(2))
            if latest_year > y0 and v0 > 0:
                cagr = (latest / v0) ** (1.0 / (latest_year - y0)) - 1.0
                cagr_period = f"{y0}-{latest_year} (from cycle low)"

    od = _OD_SHARE.search(ctx.text) or _OD_SHARE_ALT.search(ctx.text)
    od_share = float(od.group(1)) / 100.0 if od else None

    return Reading(
        indicator_id="passenger_traffic",
        found=True,
        display_value=(
            f"{latest:.1f}M enplaned passengers in {latest_year}"
            + (f"; CAGR {cagr:.1%} ({cagr_period})" if cagr is not None else "")
            + (f"; originating (O&D) share {od_share:.1%}" if od_share else "")
        ),
        metrics={
            "enplanements_latest": latest * 1e6,
            "enplanements_year": latest_year,
            "enplanement_cagr": cagr,
            "cagr_period": cagr_period,
            "od_share": od_share,
        },
        evidence=ctx.evidence(m, 180),
    )


# ---------------------------------------------------------------------------
# 25. Cost per enplaned passenger
# ---------------------------------------------------------------------------
@extractor("cost_per_enplanement")
def _cpe(ctx: ExtractionContext) -> Reading:
    m = ctx.search(
        r"[Cc]ost\s+per\s+enplaned\s+passenger[^0-9$]{0,80}?\$?\s*([0-9]{1,3}\.[0-9]{2})"
    )
    if m is None:
        m = ctx.search(r"[Cc]ost\s+per\s+enplaned\s+passenger[^0-9]{0,80}?([0-9]{1,3}\.[0-9]{2})\s*\$")
    if m is None:
        return ctx.not_found("cost_per_enplanement")
    cpe = float(m.group(1))
    return Reading(
        indicator_id="cost_per_enplanement",
        found=True,
        display_value=f"${cpe:.2f} per enplaned passenger",
        metrics={"cpe": cpe},
        evidence=ctx.evidence(m, 140),
    )


# ---------------------------------------------------------------------------
# 26. Leverage
# ---------------------------------------------------------------------------
_DEBT_PER_ENP = re.compile(
    r"Debt\s+per\s+enplanement(?P<run>(?:\s*\$?\s*[0-9]{2,4}\s*\$?)+)",
    re.IGNORECASE,
)


@extractor("leverage")
def _leverage(ctx: ExtractionContext) -> Reading:
    m = _DEBT_PER_ENP.search(ctx.text)
    if m is None:
        return ctx.not_found("leverage")
    # The row is a ten-year series; the final column is the most recent year.
    vals = [int(x) for x in re.findall(r"[0-9]{2,4}", m.group("run"))]
    vals = [v for v in vals if 20 <= v <= 5000]
    if not vals:
        return ctx.not_found("leverage")
    latest = vals[-1]
    return Reading(
        indicator_id="leverage",
        found=True,
        display_value=(
            f"Debt per enplanement ${latest:,.0f}"
            + (f" (from ${vals[0]:,.0f} over {len(vals)} years)" if len(vals) > 1 else "")
        ),
        metrics={
            "debt_per_enplanement": float(latest),
            "debt_per_enplanement_start": float(vals[0]),
            "debt_per_enplanement_series": vals,
        },
        evidence=ctx.evidence(m, 60),
    )


# ---------------------------------------------------------------------------
# 27. Future capital programme
# ---------------------------------------------------------------------------
@extractor("capital_program")
def _capital_program(ctx: ExtractionContext) -> Reading:
    m = ctx.search(
        r"(?:total\s+)?(?:Airport\s+)?[Cc]apital\s+(?:Program|Programme|Improvement\s+Program)"
        r"[^.]{0,160}?(?:totals?|approximately)\s+(?:approximately\s+)?\$\s*"
        r"([0-9]{1,3}(?:\.[0-9])?)\s*billion"
    )
    if m is None:
        m = ctx.search(
            r"[Cc]apital\s+(?:Program|Programme)[^.]{0,120}?\$\s*([0-9]{1,3}(?:\.[0-9])?)\s*billion"
        )
    if m is None:
        return ctx.not_found("capital_program")
    total = float(m.group(1)) * 1e9
    remaining = None
    rm = ctx.search(
        r"\$\s*([0-9]{1,3}(?:\.[0-9])?)\s*billion\s+remaining\s+to\s+be\s+funded"
    )
    if rm:
        remaining = float(rm.group(1)) * 1e9
    return Reading(
        indicator_id="capital_program",
        found=True,
        display_value=(
            f"Capital programme ${total / 1e9:.1f}B"
            + (f", ${remaining / 1e9:.1f}B remaining to be funded" if remaining else "")
        ),
        metrics={
            "capital_program": total,
            "capital_program_remaining": remaining,
            "capital_program_to_par": (total / ctx.total_par) if ctx.total_par else None,
        },
        evidence=ctx.evidence(m, 180),
    )


# ---------------------------------------------------------------------------
# 28. Continuing disclosure record
# ---------------------------------------------------------------------------
@extractor("disclosure_record")
def _disclosure(ctx: ExtractionContext) -> Reading:
    anchor = ctx.phrase("continuing disclosure")
    if anchor is None:
        return ctx.not_found("disclosure_record")
    failure_pat = re.compile(
        r"fail(?:ed|ure)\s+to\s+(?:timely\s+)?file|not\s+filed\s+on\s+a\s+timely\s+basis|"
        r"failure\s+to\s+file\s+on\s+a\s+timely\s+basis|did\s+not\s+(?:timely\s+)?file",
        re.IGNORECASE,
    )
    lapses = len(failure_pat.findall(ctx.text))
    compliant = bool(
        ctx.search(r"has\s+(?:not\s+failed|complied)\s+[^.]{0,100}(?:material\s+respects|timely)")
    )
    label = (
        f"{lapses} reference(s) to late or missed filings"
        if lapses
        else ("No continuing-disclosure failures disclosed" if compliant else
              "Continuing disclosure undertaking described; no failures found")
    )
    first = failure_pat.search(ctx.text)
    return Reading(
        indicator_id="disclosure_record",
        found=True,
        display_value=label,
        metrics={"disclosure_lapses": float(lapses), "compliance_statement": compliant},
        evidence=ctx.evidence(first or anchor, 180),
    )


# ---------------------------------------------------------------------------
# 29. Parent-government pension / fiscal stress
# ---------------------------------------------------------------------------
@extractor("pension_exposure")
def _pension(ctx: ExtractionContext) -> Reading:
    anchor = (
        ctx.phrase("unfunded actuarial accrued liability")
        or ctx.phrase("unfunded liabilit")
        or ctx.phrase("retirement funds")
        or ctx.phrase("pension")
    )
    if anchor is None:
        return ctx.not_found("pension_exposure")
    stress_pat = re.compile(
        r"significant\s+unfunded|underfunded|low\s+funded\s+ratio|funded\s+ratio\s+of\s+"
        r"(?:approximately\s+)?[1-5]?[0-9](?:\.[0-9])?\s*(?:percent|%)|"
        r"unfunded\s+actuarial\s+accrued\s+liabilit",
        re.IGNORECASE,
    )
    hits = stress_pat.findall(ctx.text)
    ratio = ctx.search(r"funded\s+ratio\s+of\s+(?:approximately\s+)?([0-9]{1,3}(?:\.[0-9])?)\s*(?:percent|%)")
    legally_separate = bool(
        ctx.search(r"(?:Revenues?|revenues)[^.]{0,160}not[^.]{0,80}general\s+funds?")
        or ctx.phrase("are not general funds of the city")
    )
    return Reading(
        indicator_id="pension_exposure",
        found=True,
        display_value=(
            ("Parent-government pension stress disclosed" if hits else "Pension disclosure present, no stress language")
            + (f"; funded ratio {ratio.group(1)}%" if ratio else "")
            + ("; enterprise revenues stated to be legally separate" if legally_separate else "")
        ),
        metrics={
            "pension_stress_flagged": bool(hits),
            "pension_mentions": len(hits),
            "funded_ratio": float(ratio.group(1)) / 100.0 if ratio else None,
            "revenues_legally_separate": legally_separate,
        },
        evidence=ctx.evidence(stress_pat.search(ctx.text) or anchor, 180),
    )


# ---------------------------------------------------------------------------
# 30. Global clearance
# ---------------------------------------------------------------------------
@extractor("global_clearance")
def _clearance(ctx: ExtractionContext) -> Reading:
    dtc = bool(ctx.phrase("Depository Trust Company") or ctx.phrase("DTC"))
    euroclear = bool(ctx.phrase("Euroclear"))
    clearstream = bool(ctx.phrase("Clearstream"))
    isins = sum(1 for m in ctx.maturities if m.isin)
    if not (dtc or euroclear or clearstream or isins):
        return ctx.not_found("global_clearance")
    venues = [v for v, ok in (("DTC", dtc), ("Euroclear", euroclear), ("Clearstream", clearstream)) if ok]
    m = ctx.phrase("Euroclear") or ctx.phrase("Depository Trust Company")
    return Reading(
        indicator_id="global_clearance",
        found=True,
        display_value=(
            f"Book-entry via {', '.join(venues)}"
            + (f"; ISINs on {isins} of {len(ctx.maturities)} CUSIPs" if isins else "")
        ),
        metrics={
            "global_clearance": bool(euroclear or clearstream),
            "venues": venues,
            "n_isin": isins,
        },
        evidence=ctx.evidence(m),
    )


# ---------------------------------------------------------------------------
# 31. Pricing and delivery dates
# ---------------------------------------------------------------------------
_MONTH_NAMES = (
    "January|February|March|April|May|June|July|August|September|October|November|December"
)


@extractor("pricing_dates")
def _dates(ctx: ExtractionContext) -> Reading:
    os_date = None
    delivery = None
    m_os = ctx.search(r"Dated\s+(" + _MONTH_NAMES + r")\s+(\d{1,2}),\s*((?:19|20)\d{2})")
    if m_os:
        os_date = _mk_date(m_os.group(1), m_os.group(2), m_os.group(3))
    m_del = ctx.search(
        r"(?:delivery|delivered)[^.]{0,160}?on\s+or\s+about\s+("
        + _MONTH_NAMES
        + r")\s+(\d{1,2}),\s*((?:19|20)\d{2})"
    )
    if m_del:
        delivery = _mk_date(m_del.group(1), m_del.group(2), m_del.group(3))
    # New issues often skip the first short interest period, which changes the
    # coupon schedule used to price the front of the curve.
    first_coupon = None
    m_first = ctx.search(
        r"commencing\s+(" + _MONTH_NAMES + r")\s+(\d{1,2}),\s*((?:19|20)\d{2})"
    )
    if m_first:
        first_coupon = _mk_date(m_first.group(1), m_first.group(2), m_first.group(3))

    if os_date is None and delivery is None and first_coupon is None:
        return ctx.not_found("pricing_dates")
    return Reading(
        indicator_id="pricing_dates",
        found=True,
        display_value=(
            (f"OS dated {os_date.isoformat()}" if os_date else "")
            + ("; " if os_date and delivery else "")
            + (f"delivery on or about {delivery.isoformat()}" if delivery else "")
            + (f"; first coupon {first_coupon.isoformat()}" if first_coupon else "")
        ),
        metrics={
            "os_date": os_date,
            "delivery_date": delivery,
            "first_coupon_date": first_coupon,
            "pricing_month": os_date.month if os_date else None,
            "year_end_pricing": bool(os_date and os_date.month in (11, 12)),
        },
        evidence=ctx.evidence(m_del or m_os),
    )


def _mk_date(month: str, day: str, year: str) -> dt.date | None:
    months = {
        name.lower(): i for i, name in enumerate(_MONTH_NAMES.split("|"), start=1)
    }
    try:
        return dt.date(int(year), months[month.lower()], int(day))
    except (KeyError, ValueError):  # pragma: no cover - malformed date
        return None


# ---------------------------------------------------------------------------
def extract_all(ctx: ExtractionContext, indicator_ids: list[str]) -> list[Reading]:
    """Run every registered extractor for the ids in the framework."""
    out: list[Reading] = []
    for ind_id in indicator_ids:
        fn = _REGISTRY.get(ind_id)
        if fn is None:
            out.append(Reading(indicator_id=ind_id, found=False,
                               display_value="no extractor registered",
                               note="no extractor registered for this indicator"))
            continue
        try:
            out.append(fn(ctx))
        except Exception as exc:  # pragma: no cover - defensive
            out.append(
                Reading(indicator_id=ind_id, found=False,
                        display_value="extraction error",
                        note=f"{type(exc).__name__}: {exc}")
            )
    return out


def registered_ids() -> list[str]:
    return sorted(_REGISTRY)
