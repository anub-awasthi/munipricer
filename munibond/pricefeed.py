"""Where last-traded prices come from.

There is no free public API for municipal trade prices. The MSRB publishes
them on EMMA for people to read in a browser and refuses programmatic access;
the machine-readable feed is a paid subscription, which the MSRB provides at no
cost to academic researchers. So this module does not scrape anything. It gives
the tool a few honest ways to be told where prices live:

``trades:PATH``
    A trade extract, or a directory of them. Every ``.xlsx`` / ``.csv`` file is
    indexed once and the latest trade for each CUSIP is kept, so dropping each
    new month's extract into one folder widens coverage without any other
    change. This is the provider that works today.

``cmd:COMMAND``
    Any command that prints JSON with a ``price`` for ``{cusip}``. This is the
    hook for a subscription feed: write a few lines that call it and print the
    result.

``none``
    Explicitly no provider.

A bare string with no prefix is treated as a command, which is what the
``--price-source`` flag originally accepted.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import dataclass
from typing import Any

from .marketdata import LastTrade, emma_url, from_provider, unavailable
from .trades import Trade, load_trades

TRADE_EXTS = (".xlsx", ".xlsm", ".csv", ".tsv")
INDEX_VERSION = 2


class PriceProvider:
    """Something that can be asked for a CUSIP's last trade."""

    name = "provider"

    def last_trade(self, cusip: str) -> LastTrade:  # pragma: no cover - interface
        raise NotImplementedError

    def describe(self) -> str:
        return self.name


class NullProvider(PriceProvider):
    name = "none"

    def __init__(self, reason: str = "no price source configured") -> None:
        self.reason = reason

    def last_trade(self, cusip: str) -> LastTrade:
        return unavailable(cusip, self.reason)

    def describe(self) -> str:
        return self.reason


class CommandProvider(PriceProvider):
    """Delegates to a command the user configured."""

    name = "command"

    def __init__(self, command: str, timeout: int = 30) -> None:
        self.command = command
        self.timeout = timeout

    def last_trade(self, cusip: str) -> LastTrade:
        return from_provider(cusip, self.command, timeout=self.timeout)

    def describe(self) -> str:
        return f"command: {self.command}"


RECENT_WINDOW_DAYS = 30


@dataclass
class IndexedTrade:
    price: float
    yield_: float | None
    par: float | None
    trade_date: str
    source_file: str
    n_trades: int
    # Where the bond has been trading lately, as distinct from the single last
    # print: a last trade can be an odd lot at an unrepresentative level, and
    # with no filing to value against this is the only independent reference.
    recent_median: float | None = None
    n_recent: int = 0


class TradeDirectoryProvider(PriceProvider):
    """The latest trade per CUSIP across a library of trade extracts.

    Parsing a large extract is slow, so the index is built once and cached
    against the files it came from. Adding a new extract to the folder
    invalidates the cache and rebuilds it; nothing else has to change.
    """

    name = "trade library"

    def __init__(self, path: str, cache_dir: str | None = None) -> None:
        self.path = os.path.abspath(os.path.expanduser(path))
        self.cache_dir = cache_dir
        self._index: dict[str, IndexedTrade] | None = None
        self._files: list[str] = []

    # -- building -------------------------------------------------------
    def files(self) -> list[str]:
        if self._files:
            return self._files
        if os.path.isfile(self.path):
            self._files = [self.path]
        elif os.path.isdir(self.path):
            self._files = sorted(
                os.path.join(self.path, n)
                for n in os.listdir(self.path)
                if n.lower().endswith(TRADE_EXTS) and not n.startswith(".")
            )
        return self._files

    def _fingerprint(self) -> str:
        parts = []
        for path in self.files():
            try:
                stat = os.stat(path)
            except OSError:
                continue
            parts.append(f"{os.path.basename(path)}:{int(stat.st_mtime)}:{stat.st_size}")
        return "|".join(parts)

    def _cache_path(self) -> str | None:
        if not self.cache_dir:
            return None
        os.makedirs(self.cache_dir, exist_ok=True)
        token = str(abs(hash(self._fingerprint())) % (10 ** 12))
        return os.path.join(self.cache_dir, f"pricefeed.{INDEX_VERSION}.{token}.json")

    def index(self) -> dict[str, IndexedTrade]:
        if self._index is not None:
            return self._index
        cache = self._cache_path()
        if cache and os.path.exists(cache):
            try:
                with open(cache, encoding="utf-8") as fh:
                    raw = json.load(fh)
                self._index = {k: IndexedTrade(**v) for k, v in raw.items()}
                return self._index
            except (OSError, ValueError, TypeError):
                pass  # rebuild

        collected: dict[str, list[tuple[str, float, float | None, float | None, str]]] = {}
        for path in self.files():
            try:
                trades = load_trades(path, cache_dir=self.cache_dir)
            except (OSError, ValueError):
                continue
            _collect(collected, trades, os.path.basename(path))

        index = {cusip: _summarise(rows) for cusip, rows in collected.items()}
        self._index = index
        if cache:
            try:
                tmp = cache + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump({k: v.__dict__ for k, v in index.items()}, fh)
                os.replace(tmp, cache)
            except OSError:
                pass
        return index

    # -- lookup ---------------------------------------------------------
    def last_trade(self, cusip: str) -> LastTrade:
        cusip = cusip.upper()
        found = self.index().get(cusip)
        if found is None:
            return unavailable(
                cusip,
                f"not found in {len(self.files())} trade extract(s) under "
                f"{os.path.basename(self.path) or self.path}",
            )
        try:
            trade_date = dt.date.fromisoformat(found.trade_date)
        except ValueError:
            trade_date = None
        return LastTrade(
            cusip=cusip,
            price=found.price,
            yield_=found.yield_,
            par=found.par,
            trade_date=trade_date,
            source=f"trade library: {found.source_file}",
            source_url=emma_url(cusip),
            n_trades_in_window=found.n_trades,
        )

    def recent_level(self, cusip: str) -> tuple[float | None, int, str | None]:
        """Where this CUSIP has lately traded: (median, how many, as at)."""
        found = self.index().get(cusip.upper())
        if found is None:
            return None, 0, None
        return found.recent_median, found.n_recent, found.trade_date

    def describe(self) -> str:
        return (f"trade library at {self.path} "
                f"({len(self.files())} file(s), {len(self.index()):,} CUSIPs)")

    def coverage(self) -> dict[str, Any]:
        index = self.index()
        dates = [v.trade_date for v in index.values() if v.trade_date]
        return {
            "files": [os.path.basename(f) for f in self.files()],
            "cusips": len(index),
            "earliest_last_trade": min(dates) if dates else None,
            "latest_last_trade": max(dates) if dates else None,
        }


def _collect(
    store: dict[str, list[tuple[str, float, float | None, float | None, str]]],
    trades: list[Trade],
    source: str,
) -> None:
    """Gather (date, price, yield, par, file) per CUSIP across every extract."""
    for t in trades:
        if not t.trade_date or t.price is None:
            continue
        store.setdefault(t.cusip.upper(), []).append(
            (t.trade_date.isoformat(), t.price, t.yield_, t.par, source)
        )


def _summarise(rows: list[tuple[str, float, float | None, float | None, str]]
               ) -> IndexedTrade:
    """Reduce one CUSIP's trades to the last print and a recent median."""
    rows.sort(key=lambda r: r[0])
    last_date, last_price, last_yield, last_par, source = rows[-1]

    cutoff = (dt.date.fromisoformat(last_date)
              - dt.timedelta(days=RECENT_WINDOW_DAYS)).isoformat()
    recent = [r[1] for r in rows if r[0] >= cutoff]
    if len(recent) < 3:
        recent = [r[1] for r in rows[-3:]]
    recent.sort()
    median = recent[len(recent) // 2] if recent else None
    if recent and len(recent) % 2 == 0:
        median = (recent[len(recent) // 2 - 1] + recent[len(recent) // 2]) / 2.0

    return IndexedTrade(
        price=last_price, yield_=last_yield, par=last_par, trade_date=last_date,
        source_file=source, n_trades=len(rows),
        recent_median=round(median, 4) if median is not None else None,
        n_recent=len(recent),
    )


# ---------------------------------------------------------------------------
def build(spec: str | None, cache_dir: str | None = None) -> PriceProvider:
    """Turn a ``--price-source`` value into a provider."""
    if not spec or spec.strip().lower() in ("none", "off"):
        return NullProvider()
    spec = spec.strip()
    lowered = spec.lower()
    if lowered.startswith("trades:"):
        return TradeDirectoryProvider(spec[len("trades:"):].strip(), cache_dir)
    if lowered.startswith("cmd:"):
        return CommandProvider(spec[len("cmd:"):].strip())
    if lowered.startswith("msrb:"):
        raise SystemExit(
            "There is no public MSRB price API to call. The MSRB publishes trade "
            "data on EMMA for people to read and sells a machine-readable feed by "
            "subscription, which it provides free to academic researchers. Once "
            "you have access, write a small command that queries it and point "
            "--price-source at it with 'cmd:your-command {cusip}'. See "
            "docs/price-feeds.md."
        )
    # A path that exists is a trade library; anything else is a command, which
    # is what this flag accepted before the prefixes existed.
    if os.path.exists(os.path.expanduser(spec)):
        return TradeDirectoryProvider(spec, cache_dir)
    return CommandProvider(spec)
