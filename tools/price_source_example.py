#!/usr/bin/env python3
"""A worked example of a --price-source command.

Point the tool at it with::

    munibond analyze --cusip 167593L42 \
        --price-source 'cmd:python3 tools/price_source_example.py {cusip}'

It prints the JSON object the tool expects. Replace the body of
``fetch_price`` with a call to whatever feed you have access to -- an MSRB
subscription, a broker API, an internal pricing service. Everything else here
is the contract and can stay as it is.

Only ``price`` is required. Return ``None`` when the feed has nothing for the
CUSIP: the tool then reports no price rather than showing a made-up one.
"""

from __future__ import annotations

import argparse
import json
import os
import sys


def fetch_price(cusip: str) -> dict | None:
    """Return the last trade for *cusip*, or None if the feed has nothing.

    This stub reads a JSON file so the example runs without credentials:

        {"167593L42": {"price": 95.9, "date": "2026-05-20"}}

    Set MUNIBOND_PRICE_FILE to point at one. Replace this whole function with
    a real request when you have a feed.
    """
    path = os.environ.get("MUNIBOND_PRICE_FILE")
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        quotes = json.load(fh)
    found = quotes.get(cusip.upper())
    if not found:
        return None
    return {
        "price": found["price"],
        "yield": found.get("yield"),
        "par": found.get("par"),
        "date": found.get("date"),
        "source": found.get("source", f"example feed ({os.path.basename(path)})"),
        "url": found.get("url", f"https://emma.msrb.org/Security/Details/{cusip}"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cusip")
    args = parser.parse_args(argv)

    try:
        quote = fetch_price(args.cusip)
    except Exception as exc:  # the tool treats a failure as "no price"
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    if quote is None:
        print(json.dumps({"error": f"no price for {args.cusip}"}), file=sys.stderr)
        return 1
    print(json.dumps(quote))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
