"""Parse the maturity schedule from an official statement's inside cover pages.

Muni official statements present the maturity schedule in two shapes:

*Serial maturities* are a table, one row per year::

    2030 1,030,000 5.000 112.889t 3.470 167593K27 US167593K272

*Term bonds* are prose lines::

    $115,070,000 Term Bond Due January 1, 2043tt; Interest Rate: 4.00%;
    Price: 95.963%; Yield: 4.270%; CUSIP+: 167593L42; ISIN+: US167593L429

Both carry dagger markers whose meaning is defined in the page footnotes --
typically "priced to the optional redemption date" and "insured by <insurer>".
We read those footnotes rather than hard-coding the convention.
"""

from __future__ import annotations

import re
from datetime import date

from .models import Document, Maturity
from .textutils import loose_re

# Dagger-like glyphs used for footnote markers on cover pages.
DAGGERS = "†‡*#+§"

_CUSIP = r"[0-9A-Z]{6}[0-9A-Z]{2,3}"

# One serial-maturity row. Amount may or may not carry a dollar sign; the price
# and yield may carry trailing footnote daggers.
_SERIAL_ROW = re.compile(
    r"(?P<year>(?:19|20)\d{2})\s+"
    r"\$?\s*(?P<amount>[0-9][0-9,]{2,})\s+"
    r"(?P<coupon>[0-9]+\.[0-9]+)\s*%?\s*"
    r"(?P<price>[0-9]{1,3}\.[0-9]+)\s*%?\s*(?P<pmark>[" + DAGGERS + r"]*)\s*"
    r"(?P<yield>[0-9]+\.[0-9]+)\s*%?\s*(?P<ymark>[" + DAGGERS + r"]*)\s*"
    r"(?P<cusip>" + _CUSIP + r")"
    r"(?:\s*(?P<isin>US[0-9A-Z]{9,12}))?",
    re.IGNORECASE,
)

# A term-bond line. Fields are labelled, so we read them by name.
_TERM_LINE = re.compile(
    r"\$\s*(?P<amount>[0-9][0-9,]{2,})\s+"
    r"Term\s*Bonds?\s+Due\s+(?P<month>[A-Za-z]+)\s*(?P<day>\d{1,2})?,?\s*"
    r"(?P<year>(?:19|20)\d{2})\s*(?P<ymark>[" + DAGGERS + r"]*)\s*;?"
    r"(?P<body>.{0,400}?)"
    r"CUSIP\s*[" + DAGGERS + r"]*\s*:?\s*(?P<cusip>" + _CUSIP + r")",
    re.IGNORECASE | re.DOTALL,
)

_RATE_IN_BODY = re.compile(r"Interest\s*Rate\s*:?\s*([0-9]+\.[0-9]+)\s*%?", re.I)
_PRICE_IN_BODY = re.compile(
    r"Price\s*:?\s*([0-9]{1,3}\.[0-9]+)\s*%?\s*([" + DAGGERS + r"]*)", re.I
)
_YIELD_IN_BODY = re.compile(
    r"Yield\s*:?\s*([0-9]+\.[0-9]+)\s*%?\s*([" + DAGGERS + r"]*)", re.I
)
_ISIN_IN_BODY = re.compile(r"ISIN\s*[" + DAGGERS + r"]*\s*:?\s*(US?[0-9A-Z]{9,12})", re.I)

_MONTHS = {
    m.lower(): i
    for i, m in enumerate(
        [
            "January", "February", "March", "April", "May", "June",
            "July", "August", "September", "October", "November", "December",
        ],
        start=1,
    )
}

# Series heading, e.g. "SERIES 2018A (AMT)" / "Series 2021B (Non-AMT)".
_SERIES_HEAD = re.compile(
    r"SERIES\s+(?P<series>(?:19|20)\d{2}[A-Z]?(?:-[0-9A-Z]+)?)\s*"
    r"(?:\(\s*(?P<tax>AMT|NON-AMT|TAXABLE|FEDERALLY\s+TAXABLE|TAX-EXEMPT)\s*\))?",
    re.IGNORECASE,
)

_PAR_HEAD = re.compile(r"\$\s*([0-9]{1,3}(?:,[0-9]{3}){2,})")


def _tax_from_label(label: str | None) -> str:
    if not label:
        return "Unknown"
    norm = re.sub(r"\s+", " ", label).strip().upper()
    if "NON-AMT" in norm:
        return "Non-AMT"
    if norm == "AMT":
        return "AMT"
    if "TAXABLE" in norm:
        return "Taxable"
    if "TAX-EXEMPT" in norm:
        return "Non-AMT"
    return "Unknown"


def _parse_footnotes(text: str) -> dict[str, dict[str, str]]:
    """Read the dagger legend at the bottom of a cover page.

    Returns ``{marker: {"kind": "call"|"insured"|"other", "detail": str}}``.
    """
    legend: dict[str, dict[str, str]] = {}
    pattern = re.compile(r"([" + DAGGERS + r"]{1,3})\s+([A-Z][^.]{10,220}\.)")
    for m in pattern.finditer(text):
        marker, detail = m.group(1), re.sub(r"\s+", " ", m.group(2)).strip()
        low = detail.lower()
        if loose_re("priced to the").search(low) or "redemption date" in low:
            kind = "call"
        elif "insur" in low:
            kind = "insured"
        else:
            kind = "other"
        legend.setdefault(marker, {"kind": kind, "detail": detail})
    return legend


def _insurer_from_detail(detail: str) -> str | None:
    """Pull a short insurer name out of a footnote like
    "Maturity insured by municipal bond insurance policy issued by
    Build America Mutual Assurance Company."."""
    known = {
        "build america mutual": "BAM",
        "assured guaranty municipal": "AGM",
        "assured guaranty corp": "AGC",
        "national public finance": "National",
        "ambac": "Ambac",
    }
    low = detail.lower()
    for needle, short in known.items():
        if needle in low:
            return short
    m = re.search(r"issued by\s+([A-Z][A-Za-z&.,' ]{4,60})", detail)
    if m:
        return m.group(1).strip().rstrip(".")
    return None


def _call_year_from_detail(detail: str) -> int | None:
    m = re.search(r"(?:19|20)\d{2}", detail)
    return int(m.group(0)) if m else None


class CoverPageParser:
    """Finds and parses the maturity schedule across the cover pages."""

    def __init__(self, doc: Document, max_pages: int = 14) -> None:
        self.doc = doc
        self.max_pages = max_pages

    def parse(self) -> tuple[list[Maturity], dict[str, object]]:
        maturities: list[Maturity] = []
        meta: dict[str, object] = {"call_dates": {}, "insurers": {}}
        seen: set[str] = set()

        for page in self.doc.pages[: self.max_pages]:
            text = page.text
            if not _looks_like_schedule(text):
                continue
            legend = _parse_footnotes(text)
            series, tax = self._series_context(text)
            for mat in self._rows(text, page.number, legend, series, tax):
                if mat.cusip in seen:
                    continue
                seen.add(mat.cusip)
                maturities.append(mat)
            for info in legend.values():
                if info["kind"] == "call":
                    year = _call_year_from_detail(info["detail"])
                    if year:
                        meta["call_dates"][series or "?"] = year  # type: ignore[index]
                if info["kind"] == "insured":
                    name = _insurer_from_detail(info["detail"])
                    if name:
                        meta["insurers"].setdefault(name, info["detail"])  # type: ignore[union-attr]

        maturities.sort(key=lambda m: (m.series, m.maturity_year, -m.coupon))
        return maturities, meta

    # -- internals -------------------------------------------------------
    def _series_context(self, text: str) -> tuple[str | None, str]:
        heads = list(_SERIES_HEAD.finditer(text))
        if not heads:
            return None, "Unknown"
        head = heads[0]
        return head.group("series").upper(), _tax_from_label(head.group("tax"))

    def _rows(
        self,
        text: str,
        page_number: int,
        legend: dict[str, dict[str, str]],
        series: str | None,
        tax: str,
    ) -> list[Maturity]:
        out: list[Maturity] = []
        series_name = series or f"p{page_number}"

        for m in _SERIAL_ROW.finditer(text):
            marks = _runs(m.group("pmark"), m.group("ymark"))
            out.append(
                Maturity(
                    series=series_name,
                    tax_status=tax,
                    maturity_year=int(m.group("year")),
                    kind="Serial",
                    par=float(m.group("amount").replace(",", "")),
                    coupon=float(m.group("coupon")) / 100.0,
                    price=float(m.group("price")),
                    yield_at_issue=float(m.group("yield")) / 100.0,
                    cusip=m.group("cusip").upper(),
                    isin=(m.group("isin") or None),
                    priced_to_call=_marker_kind(marks, legend, "call"),
                    insurer=_marker_insurer(marks, legend),
                    source_page=page_number,
                )
            )

        for m in _TERM_LINE.finditer(text):
            body = m.group("body") or ""
            rate = _RATE_IN_BODY.search(body)
            price = _PRICE_IN_BODY.search(body)
            yld = _YIELD_IN_BODY.search(body)
            if not (rate and price and yld):
                continue
            isin = _ISIN_IN_BODY.search(text[m.end() : m.end() + 80])
            marks = _runs(m.group("ymark"), price.group(2), yld.group(2))
            out.append(
                Maturity(
                    series=series_name,
                    tax_status=tax,
                    maturity_year=int(m.group("year")),
                    kind="Term",
                    par=float(m.group("amount").replace(",", "")),
                    coupon=float(rate.group(1)) / 100.0,
                    price=float(price.group(1)),
                    yield_at_issue=float(yld.group(1)) / 100.0,
                    cusip=m.group("cusip").upper(),
                    isin=(isin.group(1) if isin else None),
                    priced_to_call=_marker_kind(marks, legend, "call"),
                    insurer=_marker_insurer(marks, legend),
                    source_page=page_number,
                )
            )
        return out


def _marker_kind(marks: list[str], legend: dict[str, dict[str, str]], kind: str) -> bool:
    """True if any marker run attached to the row means *kind*.

    Each run is matched exactly: a double dagger is its own marker, not two
    single daggers, so "2043\u2020\u2020" (insured) is not read as priced-to-call.
    """
    for run in marks:
        info = legend.get(run)
        if info and info["kind"] == kind:
            return True
    return False


def _marker_insurer(marks: list[str], legend: dict[str, dict[str, str]]) -> str | None:
    for run in marks:
        info = legend.get(run)
        if info and info["kind"] == "insured":
            name = _insurer_from_detail(info["detail"])
            if name:
                return name
    return None


def _runs(*groups: str | None) -> list[str]:
    """Collect the non-empty footnote-marker runs attached to one row."""
    return [g for g in groups if g]


def _looks_like_schedule(text: str) -> bool:
    if re.search(r"Term\s*Bonds?\s+Due", text, re.I):
        return True
    if _SERIAL_ROW.search(text) and re.search(r"CUSIP", text, re.I):
        return True
    return False


def enrich(
    maturities: list[Maturity],
    delivery: date | None,
    call_year: int | None,
    block_threshold: float = 100_000.0,
) -> None:
    """Fill the derived fields (tenor, buckets, shares) in place."""
    total = sum(m.par for m in maturities) or 1.0
    for m in maturities:
        m.maturity_date = date(m.maturity_year, 1, 1)
        if delivery:
            m.years_to_maturity = (m.maturity_date - delivery).days / 365.25
            if m.priced_to_call and call_year:
                m.years_to_call = (date(call_year, 1, 1) - delivery).days / 365.25
        m.years_to_worst = (
            m.years_to_call if (m.priced_to_call and m.years_to_call) else m.years_to_maturity
        )
        m.share_of_issue = m.par / total
        m.size_bucket = size_bucket(m.par)


def size_bucket(par: float) -> str:
    if par >= 50_000_000:
        return "Large (>=$50M)"
    if par >= 5_000_000:
        return "Medium ($5-50M)"
    return "Small (<$5M)"


def parse_maturities(doc: Document) -> tuple[list[Maturity], dict[str, object]]:
    return CoverPageParser(doc).parse()
