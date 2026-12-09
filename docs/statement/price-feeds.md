# Where last traded prices come from

The buy signal compares what a bond is worth with what it last traded at, so it
needs a price. Getting one is the hardest part of this tool, and the honest
position is worth stating plainly.

## There is no public API

The MSRB publishes every municipal trade on [EMMA](https://emma.msrb.org/), free
to read in a browser. It does **not** allow programmatic access: a request from
a program returns 403, including a request for `robots.txt`. The tool does not
try to get around that, and will not grow a scraper.

The machine-readable version is a
[paid subscription](https://www.msrb.org/Market-Data-and-Research/Data-Subscription-Services-and-Products),
which the MSRB states is **available at no cost to academic researchers**. If
you are at a university, that is the route worth taking: it is the same data,
in real time, with terms that permit automated use.

So the tool asks you where prices live, in one of three ways.

## `trades:PATH` — a library of extracts

The provider that works today, with data you already have.

```bash
# Index a folder of extracts and see what it covers
munibond prices ~/muni-data --cache .cache

# Use it
munibond analyze --cusip 13063EST4 --price-source trades:~/muni-data --cache .cache
```

`PATH` is a single extract or a folder of them. Every `.xlsx`, `.xlsm`, `.csv`
and `.tsv` file is read once, and the latest trade for each CUSIP is kept along
with a median of its recent trades. A 582,025-trade extract indexes 41,951
CUSIPs in about 35 seconds; after that the index is cached and a lookup takes
under two tenths of a second.

**Coverage grows by dropping files in.** Add next month's extract to the folder
and the index rebuilds itself, later trades superseding earlier ones per CUSIP
while the full history still counts toward the trade count. Nothing else
changes.

Two values come out of the library:

- the **last trade**, with its date, used as the market price; and
- a **median of the most recent trades**, used as the reasonable price when
  there is no official statement to value the bond from. A single last print
  can be an odd lot at an unrepresentative level, which is a poor thing to
  judge a whole position against.

## `cmd:COMMAND` — a subscription feed

Any command that prints JSON for one CUSIP. `{cusip}` is substituted.

```bash
munibond analyze --cusip 13063EST4 --price-source 'cmd:my-feed --cusip {cusip}'
```

The command should print an object with at least a price:

```json
{
  "price": 101.482,
  "yield": 3.91,
  "par": 250000,
  "date": "2026-11-27",
  "source": "MSRB real-time subscription",
  "url": "https://emma.msrb.org/Security/Details/13063EST4"
}
```

Only `price` is required, as a percent of par. `yield` is a **percentage**, the
way trade extracts quote it, so `3.91` means 3.91%. `date` is read as ISO;
`source` and `url` are shown in the report so a reader can see where the number
came from. A command that
fails, times out or prints something else is reported as no price available
rather than bringing the run down.

A worked adapter is in [`tools/price_source_example.py`](../tools/price_source_example.py).

## `none`

Explicitly no provider. Prices then come only from the extract passed with
`--trades`, if any.

## Precedence

1. The extract given to this run with `--trades`, because that is the data the
   rest of the analysis is measured against.
2. The configured `--price-source`.
3. Nothing: the price is reported unavailable, with a direct EMMA link for that
   CUSIP so it can be checked by hand.

**No price is ever invented.** Every one that is reported carries its source and
how many days old the trade is, because a signal against a six-month-old print
is a different thing from one against this morning's.

## In the interface

`munibond serve` wires this up for you: every trade extract ever uploaded to the
workspace becomes the price library, so a CUSIP covered by an older file still
resolves when a newer one is selected for the comparison. Upload each new
extract and coverage widens on its own.
