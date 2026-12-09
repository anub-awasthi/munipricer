# MuniPricer decision log: from the mid-quarter update to the final version

Anubhav Awasthi, Ibukun Agbaje and Eno Okon · BUS 43100 AI Essentials · Fall 2026

This log picks up where the mid-quarter process evidence packet (Nov 4) ended. Each entry says what we faced, what
we decided, why, and where to see it. Dated entries come from the Git history of the two code bases, so a reader can
check them commit by commit. 

Sources of evidence:

- **Repository** `github.com/anub-awasthi/munipricer`. Commits up to Nov 4 are the market model (Anubhav). The branch
  `combine-munibond` holds the merge.
- **Ibukun's repository** `muni-bond-tool` (7 commits, Oct 28 to Dec 6), now inside the merged repo as `munibond/`.
  Its `docs/statement/CONTEXT.md` records each bug the team hit and the symptom that comes back if the fix is undone.
- **Notes** from our Dec 2 conversation with Justin Marlowe, a municipal finance professor at the University of Chicago.
- **Claude conversations**: "AI essentials class" (scoping, v1), "MuniPricer build-out" (v2), Ibukun's Claude Code
  sessions (co-author lines on every commit), and the final merge session.

## Where we were at mid-quarter (Nov 4)

One tool: a LightGBM model that prices a bond from trade history, with an 80% range and a SHAP-based explanation,
trained on simulated trades. Our week 7 to 9 plan promised three things: real MSRB data, a practitioner review, and
fixes driven by both. What follows is how each turned out, including the part that did not.

## Decision 1: build a second, independent version rather than one tool by committee (late Oct to Nov)

**Situation.** The team saw the product two ways. Anubhav saw a market model: price a bond from how similar bonds
trade. Ibukun saw a document problem: everything known about a muni at issue is in its official statement, a PDF of
several hundred pages, and nobody reads it. Our week 3 scoping had dropped "read the offering documents" with the
issuance half, because PDFs are unstructured.

**Decision.** Build both in parallel and merge at the end, as the class encouraged. Ibukun started from a spreadsheet
the team had made (`O_Hare_2018_OS_Predictive_Data_Points.xlsx`: 31 data points in an official statement that might
predict price and trading volume, each with a hypothesis about which way it cuts) and built a reader for the real
462-page Chicago O'Hare 2018 statement.

**Why.** The two views answer different questions, and neither could be tested by arguing about it. Building both
meant we could compare real outputs.

**Evidence.** `munibond` first commit Oct 28; `framework.json` is the spreadsheet in machine-readable form.

## Decision 2: test the bond math against the issuer's own printed prices (Oct 28 to Nov 28)

**Situation.** A pricing tool that gets bond arithmetic wrong is wrong everywhere, and code written with an AI
assistant reads as confidently when it is wrong as when it is right (we learned that with the backwards buy/sell
labels before mid-quarter).

**Decision.** Use the 34 prices and yields printed on the O'Hare cover as test vectors. A misread coupon, price, yield
or call flag fails a test immediately.

**What it caught.** Three bugs, each found because an output was visibly wrong, not because a test anticipated it:

1. *Callable bonds collapsed onto one yield.* Treating a premium callable bond as if it ends at the call date put the
   2030 and 2053 maturities at the same 3.627% against printed yields of 3.47% and 4.20%, and showed a meaningless 99%
   probability of profit across sixteen bonds. Fix: project to final maturity and price **to worst** at every step.
2. *A double dagger is not two daggers.* `†` means priced to call and `††` means insured; testing `"†" in marks`
   mislabelled the BAM- and AGM-insured bonds. Fix: match whole marker runs and read each symbol's meaning from the
   page's own footnote legend.
3. *Twenty-two years of interest in one coupon* (fixed Nov 28). The first coupon accrued from the dated date however
   long ago that was, so a 2018 bond priced for 2040 paid 22 years of interest at once. Fix: accrue from the current
   period.

**Result.** All 34 printed prices reproduce to within 0.003 points (re-run on Dec 9 by `evaluate_statement.py`).

## Decision 3: real trade data, used for what it can support (Nov 2)

**Situation.** Eno led data sourcing and collection. The team obtained a 582,025-trade MSRB RTRS extract covering
Oct 2025 to Jun 2026, pulled from WRDS (the copy used in the final evaluation was pulled on Nov 24). On inspection it was almost entirely
new-issue trading: 0 of 582,025 trades were more than a year after issue. It also has no buy/sell flag and no coupon.

**Decision.** Calibrate only what the sample can identify, and say what it cannot. It measured the odd-lot share
(52.1% of trades but 2.5% of par), trade size by issue size, and the new-issue seasoning curve (42% of a new issue's
first 90 days of trading happens before settlement). It could not calibrate steady-state trading, so those parameters
stay labelled as assumptions. A size-to-frequency slope was fitted but not applied by default, because par traded is a
biased stand-in for par outstanding.

**Why.** Fitting a parameter the data cannot support produces a confident wrong number. The tool's output now says,
for every figure, whether it is measured, calibrated, assumed or judgement (`docs/statement/CONTEXT.md` section 5).

**What did not happen then.** The market model was not retrained on this extract in weeks 7 to 9; that happened
during the merge (Decision 9).

## Decision 4: do not scrape EMMA, and never invent a price (Nov 28)

**Situation.** The buy signal needs a last traded price. The MSRB publishes every trade on EMMA, but refuses
programmatic access: we tested it, and even a request for `robots.txt` returns 403.

**Decision.** No scraper. Prices come from data we hold (a folder of trade extracts indexed into a price library:
41,951 CUSIPs, built in about 35 seconds, then 0.2 seconds a lookup) or a subscription feed through a command hook.
Where there is no price, the tool says so and links to the CUSIP's EMMA page for a manual check.

**Why.** Scraping against a site's stated terms is a legal and ethical risk for a tool meant for public use, and a
made-up price is worse than no price in a valuation tool. This became a rule for the merged tool: *unavailable is a
valid output*.

## Decision 5: news is a bounded signal with explicit rules (Nov 28)

**Situation.** Each run searches news about the issuer and scores headlines against a keyword lexicon. In a live run,
three of eight scored headlines were about air-traffic-control "upgrades" and flipped the signal positive. Another
headline, "Chicago sees progress in cutting projected 2027 deficit", is good news that contains the word "deficit".

**Decision.** Rating words only count near a credit word; a problem word inside a headline about the problem being
solved reads the other way; and the news effect is capped at ±35 bp so it can tilt the model but never dominate it.
We kept an auditable lexicon rather than an LLM classifier because every score has to be explainable to the user.

## Decision 6: the practitioner review (Dec 2)

**Situation.** Our mid-quarter weak point was secondhand grounding. We demoed the statement workflow (upload an
official statement, run the analysis, get a report) to Justin Marlowe, a municipal finance professor at the University of Chicago. Ibukun led the call.

**What he said.** He called the gap identification "100% correct": EMMA 2.0 has been in development for years and
still lacks this. He said the tool replicates work institutional analysts at firms like Nuveen and Northern Trust do
by hand every day, and saw two markets: retail investors who want an accessible entry, and buy-side analysts who need
faster credit analysis. On distribution, he saw a research layer (this tool) in front of EMMA and an alternative
trading system such as SQX. His one product recommendation: **add comparable bonds**, 10 or more bonds with similar
characteristics and their recent trading, because munis are highly varied but comparable within categories, and that
is how analysts already think.

**Decision.** Build the comps feature before the final (Decision 8). Record the distribution and market observations
in the real-world readiness section rather than build for them now.

## Decision 7: merge the two versions, and how (Dec 9)

**Options considered.**

1. Keep Anubhav's tool and drop the statement reader. Simplest, but throws away the only part tested against real
   documents and real trades, and the part Justin responded to.
2. Keep Ibukun's tool and drop the market model. Loses the calibrated range and the learned pricing from trade
   history, which is what a holder of an old bond needs.
3. **Join them so each fills the other's gap (chosen).**

**Why option 3.** The market model's biggest known gap (handoff v2, Nov 4) was reference data: MSRB trade files carry
no rating, issue size, call, insurance or bank-qualified field, so the loader defaulted them. The statement reader
extracts exactly those fields, with the page each came from. In the other direction, the statement reader values a
bond as of its statement date; the market model prices it today from trading.

**What was taken from each.**

| From Anubhav's market model | From Ibukun's statement reader |
|---|---|
| Spread-over-benchmark LightGBM, quantile range, per-staleness conformal calibration | 31-indicator scorecard with page citations and quoted evidence |
| SHAP explanations with a number-preserving optional Claude rewrite | Bond math verified on 34 printed prices; price to worst for callables |
| Streamlit app, already deployed, as the single front end | "Never invent a number" and "every figure carries its source" rules |
| WRDS loader, evaluation harness (backtest, ablations) | RTRS trade-extract reading, price library, `munibond` CLI and local interface |

**What changed in the joining.** `statement.py` maps each CUSIP on the cover to the market model's inputs and records
the source of each; callable bonds are priced to worst with the statement reader's bond math (the market model's own
conversion ignores calls); the app gained a *Read an official statement* tab with the real O'Hare analysis as its
default. Two rules came across from the statement reader and caught real problems in the merged output:

- The first run priced the O'Hare taxable 2018C series with a tax-exempt model. Taxable munis sit on a different
  curve, so those bonds now get "taxable: outside the market model" instead of a number.
- Seven O'Hare maturities have already redeemed. They are listed as matured, not priced.

The loader (`load_msrb.py`) now reads RTRS extracts directly: tagged headers, `.xlsx`, Excel date serials, a missing
trade side (loaded as inter-dealer) and a missing coupon (implied from price and yield). Every filled value is counted
in the load report, because a filled value looks the same as a reported one once it is in a table.

## Decision 8: comparable bonds (Dec 9)

**Built from Justin's recommendation.** For any bond, the app lists the 12 most similar bonds (same sector; nearest on
rating, maturity, coupon, state, call and insurance), their last trade, how long ago, their spread, and how often they
trade. It summarises the category (median spread, share that traded in the last 30 days, median trades a year) and
shows a comps-only price, the median comp spread over today's benchmark, beside the model's price.

**Why transparent rather than learned.** The model already uses "similar bonds" as one feature. Showing the comps
themselves lets a user check the model the way an analyst would, and a large gap between the comps price and the model
is a reason to look closer.

## Decision 9: retrain the price model on real trades, and accept what it showed (Dec 9)

**Situation.** With the loader able to read the RTRS extract, we retrained the market model on it: 191,105 trades in
16,548 CUSIPs after removing 329,627 when-issued trades (before the dated date) and 46,058 exact duplicates. The
extract has no buy/sell flag, no coupon and no reference fields, so the coupon is implied once per CUSIP from price and
yield (per trade would have leaked each trade's own price into a feature) and every trade is treated as inter-dealer.

**What it showed.** On the last 30 days (71,647 trades), the first real run missed by 9.3 bp of yield overall and
**lost to the last-trade lookup**: 8.0 against 7.1 bp on bonds with an earlier trade. The simulated result, roughly
half the lookup's error, did not survive contact with real data.

**What we found.** The model saw a bond's last trade only as a spread over the market benchmark *at that time*. To
predict "about the same yield as last time" it had to know how far the benchmark had moved since, which it was never
given. On simulated data the benchmark was smooth, so this never mattered; on real trades the benchmark (the mean
yield of all trades in three days) jumps as the maturity mix changes. We added the last yield measured against
*today's* benchmark. Overall error fell to 8.7 bp and coverage rose from 77.9% to 79.4%. On simulated data the change
made no difference, which is the point: only real data could find it.

**What we accepted.** The lookup still wins for bonds that traded in the past week (6.7 against 7.1 bp). The model wins
once a bond has been quiet for a week or more, and is the only estimate for never-traded bonds. That matches what the
tool is for, so rather than tune until the headline looked better, we report it and changed the app: for a bond that
traded in the last week, it tells the user the last trade is the better guide.

**Data terms.** The raw extract stays out of the public repository (`.gitignore`) and the report holds aggregates
only.

## Decision 10: put the real-data model on the live app (Dec 9)

**Situation.** After Decision 9 the deployed app still ran the simulated-data model, with a warning banner saying so.
A tool whose pitch is real prices for real bonds should not open on a simulation.

**Decision.** The app now opens on the model trained on the 191,105 real trades (`models_msrb/`), with prices as of
June 30, 2026, the last day in the data. The repository carries the trained model, the daily benchmark and one row
per bond with its last trade, not the trade file. Anubhav made the call to publish the per-bond table so that CUSIP
lookup and comparable bonds work on real bonds.

**What it cost.** The MSRB trade file has no rating, state, sector or buy/sell flag, so the real-data model cannot
use them and the app stops asking for them; its price is mid-market, with no dealer markup. The simulated market, which has those fields, stays one click away as a demo and is
labelled as one. In the statement tab the real model prices each bond from its coupon, maturity and call date as a
bond with no trade history, and the statement's credit factors appear in the scorecard, not in the price.

## What we would do with another month

1. Retrain on seasoned trades (bonds more than a year past issue) with the buy/sell flag, where the stale buckets
   that matter most would have more than 26 test trades.
2. Bank-qualified status and sector-specific indicator sets: five of the 31 indicators are airport-specific.
3. Go back to Justin with the comps feature and take up his offer of beta testers.
