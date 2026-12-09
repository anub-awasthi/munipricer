"""Command line interface.

    munibond serve                            open the local upload interface
    munibond analyze STATEMENT.pdf            analyse a filing (table of CUSIPs)
    munibond analyze STATEMENT.pdf -c CUSIP   full view: trajectories and a signal
    munibond analyze -c CUSIP                 price and buy signal for a CUSIP
    munibond prices PATH                      index a folder of trade extracts
    munibond analyze STATEMENT.pdf --trades T compare against executed trades
    munibond trades TRADES.xlsx               summarise and calibrate from trades
    munibond indicators                       list the scoring framework
    munibond extract STATEMENT.pdf            dump the extracted text
    munibond maturities STATEMENT.pdf         just the maturity schedule
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

from . import __version__
from .framework import load_framework
from .maturities import parse_maturities
from .pdf import dump_pages, load_pdf
from .pipeline import AnalysisOptions, analyze_document, analyze_pdf
from .report import render_console, render_html, render_markdown, write_csvs

FORMATS = ("text", "markdown", "html", "json", "csv")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="munibond",
        description=(
            "Read a municipal bond official statement, score the data points that may "
            "predict price and trading volume, and predict both."
        ),
    )
    parser.add_argument("--version", action="version", version=f"munibond {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    analyze = sub.add_parser(
        "analyze",
        help="analyse an official statement, a list of CUSIPs, or both",
    )
    analyze.add_argument(
        "pdf", nargs="?",
        help="path to the official statement PDF (optional if --cusip is given)",
    )
    analyze.add_argument(
        "-c", "--cusip", action="append", metavar="CUSIP",
        help="CUSIP to report on; repeatable, or comma separated. With a "
             "statement this adds price and volume trajectories; on its own it "
             "reports the last traded price and a model value.",
    )
    analyze.add_argument(
        "--no-news", action="store_true",
        help="skip the web search for news (it runs on every analysis by default)",
    )
    analyze.add_argument(
        "--news-timeout", type=int, default=20, help="seconds per news request"
    )
    analyze.add_argument(
        "--price-source", metavar="SOURCE",
        help="where to look up last traded prices when --trades does not cover "
             "a CUSIP: 'trades:PATH' for a file or folder of trade extracts, or "
             "'cmd:COMMAND' for a feed that prints JSON for {cusip}. There is no "
             "public price API to query; see docs/price-feeds.md",
    )
    analyze.add_argument(
        "--as-of", help="value as at this date instead of today (YYYY-MM-DD)"
    )
    analyze.add_argument(
        "-f", "--format", action="append", choices=FORMATS,
        help="output format; repeatable (default: text)",
    )
    analyze.add_argument("-o", "--out", help="directory to write reports into")
    analyze.add_argument("--framework", help="path to a framework JSON/YAML file")
    analyze.add_argument("--model", help="path to a model coefficients JSON file")
    analyze.add_argument("--curve", help="path to a benchmark curve JSON file")
    analyze.add_argument(
        "--no-fit", action="store_true",
        help="skip calibrating the spread to the statement's own reoffering yields",
    )
    analyze.add_argument(
        "--settlement", help="override the settlement date (YYYY-MM-DD)",
    )
    analyze.add_argument("--call-date", help="override the first par call date (YYYY-MM-DD)")
    analyze.add_argument("--cache", help="directory for cached PDF text extraction")
    analyze.add_argument(
        "--trades",
        help="executed-trade extract (.xlsx or .csv) to compare against and "
             "calibrate from",
    )
    analyze.add_argument(
        "--evidence", action="store_true", help="show the quoted evidence in text output"
    )
    analyze.add_argument(
        "--max-cusips", type=int, default=0,
        help="limit how many CUSIPs the text tables show (0 = all)",
    )
    analyze.add_argument("--quiet", action="store_true", help="write files without printing")

    indicators = sub.add_parser("indicators", help="list the scoring framework")
    indicators.add_argument("--framework", help="path to a framework JSON/YAML file")
    indicators.add_argument("--json", action="store_true", help="emit JSON")

    extract = sub.add_parser("extract", help="dump the extracted PDF text")
    extract.add_argument("pdf")
    extract.add_argument("-o", "--out", help="output file (default: stdout)")
    extract.add_argument("--pages", help="page range, e.g. 1-12")

    prices = sub.add_parser(
        "prices",
        help="index a trade extract or folder of them as a price library, and "
             "report what it covers",
    )
    prices.add_argument("path", help="a trade extract, or a folder of them")
    prices.add_argument("--cache", help="directory for the cached index")
    prices.add_argument(
        "--lookup", action="append", metavar="CUSIP",
        help="look a CUSIP up in the library; repeatable",
    )
    prices.add_argument("--json", action="store_true", help="emit JSON")

    serve = sub.add_parser(
        "serve", help="open the local interface for uploads and recurring analysis"
    )
    serve.add_argument("--port", type=int, default=8787, help="port (default: 8787)")
    serve.add_argument(
        "--host", default="127.0.0.1",
        help="interface to bind (default: 127.0.0.1, loopback only)",
    )
    serve.add_argument(
        "--workspace",
        help="workspace directory (default: $MUNIBOND_HOME, else ~/.munibond)",
    )
    serve.add_argument("--no-browser", action="store_true", help="do not open a browser")

    trades = sub.add_parser(
        "trades", help="summarise a trade extract and calibrate the volume model"
    )
    trades.add_argument("file", help="trade extract (.xlsx or .csv)")
    trades.add_argument("--json", action="store_true", help="emit JSON")
    trades.add_argument(
        "--calibrate",
        metavar="OUT.json",
        help="write a model config with the parameters this sample supports",
    )
    trades.add_argument("--model", help="base model config to calibrate (default: built in)")
    trades.add_argument(
        "--use-size-slope", action="store_true",
        help="also take the fitted size-to-frequency slope, despite its downward bias",
    )
    trades.add_argument("--limit", type=int, help="read at most this many trades")
    trades.add_argument("--cache", help="directory for cached trade parsing")

    maturities = sub.add_parser("maturities", help="print the parsed maturity schedule")
    maturities.add_argument("pdf")
    maturities.add_argument("--json", action="store_true", help="emit JSON")
    maturities.add_argument("--cache", help="directory for cached PDF text extraction")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "analyze":
        return _cmd_analyze(args)
    if args.command == "indicators":
        return _cmd_indicators(args)
    if args.command == "extract":
        return _cmd_extract(args)
    if args.command == "prices":
        return _cmd_prices(args)
    if args.command == "serve":
        return _cmd_serve(args)
    if args.command == "trades":
        return _cmd_trades(args)
    if args.command == "maturities":
        return _cmd_maturities(args)
    return 2


def _looks_like_cusip(value: str) -> bool:
    """A CUSIP is nine alphanumeric characters; the ninth is a check digit."""
    return len(value) == 9 and value.isalnum()


def _parse_date(value: str | None, label: str) -> dt.date | None:
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise SystemExit(
            f"{label} must be an ISO date (YYYY-MM-DD), got {value!r}"
        ) from exc


def _cmd_analyze(args) -> int:
    from .situations import normalise_cusips

    cusips = normalise_cusips(args.cusip)
    if not args.pdf and not cusips:
        raise SystemExit(
            "give an official statement, one or more --cusip values, or both"
        )
    if args.pdf and not os.path.exists(args.pdf):
        raise SystemExit(f"no such file: {args.pdf}")
    bad = [c for c in cusips if not _looks_like_cusip(c)]
    if bad:
        raise SystemExit(
            "not a CUSIP (expected 9 characters, letters and digits): "
            + ", ".join(bad)
        )
    formats = args.format or ["text"]
    # Validate the output combination before parsing a 400-page statement.
    needs_dir = [f for f in formats if f in ("html", "csv")]
    if needs_dir and not args.out:
        raise SystemExit(
            f"--format {needs_dir[0]} needs --out DIRECTORY"
        )

    options = AnalysisOptions(
        cusips=cusips,
        use_news=not args.no_news,
        news_timeout=args.news_timeout,
        price_provider=args.price_source,
        as_of=_parse_date(args.as_of, "--as-of"),
        framework_path=args.framework,
        model_path=args.model,
        curve_path=args.curve,
        fit_to_os=not args.no_fit,
        cache_dir=args.cache,
        trades_path=args.trades,
        delivery_date=_parse_date(args.settlement, "--settlement"),
        call_date=_parse_date(args.call_date, "--call-date"),
    )
    if args.pdf:
        result = analyze_pdf(args.pdf, options)
        stem_source = args.pdf
    else:
        # CUSIPs with no statement: there is no document to read, so the
        # pipeline runs over an empty one and reports what it can.
        from .pdf import load_text

        result = analyze_document(load_text("(no statement)", ""), options)
        stem_source = "cusips-" + "-".join(cusips[:3])

    out_dir = args.out
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(stem_source))[0]
    written: list[str] = []

    for fmt in formats:
        if fmt == "text":
            text = render_console(result, show_evidence=args.evidence,
                                  max_cusips=args.max_cusips)
            written += _emit(text, out_dir, f"{stem}.report.txt", args.quiet)
        elif fmt == "markdown":
            written += _emit(render_markdown(result), out_dir, f"{stem}.report.md", args.quiet)
        elif fmt == "html":
            written += _emit(render_html(result), out_dir, f"{stem}.report.html", True)
        elif fmt == "json":
            payload = json.dumps(result.to_dict(), indent=2)
            written += _emit(payload, out_dir, f"{stem}.analysis.json", args.quiet)
        elif fmt == "csv":
            written += write_csvs(result, out_dir, prefix=f"{stem}.")

    if written and not args.quiet:
        print("\nWrote:")
        for path in written:
            print(f"  {path}")
    elif written and args.quiet:
        for path in written:
            print(path)

    # A statement where almost nothing was found is a failure worth signalling,
    # but a CUSIP-only run legitimately reads no indicators.
    if args.pdf and result.summary.indicators_found == 0:
        print("\nNo framework indicators could be read from this document.", file=sys.stderr)
        return 1
    return 0


def _emit(text: str, out_dir: str | None, filename: str, quiet: bool) -> list[str]:
    if out_dir:
        path = os.path.join(out_dir, filename)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return [path]
    if not quiet:
        print(text)
    return []


def _cmd_indicators(args) -> int:
    framework = load_framework(args.framework)
    if args.json:
        print(json.dumps(
            {
                "name": framework.name,
                "version": framework.version,
                "source": framework.source,
                "indicators": [
                    {
                        "n": i.n, "id": i.id, "category": i.category, "name": i.name,
                        "feature": i.feature, "hypothesis": i.hypothesis,
                        "applies": i.applies, "sector": i.sector,
                        "price_rationale": i.price_rationale,
                        "volume_rationale": i.volume_rationale,
                        "price": i.price, "volume": i.volume,
                    }
                    for i in framework.indicators
                ],
            },
            indent=2,
        ))
        return 0

    print(f"{framework.name}  (v{framework.version})")
    print(f"source: {framework.source}")
    print(f"{len(framework.indicators)} indicators across "
          f"{len(framework.categories())} categories\n")
    current = None
    for i in framework.indicators:
        if i.category != current:
            current = i.category
            print(f"  {current.upper()}")
        scope = "per CUSIP" if i.is_per_cusip else "issue"
        sector = f" [{i.sector} only]" if i.sector else ""
        print(f"  {i.n:>2}  {i.name}{sector}")
        print(f"      feature: {i.feature}   scope: {scope}")
        print(f"      hypothesis: {i.hypothesis}")
        if i.os_hint:
            print(f"      usually found in: {i.os_hint}")
    return 0


def _cmd_extract(args) -> int:
    pages = None
    if args.pages:
        if "-" in args.pages:
            lo, hi = args.pages.split("-", 1)
            pages = range(int(lo), int(hi) + 1)
        else:
            pages = [int(args.pages)]
    doc = load_pdf(args.pdf, pages)
    if args.out:
        dump_pages(doc, args.out)
        print(f"wrote {args.out} ({doc.n_pages} pages)")
    else:
        for page in doc.pages:
            print(f"<<<PAGE {page.number}>>>")
            print(page.raw)
    return 0


def _cmd_prices(args) -> int:
    from .pricefeed import TradeDirectoryProvider
    from .situations import normalise_cusips

    if not os.path.exists(os.path.expanduser(args.path)):
        raise SystemExit(f"no such file or folder: {args.path}")
    provider = TradeDirectoryProvider(args.path, cache_dir=args.cache)
    coverage = provider.coverage()

    lookups = {}
    for cusip in normalise_cusips(args.lookup):
        found = provider.last_trade(cusip)
        lookups[cusip] = found.to_dict()

    if args.json:
        print(json.dumps({"coverage": coverage, "lookups": lookups}, indent=2))
        return 0

    print(provider.describe())
    print(f"  files    : {', '.join(coverage['files']) or 'none'}")
    print(f"  CUSIPs   : {coverage['cusips']:,}")
    print(f"  last trades span {coverage['earliest_last_trade']} to "
          f"{coverage['latest_last_trade']}")
    if lookups:
        print()
        for cusip, found in lookups.items():
            if found["available"]:
                print(f"  {cusip}  {found['price']:.3f} on {found['trade_date']} "
                      f"({found['n_trades_in_window']} trades) "
                      f"via {found['source']}")
            else:
                print(f"  {cusip}  not found; check {found['source_url']}")
    print()
    print("use it with: munibond analyze ... --price-source "
          f"'trades:{args.path}'")
    return 0


def _cmd_serve(args) -> int:
    from .server import serve as run_server

    run_server(
        root=args.workspace,
        port=args.port,
        host=args.host,
        open_browser=not args.no_browser,
    )
    return 0


def _cmd_trades(args) -> int:
    from .config import load_model
    from .trades import apply_calibration, calibrate, load_trades

    if not os.path.exists(args.file):
        raise SystemExit(f"no such file: {args.file}")
    executed = load_trades(args.file, limit=args.limit, cache_dir=args.cache)
    if not executed:
        raise SystemExit("no trades could be read from that file")
    cal = calibrate(executed)

    if args.json:
        print(json.dumps(cal.to_dict(), indent=2))
    else:
        print(f"{cal.n_trades:,} trades in {cal.n_cusips:,} CUSIPs")
        print(f"window: {cal.window_start} to {cal.window_end} ({cal.window_days} days)")
        print(f"trade size: median ${cal.median_trade_size:,.0f}, "
              f"mean ${cal.mean_trade_size:,.0f}")
        print(f"odd lots: {cal.odd_lot_trade_share:.1%} of trades, "
              f"{cal.odd_lot_par_share:.2%} of par\n")
        print("odd-lot share by CUSIP size:")
        for bucket, share in cal.odd_lot_share_by_bucket.items():
            size = cal.avg_trade_size_by_bucket.get(bucket)
            print(f"  {bucket:<18} {share:>6.1%}   median trade "
                  f"${size:,.0f}" if size else f"  {bucket:<18} {share:>6.1%}")
        if cal.seasoning_shares:
            print(f"\nseasoning, from {cal.seasoning_cohort_cusips:,} issues observed "
                  f"90+ days after issue:")
            for band, share in cal.seasoning_shares.items():
                print(f"  {band:<34} {share:>6.1%}")
        if cal.seasoning_daily_intensity:
            print("\ntrades per CUSIP per day, by age:")
            for band, rate in cal.seasoning_daily_intensity.items():
                print(f"  {band:<14} {rate:.4f}")
        if cal.size_slope is not None:
            print(f"\nsize to frequency: log10(trades) = {cal.size_intercept:.3f} + "
                  f"{cal.size_slope:.3f} x log10(par traded)  "
                  f"(n={cal.size_n:,}, R^2={cal.size_r_squared:.2f})")
        if cal.caveats:
            print("\nwhat this sample can and cannot support:")
            import textwrap
            for caveat in cal.caveats:
                print(textwrap.fill(caveat, width=96, initial_indent="  - ",
                                    subsequent_indent="    "))

    if args.calibrate:
        base = load_model(args.model)
        updated, changes = apply_calibration(
            base.to_dict(), cal, use_size_slope=args.use_size_slope
        )
        with open(args.calibrate, "w", encoding="utf-8") as fh:
            json.dump(updated, fh, indent=2)
        print(f"\nwrote {args.calibrate}")
        for change in changes:
            print(f"  - {change}")
        print(f"\nuse it with: munibond analyze STATEMENT.pdf --model {args.calibrate}")
    return 0


def _cmd_maturities(args) -> int:
    from .pipeline import _load

    doc = _load(args.pdf, AnalysisOptions(cache_dir=args.cache))
    maturities, meta = parse_maturities(doc)
    if args.json:
        print(json.dumps({"maturities": [m.to_dict() for m in maturities],
                          "cover_notes": meta}, indent=2, default=str))
        return 0
    if not maturities:
        print("no maturity schedule found on the cover pages")
        return 1
    total = sum(m.par for m in maturities)
    print(f"{len(maturities)} CUSIPs, total par ${total:,.0f}\n")
    print(f"{'SERIES':<8} {'TAX':<8} {'MAT':>5} {'TYPE':<7} {'PAR':>15} {'CPN':>7} "
          f"{'PRICE':>9} {'YIELD':>7}  {'CUSIP':<10} {'CALL':<5} INSURER")
    for m in maturities:
        print(f"{m.series:<8} {m.tax_status:<8} {m.maturity_year:>5} {m.kind:<7} "
              f"{m.par:>15,.0f} {m.coupon * 100:>6.3f}% {m.price:>9.3f} "
              f"{m.yield_at_issue * 100:>6.3f}%  {m.cusip:<10} "
              f"{'yes' if m.priced_to_call else 'no':<5} {m.insurer or ''}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
