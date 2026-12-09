"""Orchestrate the full analysis of one official statement."""

from __future__ import annotations

import datetime as dt
import os
import re
from dataclasses import dataclass, field

from .config import ModelConfig, load_model
from .curves import CurveSet, load_curves
from .framework import Framework, load_framework
from .indicators import RATING_NOTCH, ExtractionContext, extract_all
from .maturities import enrich, parse_maturities
from .models import AnalysisResult, Document, IssueSummary, Reading
from .pdf import dump_pages, load_pdf, load_text
from .pricing import Pricer, measure_amt_penalty
from .scoring import composite, score_all, total_spread_adjustment, total_volume_multiplier, verdict
from .volume import VolumeModel


@dataclass
class AnalysisOptions:
    framework_path: str | None = None
    model_path: str | None = None
    curve_path: str | None = None
    fit_to_os: bool = True
    cache_dir: str | None = None
    delivery_date: dt.date | None = None
    call_date: dt.date | None = None
    max_cover_pages: int = 14
    # Path to an executed-trade extract (MSRB RTRS style, .xlsx or .csv).
    trades_path: str | None = None
    # CUSIPs to report on. With a statement this narrows the output to them and
    # adds trajectories; without one it is the only input.
    cusips: list[str] = field(default_factory=list)
    # Search the web for news on every run. This is the default because the
    # point of the news input is to catch what changed since the last run.
    use_news: bool = True
    news_timeout: int = 20
    # Where last-traded prices come from: "trades:PATH" for a folder of
    # extracts, "cmd:..." for a subscription feed, or a bare command.
    price_provider: str | None = None
    as_of: dt.date | None = None


def analyze_pdf(path: str, options: AnalysisOptions | None = None) -> AnalysisResult:
    opts = options or AnalysisOptions()
    doc = _load(path, opts)
    return analyze_document(doc, opts)


def _load(path: str, opts: AnalysisOptions) -> Document:
    """Load the PDF, reusing a cached text extraction when one is available."""
    if opts.cache_dir:
        os.makedirs(opts.cache_dir, exist_ok=True)
        stem = os.path.splitext(os.path.basename(path))[0]
        cached = os.path.join(opts.cache_dir, f"{stem}.pages.txt")
        if os.path.exists(cached) and os.path.getmtime(cached) >= os.path.getmtime(path):
            return load_text(path, open(cached, encoding="utf-8", errors="replace").read())
        doc = load_pdf(path)
        dump_pages(doc, cached)
        return doc
    return load_pdf(path)


def analyze_document(doc: Document, opts: AnalysisOptions | None = None) -> AnalysisResult:
    opts = opts or AnalysisOptions()
    framework: Framework = load_framework(opts.framework_path)
    model: ModelConfig = load_model(opts.model_path)
    curves: CurveSet = load_curves(opts.curve_path)
    warnings: list[str] = []

    # 1. Structure: the maturity schedule on the inside cover pages.
    maturities, cover_meta = parse_maturities(doc)
    if not maturities:
        warnings.append(
            "no maturity schedule could be parsed from the cover pages; per-CUSIP "
            "price and volume predictions are unavailable"
        )

    # 2. Indicators: read every framework data point out of the statement.
    ctx = ExtractionContext(doc, maturities, cover_meta)
    readings: list[Reading] = extract_all(ctx, framework.ids())
    by_id = {r.indicator_id: r for r in readings}

    # 3. Dates, needed before tenors can be computed.
    dates = by_id.get("pricing_dates")
    os_date = _as_date(dates.metric("os_date")) if dates else None
    delivery = opts.delivery_date or (_as_date(dates.metric("delivery_date")) if dates else None)
    if delivery is None:
        delivery = os_date
        if delivery:
            warnings.append(
                "no delivery date found; using the official statement date as the "
                "settlement date for tenor calculations"
            )
    call_reading = by_id.get("optional_call")
    call_year = call_reading.metric("call_year") if call_reading else None
    call_date = opts.call_date or (dt.date(int(call_year), 1, 1) if call_year else None)

    enrich(maturities, delivery, call_year)

    pledge = by_id.get("pledge_type")
    pledge_sector = pledge.metric("sector") if pledge else None

    # 4. Score every indicator: the positive/negative verdict.
    scores = score_all(framework, readings)
    issue_bp = total_spread_adjustment(scores)
    issue_vol_mult = total_volume_multiplier(scores)
    price_comp, volume_comp = composite(scores)

    # 5. Price prediction.
    ratings = by_id.get("underlying_ratings")
    notch = ratings.metric("rating_notch") if ratings else None
    mw = by_id.get("make_whole_call")
    amt_measured = measure_amt_penalty(maturities)
    pricer = Pricer(
        cfg=model,
        curves=curves,
        as_of=os_date or delivery,
        rating_notch=notch,
        issue_spread_adjust_bp=issue_bp,
        amt_penalty_bp=amt_measured,
        has_make_whole=bool(mw and mw.metric("has_make_whole")),
        dated_date=delivery,
        call_date=call_date,
        first_coupon_date=(
            _as_date(dates.metric("first_coupon_date")) if dates else None
        ),
    )
    warnings.extend(pricer.warnings)

    calibration: dict[str, object] = {
        "rating_notch": notch,
        "rating_label": _notch_label(notch),
        "issue_indicator_spread_bp": issue_bp,
        "issue_volume_multiplier": issue_vol_mult,
        "amt_penalty_bp_measured": amt_measured,
        "amt_penalty_bp_used": pricer.amt_penalty_bp,
        "tax_exempt_curve": pricer.tax_exempt_curve.name,
        "taxable_curve": pricer.taxable_curve.name,
        "settlement_date": delivery,
        "first_coupon_date": _as_date(dates.metric("first_coupon_date")) if dates else None,
        "call_date": call_date,
        "fit_to_os": bool(opts.fit_to_os and maturities),
    }
    if opts.fit_to_os and maturities:
        calibration["fit"] = pricer.fit_to_os(maturities)
    prices = pricer.predict_all(maturities)

    # 6. Volume prediction.
    vol_model = VolumeModel(model, issue_multiplier=issue_vol_mult)
    volumes = vol_model.predict_all(maturities)

    # 7. Executed trades, when a trade extract was supplied.
    trade_match = None
    executed_trades: list = []
    if opts.trades_path:
        from .trades import load_trades, match_to_analysis

        try:
            executed = load_trades(opts.trades_path, cache_dir=opts.cache_dir)
            executed_trades = executed
        except (OSError, ValueError) as exc:
            warnings.append(f"could not read the trade file: {exc}")
        else:
            trade_match = match_to_analysis(
                maturities, volumes, prices, executed,
                source=os.path.basename(opts.trades_path),
            )
            warnings.extend(trade_match.notes)

    # 8. Which situation this run is, and the per-CUSIP output for it.
    from .situations import build_views, classify, normalise_cusips

    cusips = normalise_cusips(opts.cusips)
    situation = classify(has_statement=bool(maturities), cusips=cusips)
    as_of = opts.as_of or dt.date.today()

    news_signal = None
    if opts.use_news:
        from . import news as news_mod

        try:
            news_signal = news_mod.analyse(
                issuer=_issuer(doc),
                obligor=_obligor(doc),
                sector=pledge_sector,
                cusips=cusips or [m.cusip for m in maturities[:2]],
                timeout=opts.news_timeout,
            )
            warnings.extend(news_signal.errors)
        except Exception as exc:  # pragma: no cover - network is unpredictable
            news_signal = news_mod.empty(f"news search failed: {exc}")
            warnings.append(f"news search failed: {exc}")
    else:
        from . import news as news_mod

        news_signal = news_mod.empty("news search disabled with --no-news")

    from .pricefeed import build as build_provider

    provider = build_provider(opts.price_provider, cache_dir=opts.cache_dir)

    situation_result = build_views(
        situation=situation,
        cusips=cusips,
        maturities=maturities,
        prices=prices,
        volumes=volumes,
        trades=executed_trades,
        news=news_signal,
        cfg=model,
        curves=curves,
        as_of=as_of,
        dated_date=delivery,
        first_coupon=_as_date(dates.metric("first_coupon_date")) if dates else None,
        call_date=call_date,
        provider=provider,
    )
    if opts.price_provider:
        calibration["price_source"] = provider.describe()

    # 9. Issue summary.
    found = sum(1 for r in readings if r.found)
    summary = IssueSummary(
        issuer=_issuer(doc),
        obligor=_obligor(doc),
        os_date=os_date,
        delivery_date=delivery,
        total_par=sum(m.par for m in maturities) or None,
        n_cusips=len(maturities),
        n_series=len({m.series for m in maturities}),
        sector=pledge_sector,
        composite_price_score=price_comp,
        composite_volume_score=volume_comp,
        price_verdict=verdict(price_comp, "price"),
        volume_verdict=verdict(volume_comp, "volume"),
        indicators_found=found,
        indicators_total=len(readings),
    )

    return AnalysisResult(
        source_path=doc.path,
        n_pages=doc.n_pages,
        summary=summary,
        scores=scores,
        maturities=maturities,
        prices=prices,
        volumes=volumes,
        readings=readings,
        calibration=calibration,
        warnings=warnings,
        trades=trade_match,
        situation=situation_result,
    )


def _as_date(value) -> dt.date | None:
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        try:
            return dt.date.fromisoformat(value)
        except ValueError:
            return None
    return None


def _notch_label(notch: float | None) -> str | None:
    if notch is None:
        return None
    nearest = min(RATING_NOTCH.items(), key=lambda kv: abs(kv[1] - notch))
    return nearest[0]


# Cover-page title blocks are set in small caps, which pypdf renders with
# unreliable case ("CIty of CHICAGo"), so issuer matching is case-insensitive
# and the result is re-cased afterwards.
_ISSUER_HINTS = re.compile(
    r"\b((?:City|County|State|Town|Village|Township|Commonwealth|Borough)\s+of\s+"
    r"[A-Za-z.'\u2019-]+(?:\s+[A-Za-z.'\u2019-]+)?"
    r"|[A-Za-z.'\u2019-]+(?:\s+[A-Za-z.'\u2019-]+){0,3}\s+"
    r"(?:Authority|Agency|District|Commission|University|College))\b",
    re.IGNORECASE,
)

# Phrases that contain an issuer-shaped substring but are not the issuer.
_ISSUER_EXCLUDE = re.compile(
    r"income\s+tax|personal\s+income|tax\s+matters|taxing\s+power|rating\s+agenc|"
    r"municipal\s+advisor", re.IGNORECASE
)


def _issuer(doc: Document) -> str | None:
    """Best-effort issuer name from the cover-page title block.

    The title block sits immediately below the par amount, so candidates are
    ranked by how close they are to it; anything inside a tax or ratings
    sentence is discarded.
    """
    if not doc.pages:
        return None
    cover = doc.pages[0].text
    par = re.search(r"\$\s*[0-9]{1,3}(?:,[0-9]{3}){2,}", cover)
    anchor = par.end() if par else 0

    best: tuple[float, str] | None = None
    for m in _ISSUER_HINTS.finditer(cover):
        if _ISSUER_EXCLUDE.match(cover[m.end() : m.end() + 30].lstrip()):
            continue
        distance = abs(m.start() - anchor)
        if best is None or distance < best[0]:
            best = (distance, m.group(1))
    if best is None:
        return None
    return _tidy_name(best[1])


def _tidy_name(raw: str, dedupe: bool = True) -> str:
    """Collapse whitespace, fix the small-caps rendering, and re-case the name.

    ``dedupe`` drops a repeated adjacent word, which is what the cover page
    produces when the issuer and the enterprise name share one ("City of
    Chicago" above "Chicago O'Hare"). It is wanted for the issuer and not for
    the enterprise name, where the repeat is part of the real name
    ("Springfield Municipal Airport" under "City of Springfield").
    """
    cleaned = re.sub(r"\s+", " ", raw).strip(" .,")
    if dedupe:
        deduped: list[str] = []
        for word in cleaned.split(" "):
            if deduped and word.lower() == deduped[-1].lower():
                continue
            deduped.append(word)
        cleaned = " ".join(deduped)
    if not cleaned:
        return cleaned
    # A mangled small-caps rendering has mixed case inside words; re-case it.
    if re.search(r"[a-z][A-Z]|^[A-Z][a-z]*[A-Z]", cleaned):
        cleaned = " ".join(
            w.lower() if w.lower() in ("of", "and", "the") else _cap_word(w)
            for w in cleaned.split(" ")
        )
        cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned


def _cap_word(word: str) -> str:
    """Capitalise a word, including the letter after an apostrophe (O'Hare)."""
    out = word.capitalize()
    return re.sub(r"(['\u2019])(\w)", lambda m: m.group(1) + m.group(2).upper(), out)


def _obligor(doc: Document) -> str | None:
    """The enterprise whose revenues secure the bonds, where one is named."""
    if not doc.pages:
        return None
    m = re.search(
        r"\b([A-Za-z.'\u2019 ]{3,45}?\s*(?:International\s+Airport|Airport|"
        r"Medical\s+Center|Hospital|Water\s+System|Toll\s+Road|Turnpike))\b",
        doc.pages[0].text,
        re.IGNORECASE,
    )
    if not m:
        return None
    name = _tidy_name(m.group(1), dedupe=False)
    # The cover repeats the issuer above the enterprise name; keep them distinct.
    issuer = _issuer(doc)
    if issuer and name.lower().startswith(issuer.lower() + " "):
        name = name[len(issuer) + 1 :]
    return name or None
