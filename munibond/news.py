"""Search the web for news that could move a bond's price or trading volume.

Every analysis run performs a fresh search, because the point of the news input
is to catch what has changed since the last run. Headlines are scored against an
explicit, editable lexicon rather than an opaque model, and every headline is
reported with the terms that scored it and a link, so a reader can check the
reasoning and override it.

A keyword lexicon is a blunt instrument. It is used here because it is auditable
and because the alternative -- an unexplained sentiment number -- would be
harder to trust, not because it is subtle. Treat the signal as a prompt to go
and read the stories, not as a substitute for reading them.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from typing import Any
from xml.etree import ElementTree as ET

USER_AGENT = "munibond/0.2 (local municipal bond research tool)"
# Set this to keep the tool off the network: the test suite sets it so the
# suite never depends on a live search, and it is useful in locked-down
# environments too.
OFFLINE_ENV = "MUNIBOND_NO_NETWORK"
TIMEOUT = 20

# Google News and Bing both publish keyword RSS feeds that are meant to be read
# by machines and need no API key. Bing is the fallback if Google is blocked.
GOOGLE_NEWS = "https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
BING_NEWS = "https://www.bing.com/news/search?q={q}&format=RSS"


# ---------------------------------------------------------------------------
# Scoring lexicon
# ---------------------------------------------------------------------------
# weight: how far the term moves the signal, on a -1..+1 scale per headline.
# price: effect on the bond's price (negative = cheaper / wider spread).
# volume: effect on trading activity -- note that bad news usually *raises*
#         volume even as it lowers price, so the two are scored separately.
@dataclass(frozen=True)
class Term:
    pattern: str
    price: float
    volume: float
    note: str
    # Some words only mean what we want in a credit context. "Upgrade" in a
    # headline about an airport is far more often a runway or a router than a
    # rating action, so those terms require a nearby credit word.
    requires: str | None = None


# Words that mark a headline as being about credit rather than operations.
CREDIT_CONTEXT = (
    r"\b(rating|ratings|outlook|credit|bond|bonds|debt|moody|s&p|standard\s*&\s*poor"
    r"|fitch|kbra|kroll|issuer|municipal|muni)\b"
)

LEXICON: tuple[Term, ...] = (
    # Credit deterioration
    Term(r"\bdowngrad(e|ed|es|ing)\b", -0.9, 0.8, "rating downgrade",
         requires=CREDIT_CONTEXT),
    Term(r"\bnegative outlook\b", -0.5, 0.3, "outlook cut"),
    Term(r"\bdefault(s|ed|ing)?\b", -1.0, 1.0, "default"),
    Term(r"\bbankrupt(cy)?\b", -1.0, 1.0, "bankruptcy"),
    Term(r"\bdeficit(s)?\b", -0.6, 0.3, "budget deficit"),
    Term(r"\bshortfall(s)?\b", -0.6, 0.3, "revenue shortfall"),
    Term(r"\bunderfunded\b|\bunfunded liabilit", -0.5, 0.2, "pension underfunding"),
    Term(r"\bcovenant (breach|violation)\b", -0.9, 0.9, "covenant breach"),
    Term(r"\bfurlough|\blayoff(s)?\b", -0.4, 0.2, "cost stress"),
    Term(r"\bstrike(s)?\b|\bwork stoppage\b", -0.4, 0.4, "labour disruption"),
    Term(r"\binvestigation|\bsubpoena|\bfraud\b", -0.7, 0.7, "governance problem"),
    Term(r"\bdelay(s|ed)?\b.{0,24}\b(project|construction|opening)\b", -0.3, 0.1,
         "project delay"),
    Term(r"\bcut(s)? (its |their )?forecast\b|\blowered guidance\b", -0.5, 0.3,
         "forecast cut"),
    Term(r"\bsell[- ]?off\b|\bselloff\b", -0.4, 0.5, "market sell-off"),
    Term(r"\bwiden(ing|ed)? spreads?\b", -0.4, 0.3, "spreads widening"),
    # Credit improvement
    Term(r"\bupgrad(e|ed|es|ing)\b", 0.9, 0.6, "rating upgrade",
         requires=CREDIT_CONTEXT),
    Term(r"\bpositive outlook\b", 0.5, 0.2, "outlook raised"),
    Term(r"\bstable outlook\b", 0.2, 0.0, "outlook affirmed"),
    Term(r"\baffirm(s|ed)?\b", 0.2, 0.0, "rating affirmed", requires=CREDIT_CONTEXT),
    Term(r"\bsurplus(es)?\b", 0.5, 0.1, "budget surplus"),
    Term(r"\brecord (traffic|passengers|revenue|enplanements)\b", 0.6, 0.2,
         "record volumes"),
    Term(r"\bbeat(s)? (forecast|expectations)\b", 0.4, 0.1, "beat forecast"),
    Term(r"\bratings? (increase|raised)\b", 0.8, 0.5, "rating raised"),
    Term(r"\brefund(ing|ed)\b", 0.2, 0.5, "refunding"),
    Term(r"\bfully funded\b|\bfunding secured\b", 0.4, 0.1, "funding secured"),
    Term(r"\bdemand (surge|strong|robust)\b|\boversubscribed\b", 0.5, 0.4,
         "strong demand"),
    Term(r"\btighten(ing|ed)? spreads?\b|\brally\b", 0.4, 0.3, "spreads tightening"),
    # Supply and activity: mostly a volume story
    Term(r"\bnew issue\b|\bprices? \$[0-9]", 0.0, 0.6, "new issuance"),
    Term(r"\bseeks? \$?[0-9.]+ ?(million|billion)\b", -0.1, 0.5, "planned issuance"),
    Term(r"\bissuance (surge|wave|record)\b", -0.2, 0.6, "heavy supply"),
    Term(r"\binflows?\b", 0.3, 0.3, "fund inflows"),
    Term(r"\boutflows?\b", -0.3, 0.3, "fund outflows"),
)

# Headlines about the municipal market generally, not this credit, get less
# weight: they are context rather than issuer news.
GENERIC_DISCOUNT = 0.4

# A problem word can appear in a headline about the problem being solved.
# "Chicago sees progress in cutting projected deficit" is good news containing
# the word "deficit"; without this the lexicon reads it as bad.
IMPROVING = re.compile(
    r"\b(cut|cuts|cutting|reduc\w+|narrow\w+|clos\w+|shrink\w+|eliminat\w+|"
    r"erase\w*|fix\w*|address\w*|tackl\w+|progress|avert\w*|avoid\w*|"
    r"resolv\w+|settl\w+)\b"
)
# "record" is deliberately absent: a record deficit is already scored by the
# deficit term, while record passengers or revenue are good news that this
# modifier would otherwise invert.
WORSENING = re.compile(
    r"\b(widen\w+|grow\w+|balloon\w+|deepen\w+|worsen\w+|mount\w+|"
    r"larger|bigger)\b"
)


@dataclass
class NewsItem:
    title: str
    url: str
    source: str
    published: dt.date | None
    price_score: float
    volume_score: float
    matched: list[str] = field(default_factory=list)
    issuer_specific: bool = True

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if isinstance(d["published"], dt.date):
            d["published"] = d["published"].isoformat()
        return d


@dataclass
class NewsSignal:
    """The aggregate read across the headlines found."""

    queries: list[str] = field(default_factory=list)
    items: list[NewsItem] = field(default_factory=list)
    price_signal: float = 0.0      # -1..+1
    volume_signal: float = 0.0     # -1..+1
    price_spread_bp: float = 0.0   # signed bp applied to the credit spread
    volume_multiplier: float = 1.0
    searched_at: dt.datetime | None = None
    errors: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def found(self) -> bool:
        return bool(self.items)

    def top(self, n: int = 8, scored_only: bool = True) -> list[NewsItem]:
        items = [i for i in self.items if not scored_only or i.matched]
        return sorted(
            items, key=lambda i: (-abs(i.price_score) - abs(i.volume_score),
                                  -(i.published.toordinal() if i.published else 0))
        )[:n]

    def to_dict(self) -> dict[str, Any]:
        return {
            "queries": self.queries,
            "price_signal": round(self.price_signal, 4),
            "volume_signal": round(self.volume_signal, 4),
            "price_spread_bp": round(self.price_spread_bp, 2),
            "volume_multiplier": round(self.volume_multiplier, 4),
            "searched_at": self.searched_at.isoformat() if self.searched_at else None,
            "n_items": len(self.items),
            "n_scored": sum(1 for i in self.items if i.matched),
            "items": [i.to_dict() for i in self.items],
            "errors": self.errors,
            "note": self.note,
        }


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------
def _fetch(url: str, timeout: int = TIMEOUT) -> bytes:
    req = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, */*"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


_RSS_DATE_FORMATS = ("%a, %d %b %Y %H:%M:%S %Z", "%a, %d %b %Y %H:%M:%S %z")


def _parse_date(raw: str | None) -> dt.date | None:
    if not raw:
        return None
    for fmt in _RSS_DATE_FORMATS:
        try:
            return dt.datetime.strptime(raw.strip(), fmt).date()
        except ValueError:
            continue
    m = re.search(r"(\d{1,2}) (\w{3}) (\d{4})", raw)
    if m:
        try:
            return dt.datetime.strptime(" ".join(m.groups()), "%d %b %Y").date()
        except ValueError:
            return None
    return None


def _parse_rss(xml: bytes) -> list[tuple[str, str, str, dt.date | None]]:
    """Return (title, url, source, published) for each item in an RSS feed."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return []
    out = []
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        link = (item.findtext("link") or "").strip()
        source_el = item.find("{*}source")
        source = (source_el.text if source_el is not None else "") or ""
        if not source:
            source = urllib.parse.urlparse(link).netloc
        out.append((title, link, source.strip(), _parse_date(item.findtext("pubDate"))))
    return out


def search(queries: list[str], per_query: int = 20, timeout: int = TIMEOUT
           ) -> tuple[list[tuple[str, str, str, dt.date | None]], list[str]]:
    """Run each query against the news feeds, de-duplicating by title."""
    if os.environ.get(OFFLINE_ENV):
        return [], [f"search skipped: {OFFLINE_ENV} is set"]
    seen: set[str] = set()
    found: list[tuple[str, str, str, dt.date | None]] = []
    errors: list[str] = []
    for query in queries:
        quoted = urllib.parse.quote(query)
        items: list = []
        for name, template in (("Google News", GOOGLE_NEWS), ("Bing News", BING_NEWS)):
            try:
                items = _parse_rss(_fetch(template.format(q=quoted), timeout))
            except (urllib.error.URLError, OSError, TimeoutError) as exc:
                errors.append(f"{name} search failed for {query!r}: {exc}")
                continue
            if items:
                break
        for title, link, source, published in items[:per_query]:
            key = re.sub(r"\W+", "", title.lower())[:90]
            if key in seen:
                continue
            seen.add(key)
            found.append((title, link, source, published))
    return found, errors


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------
def score_headline(title: str, issuer_terms: list[str]) -> tuple[float, float, list[str], bool]:
    """Score one headline, returning (price, volume, matched notes, is specific)."""
    low = title.lower()
    price = 0.0
    volume = 0.0
    matched: list[str] = []
    improving = bool(IMPROVING.search(low))
    worsening = bool(WORSENING.search(low))

    for term in LEXICON:
        if not re.search(term.pattern, low, re.IGNORECASE):
            continue
        if term.requires and not re.search(term.requires, low, re.IGNORECASE):
            continue  # the word is present but not in a credit sense
        price_effect, volume_effect, note = term.price, term.volume, term.note
        # A negative term inside a headline about fixing the problem reads the
        # other way; a positive one inside a worsening headline likewise.
        if term.price < 0 and improving and not worsening:
            price_effect = -price_effect * 0.6
            volume_effect *= 0.5
            note += " (improving)"
        elif term.price > 0 and worsening and not improving:
            price_effect = -price_effect * 0.6
            note += " (worsening)"
        price += price_effect
        volume += volume_effect
        matched.append(note)
    specific = any(t.lower() in low for t in issuer_terms if len(t) > 3)
    if not specific:
        price *= GENERIC_DISCOUNT
        volume *= GENERIC_DISCOUNT
    return _clamp(price), _clamp(volume), matched, specific


def _clamp(value: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))


def _recency_weight(published: dt.date | None, today: dt.date, half_life_days: int = 120
                    ) -> float:
    """Weight a headline by age; a year-old story counts for little."""
    if published is None:
        return 0.3
    age = max(0, (today - published).days)
    return 0.5 ** (age / half_life_days)


def build_queries(
    issuer: str | None,
    obligor: str | None,
    sector: str | None,
    cusips: list[str] | None = None,
) -> list[str]:
    """The searches to run for this credit."""
    queries: list[str] = []
    name = obligor or issuer
    if name:
        queries.append(f"{name} bonds")
        queries.append(f"{name} rating OR downgrade OR upgrade OR deficit")
    if issuer and obligor and issuer.lower() not in obligor.lower():
        queries.append(f"{issuer} municipal bonds")
    for cusip in (cusips or [])[:2]:
        queries.append(f'"{cusip}" bond')
    if sector:
        queries.append(f"municipal bond market {sector}")
    if not queries:
        queries.append("municipal bond market")
    return queries


def analyse(
    issuer: str | None = None,
    obligor: str | None = None,
    sector: str | None = None,
    cusips: list[str] | None = None,
    max_bp: float = 35.0,
    max_volume_effect: float = 0.5,
    today: dt.date | None = None,
    timeout: int = TIMEOUT,
    queries: list[str] | None = None,
) -> NewsSignal:
    """Search, score and aggregate the news for one credit.

    The aggregate is a recency-weighted mean of the scored headlines, converted
    into a bounded basis-point effect on the credit spread and a bounded
    multiplier on expected trading. The bounds matter: a keyword count should
    never be able to dominate the structural model, only tilt it.
    """
    if os.environ.get(OFFLINE_ENV):
        return empty(f"news search skipped: {OFFLINE_ENV} is set")
    today = today or dt.date.today()
    issuer_terms = [t for t in (issuer, obligor) if t]
    # Individual words from the names help decide whether a story is about this
    # credit or about the market in general.
    for name in list(issuer_terms):
        issuer_terms += [w for w in re.split(r"\W+", name) if len(w) > 4]

    queries = queries or build_queries(issuer, obligor, sector, cusips)
    raw, errors = search(queries, timeout=timeout)

    items: list[NewsItem] = []
    for title, link, source, published in raw:
        price, volume, matched, specific = score_headline(title, issuer_terms)
        items.append(
            NewsItem(
                title=title, url=link, source=source, published=published,
                price_score=round(price, 3), volume_score=round(volume, 3),
                matched=matched, issuer_specific=specific,
            )
        )

    signal = NewsSignal(
        queries=queries, items=items, searched_at=dt.datetime.now(), errors=errors
    )

    scored = [i for i in items if i.matched]
    if scored:
        weights = [_recency_weight(i.published, today) for i in scored]
        total = sum(weights) or 1.0
        signal.price_signal = round(
            sum(i.price_score * w for i, w in zip(scored, weights)) / total, 4
        )
        signal.volume_signal = round(
            sum(i.volume_score * w for i, w in zip(scored, weights)) / total, 4
        )
        # A negative price signal widens the spread, so the sign flips here.
        signal.price_spread_bp = round(-signal.price_signal * max_bp, 2)
        signal.volume_multiplier = round(
            1.0 + _clamp(signal.volume_signal) * max_volume_effect, 4
        )
        signal.note = (
            f"{len(scored)} of {len(items)} headlines matched a scoring term; "
            f"the signal is their recency-weighted mean"
        )
    else:
        signal.note = (
            f"{len(items)} headlines found, none matching a scoring term, "
            "so news leaves the forecast unchanged"
        )
    return signal


def empty(reason: str) -> NewsSignal:
    """A signal for when the search was skipped or unavailable."""
    return NewsSignal(note=reason, searched_at=None)
