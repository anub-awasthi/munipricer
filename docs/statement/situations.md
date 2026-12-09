# What the tool produces, and from what

The output follows the input. There are three cases.

| You supply | You get |
|---|---|
| A statement **and** CUSIPs | Price and volume trajectories to redemption, a reasonable price, the last reported trade, a buy signal and the odds of profit — per CUSIP |
| CUSIPs only | A reasonable price, the last reported trade and a buy signal |
| A statement only | A table over every CUSIP in the issue |

```bash
munibond analyze STATEMENT.pdf --cusip 167593L59          # both
munibond analyze --cusip 167593L59 --trades TRADES.xlsx   # CUSIPs only
munibond analyze STATEMENT.pdf                            # statement only
```

`--cusip` repeats, and accepts a comma-separated list. The interface
(`munibond serve`) has a CUSIP box that tells you which case you are in as you
type.

## 1. Statement and CUSIPs

**Expected price trajectory**, indexed to 100 today, one point per quarter out
to redemption, charted with price on the y-axis and the quarter on the x-axis.
Three forces shape it:

- *Pull to par.* Whatever the bond is worth today, it redeems at 100. This is
  arithmetic, not opinion, and over a long life it dominates everything else.
- *Roll-down.* As the bond shortens it is valued against a nearer, usually
  lower, point of the yield curve, which supports the price.
- *News.* A bounded credit-spread shift from the search described below, fading
  with a four-quarter half-life, because a headline tells you about the near
  term and not about 2050.

A premium bond on an upward-sloping curve therefore rises for some years before
pull-to-par takes over — the rise-then-fall shape, rather than a straight line.

Callable bonds are projected **to final maturity and priced to worst at every
quarter**, not stopped at the call. Ending the path at a call assumes the call
happens, which is exactly what fails when rates rise and the holder is left
with the long bond.

**Expected trade volume trajectory**, trades per quarter against the quarter.
Activity decays as the bond seasons into buy-and-hold hands, lifts around a
call date as refunding is decided, lifts again in the final year as holders
roll out, and carries a news-driven bump that fades within about two quarters.

**Reasonable price**, the model's fair value: the statement's credit spread
applied to today's curve, moved by the news signal. The basis line states the
spread and how much of it came from news.

**Last reported trade and a buy signal.** See *Where prices come from* below.

**Probability of profit** over one year: the modelled price change plus the
coupon earned, less the round-trip cost, against the bond's own volatility —
measured from its observed trade dispersion where there are enough trades, and
otherwise from duration times a yield-volatility assumption. The horizon is cut
back for a bond that redeems sooner, so a bond maturing in five weeks is not
credited with a year of coupon.

## 2. CUSIPs only

With no filing there is no coupon, maturity or credit detail, so there is
nothing to value the bond *from*. The tool says so rather than inventing a
number. What it can still do:

- A **reasonable price** from the median of the most recent trades — where the
  bond has been trading, which is not the same as what it is worth, and the
  basis line says so. A whole-history median is not used: a bond that has
  drifted for months is not described by its stale levels.
- The **last reported trade** with its date and source.
- A **buy signal** comparing the two.

Add the statement to get trajectories, yields and an independent valuation.

## 3. Statement only

One row per CUSIP: the CUSIP, the issue's total par, that maturity's par, the
reoffering yield to maturity, the coupon, the probability of profit, and
expected trading volume against the median municipal CUSIP.

Maturities that have already redeemed are marked `matured` and are not scored —
an older statement describes bonds as issued, and some of them no longer exist.

## Where prices come from

**EMMA does not permit automated access.** Every request from a program is
refused, including one for `robots.txt`. The tool does not try to work around
that. It resolves the last trade in this order:

1. **A trade extract you supply** (`--trades`), the data the rest of the
   analysis is measured against.
2. **A price source you configure** (`--price-source`): `trades:PATH` for a
   folder of extracts indexed into a price library, or `cmd:COMMAND` for a
   subscription feed.
3. **Nothing**, reported as unavailable with a direct EMMA link for that CUSIP
   so it can be checked by hand.

See [price-feeds.md](price-feeds.md) for setting one up.

Every reported price carries its source, and the buy signal says how many days
old the trade is, because a signal against a six-month-old print is a different
thing from one against this morning's.

The buy signal compares the reasonable price with the last traded price net of
an estimated cost of buying. It is a valuation screen, not advice.

## The news search

Every run searches the web afresh, because the point of the input is to catch
what has changed since the last run. `--no-news` skips it; setting
`MUNIBOND_NO_NETWORK` disables it everywhere, which is what the test suite does.

Searches are built from the issuer, the obligor, the sector and the CUSIPs, and
run against Google News and Bing News keyword feeds — both publish RSS designed
to be read by machines and need no API key.

Headlines are scored against an **explicit lexicon** in `news.py`, with separate
price and volume effects, because bad news usually lowers the price *and*
raises trading. Two refinements matter, and both came from false positives in
real results:

- **Credit context.** "Upgrade" only counts as a rating action when a credit
  word is nearby. Without this, an airport credit scores positively on
  headlines about runway and router upgrades.
- **Direction.** A problem word inside a headline about the problem being
  solved reads the other way: "progress in cutting the projected deficit" is
  good news containing the word "deficit".

Market-wide stories are discounted against issuer-specific ones, and older
headlines decay with a four-month half-life. The aggregate is converted into a
**bounded** spread effect (±35 bp) and volume multiplier (±50%), so a keyword
count can tilt the structural model but never dominate it.

Every headline appears in the report with its score, the terms that produced it
and a link. A keyword lexicon is a blunt instrument; it is used because it is
auditable, not because it is subtle. Read the stories.
