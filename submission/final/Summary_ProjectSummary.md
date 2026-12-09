# MuniPricer: Project Summary

Anubhav Awasthi, Ibukun Agbaje and Eno Okon · BUS 43100 AI Essentials · Fall 2026

Live app: munipricer.streamlit.app · Code: github.com/anub-awasthi/munipricer · Start with 00_START_HERE

MuniPricer gives a fair price for a municipal bond that has not traded recently, with an 80% range and a plain-English
reason for the number. Upload the bond's official statement and it also reads the issuer's disclosure for you: every
bond in the deal, priced, with a 31-factor credit scorecard that cites the page behind each finding, and the comparable
bonds an analyst would check.

## 1. Problem and stakes

About one million municipal bonds are outstanding, and on an average day in 2023 only about 2% of them traded (MSRB,
2024). If you hold one of the other 98%, nobody can tell you what it is worth today. Institutions buy evaluated prices
from vendors like SOLVE and Tradeweb. A retired investor with a few munis, or the treasurer of a small town, has the
last trade on EMMA, which can be months old and may include a dealer markup, and an official statement of several
hundred pages that almost nobody reads. When they sell, they take the dealer's bid with no way to check it, and small
trades are where markups are largest.

Who has the problem, from our own evidence:

- **Small holders and local treasurers** (our original target). Our grounding for them is still secondhand.
- **Buy-side credit analysts.** Justin Marlowe, a municipal finance professor at the University of Chicago, whom we demoed to on Dec 2, said the tool replicates
  work analysts at firms like Nuveen and Northern Trust do by hand every day, and called our gap identification "100%
  correct": EMMA 2.0 has been in development for years and still lacks this.
- **What the data shows.** In a 582,025-trade MSRB extract (Oct 2025 to Jun 2026), 52% of trades are odd lots under
  $100,000, but they are 2.5% of par. Small holders are most of the trades and almost none of the market power.

**Success, in measurable terms.** (1) Lower price error than the last-trade lookup a holder uses today, at every
staleness level. (2) An 80% range that contains the real price about 80% of the time. (3) No invented numbers: every
figure traces to the model, a trade or a statement page, and the tool refuses what it cannot price. (4) Bond math that
reproduces prices the market printed. (5) A practitioner recognises the problem and the approach.

## 2. Approach and rationale

**Two halves, built in parallel and merged.** After mid-quarter the team saw the product two ways. Anubhav's market
model prices a bond from how it and similar bonds trade. Ibukun's statement reader starts from the document: almost
everything known about a muni at issue is in its official statement. We built both, then merged them so each fills the
other's gap. The market model's biggest known gap was reference data: MSRB trade files carry no rating, issue size,
call or insurance field. The statement reader extracts exactly those, with the page each came from. In the other
direction, the statement reader values a bond as of its statement date; the market model prices it today.

**Why AI fits, and where it does not.**

| Task | Approach | Why |
|---|---|---|
| Price a bond from thousands of trades in similar bonds | Machine learning (LightGBM) | Supervised learning on tabular data, where gradient-boosted trees are strongest |
| The range | Quantile models plus conformal calibration | Gives a range that is right 80% of the time by construction, checked out of sample |
| Explanation | Templates from the model's own feature contributions; optional Claude rewrite | An LLM writing freely can give a reason the model never used. The rewrite is discarded if any number changes |
| Read a 462-page statement | Rule-based extractors with page citations | Every value must be traceable to a quote. An LLM summary cannot guarantee that |
| Bond arithmetic | Closed-form bond math | Deterministic and testable against printed prices. No model needed |
| Credit scorecard weights | Team judgement, in an editable file | Not enough labelled data to learn them; better visible and arguable than hidden |
| Comparable bonds | Transparent similarity ranking | An analyst must be able to check it by hand |
| Building all of it | Claude (chat and Claude Code) | Speed: two working tools and 340 tests in a quarter by three MBA students |

**Alternatives we considered.** The last-trade lookup (what holders do today) and a linear regression, both kept as
baselines. Buying evaluated prices (not affordable for our users, and not explainable). Scraping EMMA for prices:
rejected, because the MSRB refuses programmatic access (we tested it; even `robots.txt` returns 403) and the tool
should not work around a site's terms. Using an LLM to read the statement end to end: rejected for extraction, because
a pricing tool needs a page and a quote for every value, and a missed or invented covenant is costly. Keeping only one
of the two versions: rejected, because each covered the other's weakness (decision log, Decision 7).

**Tradeoffs weighed.** *Accuracy versus data access*: we built on simulated trades first so the pipeline existed before
real data arrived. When the real extract went in, it lacked the buy/sell flag and reference fields the simulator had,
and the model's edge shrank accordingly (section 5). *Cost*: everything runs on
free infrastructure (Streamlit Community Cloud, GitHub); the only paid input would be a licensed price feed or the MSRB
subscription, free to academic researchers. *Privacy*: the tool handles public documents and public trade data; it
stores no user data, and the statement reader's local interface binds only to the user's own machine. *Effort*: rules
over an LLM for extraction cost more engineering time, and bought traceability.

## 4. Understanding of AI capabilities and limits

**How instructions, context, examples and data shaped the outputs.**

- *Data shapes what a model can learn, including the wrong thing.* Our first simulator gave every bond about 20 trades
  a year, so the model identified bonds from their rating and size, and removing a bond's own trade history made it
  *better*. That contradicted our premise. We rebuilt the simulator with more bond-specific variation and thin trading
  before trusting any ablation.
- *Trees cannot extrapolate.* We hit this twice: a calendar feature, then the target itself. Predicting absolute yield
  drifted as rates moved (bias grew from -0.05 to -0.12 yield points over eight weeks). Predicting spread over a market
  benchmark lets the benchmark carry the level.
- *Examples as tests.* The 34 prices printed in the O'Hare statement became the test vectors for the bond math. That
  caught three bugs that read as perfectly plausible code: callable bonds collapsing onto one yield, a footnote double
  dagger read as two daggers, and a first coupon paying 22 years of interest.
- *Context changed what Claude built.* Giving Claude the real v1 code rather than a description kept every change
  measurable. Giving it the 31-point spreadsheet gave the statement reader its structure. Ibukun's `CONTEXT.md` records
  the reasoning behind each non-obvious decision so a later session, human or AI, does not undo it.

**Failure modes specific to this problem, and the design around them.**

| Failure mode | Design response |
|---|---|
| A plausible explanation the model never used | Sentences built from SHAP contributions; Claude may only reword, and is overruled if a number changes |
| A keyword fires on the wrong meaning ("upgrade" of airport runways) | Rating words count only near a credit word; problem words invert in "progress on the deficit" headlines; news capped at ±35 bp |
| A confident price for a bond the model does not cover | Matured and taxable bonds get a reason, not a price; defaulted inputs are listed |
| A range that looks calibrated because calibration hid drift | Calibrated at exactly 80%, per staleness bucket, checked over four time windows |
| A stale statement value presented as today's price | The app labels the statement value with its date and says when it is more than six months old |
| Simulated data that confirms itself | Retrained on 191,105 real trades; the real result is reported beside the simulated one, including where the model loses |
| A model that sounds authoritative where a simpler answer is better | For bonds that traded this week, the app says the last trade is the better guide |

**Why the design works.** The market model is good at what learning is good at: combining many weak signals from
trade history. It is weak where data is thin (never-traded bonds miss by 2.76 points) and blind to anything not in a
trade file. The statement reader is good at what rules are good at: exact, auditable extraction from a document, and
arithmetic. Joining them means each number in the output has a source a user can check: a page, a trade, or a model
contribution.

## 5. Evaluation: evidence it works

Full detail with commands to reproduce each number: *Evidence_Evaluation*.

- **Real trades, against today's method.** Retrained on 191,105 real MSRB trades and tested on the final 30 days
  (71,647 trades). For bonds that traded in the last week, the last-trade lookup is better (6.7 bp of yield error
  against the model's 7.1 bp). Once a bond has gone a week or more without trading, the model wins: 9.4 against
  10.5 bp at 1 to 4 weeks, 11.8 against 12.7 bp at 1 to 3 months, 17.0 against 30.5 bp at 3 to 12 months (only 26
  trades). For bonds with no earlier trade (7% of trades), it is the only estimate: 24.9 bp. Against linear
  regression: 8.7 against 15.0 bp overall. So criterion (1) is met for stale bonds, the tool's purpose, and not for
  fresh ones.
- **Honest range, on real data.** 80% target; 79.4% on the real test set and 78.6% to 80.6% across three separate
  15-day windows.
- **Real data found a flaw.** The first real run lost to the lookup by more (8.0 against 7.1 bp). The model saw a
  bond's last trade only against the market benchmark *at that time*, and the real benchmark is noisy. Adding the last
  yield against *today's* benchmark fixed most of it (9.3 to 8.7 bp overall). Simulated data never showed the problem.
- **Simulated trades** (which, unlike the real extract, include the buy/sell side and full reference data): 0.63 to
  1.01 points of price error by staleness, against 1.36 to 1.81 for the lookup; 0.71 ± 0.02 across four windows.
- **Correct arithmetic (real document).** 34 of 34 printed O'Hare prices reproduced within 0.003 points. Spread curve
  fits the printed yields to 4.09 bp (in sample).
- **Nothing invented (real document).** Of 34 O'Hare CUSIPs, 25 priced with inputs from the statement, 7 refused as
  redeemed, 2 refused as taxable. 8 of 9 model inputs come from the statement; the ninth is flagged as defaulted.
- **Expert review.** Justin Marlowe confirmed the gap and the analyst use case; we built his one product recommendation,
  comparable bonds.
- **340 automated tests** across both halves, run on every push.

**What the evidence does not show.** The real extract is four months of early trading in new issues, so very few test
bonds are months stale (26 trades at 3 to 12 months), which is exactly where the tool should matter most. It has no
buy/sell flag, rating, state or sector, so the live app's real-data model gives a mid-market price without them; the
dealer markup appears only in the app's simulated demo. The statement reader has been
tested on one real statement. One practitioner is one opinion.

## 6. Real-world readiness

**What it would take to use this for real.**

1. **Real price data, licensed.** Retrain on 12 months of MSRB trades including seasoned bonds and the trade-side flag
   (the loader reads WRDS and RTRS formats today, and the real-data evaluation is one command). WRDS terms do not allow redistribution, so a public version needs the MSRB subscription or
   a vendor feed; until then, real-data models stay internal to the team.
2. **Reference data.** A CUSIP-level file of ratings, sizes and call schedules (EMMA, Mergent, Bloomberg) for bonds
   priced without a statement. Ratings carry licensing costs.
3. **Coverage.** Five of the 31 indicators are airport-specific. Sector sets for general obligation, water and sewer,
   toll roads and healthcare are the most valuable extension. Scanned statements need OCR first.
4. **Validation with users.** Justin offered introductions to beta testers. The next step is a structured test: give
   analysts and holders the tool's price and comps for bonds that then trade, and measure error and time saved.
5. **Distribution.** Justin's view: retail investors rarely use EMMA directly, so the tool is better as a research layer
   in front of existing trading infrastructure (EMMA plus an alternative trading system such as SQX) or inside a retail
   brokerage than as a standalone site.

**Costs.** Hosting is free at our scale. The real costs are data: an MSRB real-time subscription for commercial use,
reference data, and a rating-agency license if ratings are displayed. A buy-side analyst tool could justify those
costs; a free retail tool would need a partner.

**Risks and ethics.** *Reliance*: a user may treat the price as a quote. The app labels the model's data source,
shows the range and confidence, and the statement reader keeps a "valuation tool, not advice" disclaimer; a public
version needs regulatory review of anything resembling a buy signal. *Bias toward liquid bonds*: the model is most
accurate where it is least needed, and widest where it is most needed; we show that rather than hide it. *Data terms*:
no scraping, no redistribution of licensed data. *Privacy*: no personal data is collected.

**What it cannot do.** Price taxable munis, zero-coupon bonds or bonds without a coupon in the data; read scanned
PDFs; know about events after its data ends unless the news search finds them; or replace a dealer quote. It is a
check on a price, not a price you can trade at.
