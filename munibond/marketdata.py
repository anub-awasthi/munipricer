"""Find the most recent publicly reported trade for a CUSIP.

Municipal trade prices are published by the MSRB on EMMA. EMMA does not permit
automated access -- every request from a program, including one for
``robots.txt``, is refused -- so this module does not scrape it. Instead it
resolves the last trade in this order:

1. **A trade extract you supply** (``--trades``). This is the licensed, complete
   path and gives the last trade, its date and the full history behind it.
2. **A price provider you configure** (``--price-source``), for anyone with a
   market-data subscription: any command that prints JSON for a CUSIP.
3. **Nothing.** The price is reported as unavailable, with a direct EMMA link
   for that CUSIP so it can be checked by hand. A number is never invented.
"""

from __future__ import annotations

import datetime as dt
import json
import shlex
import subprocess
from dataclasses import asdict, dataclass
from typing import Any

from .trades import CusipTrades, Trade, aggregate

EMMA_SECURITY_URL = "https://emma.msrb.org/Security/Details/{cusip}"
EMMA_SEARCH_URL = "https://emma.msrb.org/Search/Search?quickSearchText={cusip}"

EMMA_NOTE = (
    "EMMA refuses automated requests, so the tool does not read it directly. "
    "Supply a trade extract with --trades, or open the link to check by hand."
)


@dataclass
class LastTrade:
    cusip: str
    price: float | None
    yield_: float | None
    par: float | None
    trade_date: dt.date | None
    source: str
    source_url: str | None = None
    n_trades_in_window: int = 0
    window_start: dt.date | None = None
    window_end: dt.date | None = None

    @property
    def available(self) -> bool:
        return self.price is not None

    @property
    def staleness_days(self) -> int | None:
        if self.trade_date is None:
            return None
        return (dt.date.today() - self.trade_date).days

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for key in ("trade_date", "window_start", "window_end"):
            if isinstance(d[key], dt.date):
                d[key] = d[key].isoformat()
        d["available"] = self.available
        d["staleness_days"] = self.staleness_days
        return d


def emma_url(cusip: str) -> str:
    return EMMA_SECURITY_URL.format(cusip=cusip.upper())


def from_trades(
    cusip: str, trades: list[Trade], source: str = "supplied trade extract"
) -> LastTrade:
    """Take the latest trade for *cusip* out of a trade extract."""
    cusip = cusip.upper()
    mine = [t for t in trades if t.cusip.upper() == cusip and t.trade_date]
    if not mine:
        return unavailable(cusip, f"not present in the {source}")
    mine.sort(key=lambda t: t.trade_date)  # type: ignore[arg-type,return-value]
    last = mine[-1]
    all_dates = [t.trade_date for t in trades if t.trade_date]
    return LastTrade(
        cusip=cusip,
        price=last.price,
        yield_=last.yield_,
        par=last.par,
        trade_date=last.trade_date,
        source=source,
        source_url=emma_url(cusip),
        n_trades_in_window=len(mine),
        window_start=min(all_dates) if all_dates else None,
        window_end=max(all_dates) if all_dates else None,
    )


def unavailable(cusip: str, reason: str) -> LastTrade:
    return LastTrade(
        cusip=cusip.upper(), price=None, yield_=None, par=None, trade_date=None,
        source=f"no price available: {reason}", source_url=emma_url(cusip),
    )


def from_provider(cusip: str, command: str, timeout: int = 30) -> LastTrade:
    """Run a configured command and read a last trade out of its JSON.

    The command may contain ``{cusip}``. It must print a JSON object with at
    least ``price`` as a percent of par; ``yield`` (as a percentage, the way
    trade extracts quote it, so 4.21 means 4.21%), ``par``, ``date``, ``source``
    and ``url`` are used when present. This is the hook for a market-data
    subscription.
    """
    cusip = cusip.upper()
    rendered = command.replace("{cusip}", cusip)
    try:
        result = subprocess.run(  # noqa: S603 - the user configured this command
            shlex.split(rendered),
            capture_output=True, text=True, timeout=timeout, check=True,
        )
        payload = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        return unavailable(cusip, f"price source failed: {type(exc).__name__}: {exc}")

    price = payload.get("price")
    if price is None:
        return unavailable(cusip, "price source returned no price")
    raw_date = payload.get("date") or payload.get("trade_date")
    trade_date = None
    if raw_date:
        try:
            trade_date = dt.date.fromisoformat(str(raw_date)[:10])
        except ValueError:
            trade_date = None
    # Yields arrive as percentages, as they do from a trade extract; the
    # package works in decimals throughout.
    raw_yield = _maybe_float(payload.get("yield"))
    return LastTrade(
        cusip=cusip,
        price=float(price),
        yield_=None if raw_yield is None else raw_yield / 100.0,
        par=_maybe_float(payload.get("par")),
        trade_date=trade_date,
        source=payload.get("source") or f"price source: {rendered}",
        source_url=payload.get("url") or emma_url(cusip),
    )


def _maybe_float(value) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def resolve(
    cusip: str,
    trades: list[Trade] | None = None,
    provider_command: str | None = None,
    provider=None,
) -> LastTrade:
    """Best available last trade for *cusip*, trying each source in turn.

    The extract passed to this run comes first, because it is the one the rest
    of the analysis is measured against. A configured provider is the fallback,
    which is what widens coverage beyond the single file.
    """
    if trades:
        found = from_trades(cusip, trades)
        if found.available:
            return found
    if provider is not None:
        found = provider.last_trade(cusip)
        if found.available:
            return found
    if provider_command:
        found = from_provider(cusip, provider_command)
        if found.available:
            return found

    sources = []
    if trades:
        sources.append("the supplied trade extract")
    if provider is not None or provider_command:
        sources.append("the configured price source")
    if not sources:
        return unavailable(
            cusip, "no trade extract supplied and no price source configured"
        )
    return unavailable(cusip, "not found in " + " or ".join(sources))


def history(cusip: str, trades: list[Trade]) -> CusipTrades | None:
    """Everything the extract holds for one CUSIP."""
    return aggregate([t for t in trades if t.cusip.upper() == cusip.upper()]).get(
        cusip.upper()
    )
