# MuniPricer evaluation: what "good" means, and the evidence

Anubhav Awasthi, Ibukun Agbaje and Eno Okon · BUS 43100 AI Essentials · Fall 2026

Every number below can be regenerated from the repository. The command that produces it is named with it.

## What "good" means

For a holder of a bond that has not traded recently, the tool is good if:

1. **The price beats what they do today.** Today a small holder looks up the last trade on EMMA. The model should have
   lower error than that lookup, especially for bonds that last traded months ago.
2. **The range is honest.** The 80% range should contain the real price about 80% of the time, for stale bonds too.
3. **Nothing is made up.** Every figure traces to the model, the statement page it came from, or a trade, and the tool
   declines to price what it cannot price.
4. **The arithmetic is right.** Bond math must reproduce prices the market itself printed.
5. **A practitioner finds it useful.** Someone who prices munis for a living should recognise the problem and the
   approach.

## Results

### 1 and 2. Market model on real MSRB trades

`python load_msrb.py data/raw/rtrs_extract.xlsx --out data/wrds_rtrs.csv` then `python evaluate_real.py`
(`reports/real_evaluation.md`). Data: the 582,025-row MSRB RTRS extract Eno sourced, cleaned to 191,105 trades in
16,548 CUSIPs (Mar 2 to Jun 30, 2026; 329,627 when-issued trades before the dated date and 46,058 exact duplicates
removed). Test set: the final 30 days, 71,647 trades the model never saw.

**What this extract lacks.** No buy/sell flag, no coupon (implied per CUSIP from price and yield) and no rating,
state, sector, size, call or insurance. So on real data the model runs on trade history, maturity, coupon and trade
size only, without the trade-side feature that was worth the most on simulated data. Errors are in basis points of
yield, and in price-equivalent points (prediction and actual converted to price with the same bond math).

| Time since the bond last traded | Test trades | Last-trade lookup | MuniPricer | 80% range coverage |
|---|---|---|---|---|
| Under 1 week | 59,300 | **6.7 bp** | 7.1 bp | 79% |
| 1 to 4 weeks | 5,813 | 10.5 bp | **9.4 bp** | 87% |
| 1 to 3 months | 1,178 | 12.7 bp | **11.8 bp** | 81% |
| 3 to 12 months | 26 | 30.5 bp | **17.0 bp** | 58% |
| No trade history | 5,330 | none available | 24.9 bp | 76% |
| **All test trades** | 71,647 | 7.1 bp (93% have a prior trade) | 8.7 bp (7.4 bp on the same 93%) | **79.4%** |

- **The honest headline.** On real trades the model does *not* beat the last-trade lookup overall. For bonds that
  traded in the past week (83% of test trades), the last trade is the better guide: 6.7 bp against 7.1 bp. The model
  wins once a bond has gone a week or more without trading, and is the only estimate at all for the 7% of trades in
  bonds with no earlier trade. That is the segment the tool was built for, but the stale buckets in this extract are
  small (26 trades at 3 to 12 months), because it is almost all early trading in new issues.
- **The range holds up on real data.** 79.4% coverage against an 80% target; 78.6% to 80.6% across three separate
  15-day windows. Model error across those windows: 8.8 ± 0.2 bp.
- **Against the linear baseline:** 8.7 bp against 15.0 bp.
- **What the real data exposed, and the fix.** The first real-data run scored 9.3 bp overall and lost to the lookup by
  more (8.0 against 7.1 bp on bonds with a prior trade). The cause was a design flaw invisible on simulated data: the
  model saw a bond's last trade only as a spread over the market benchmark *at that time*, so to predict "same yield as
  last time" it had to know how far the benchmark had moved since, and on real trades the benchmark is noisy (its
  maturity mix changes daily). Adding the last yield measured against *today's* benchmark cut the error to 8.7 bp and
  lifted coverage from 77.9% to 79.4%. On simulated data the same change made no difference (0.71 either way).
- **Design response in the app.** When a bond traded in the last week, the app now says the last trade is the better
  guide.

### 1 and 2 (continued). Market model on simulated trades

`python train.py` and `python evaluate.py` (`reports/evaluation.md`). Test set: the final 60 days, 9,968 trades the
model never saw. **These are simulated trades.** They show the method works and which design choices matter, not that
the tool is accurate in the market.

| Time since the bond last traded | Last-trade lookup (today) | MuniPricer | 80% range coverage |
|---|---|---|---|
| Under 1 week | 1.36 | **0.63** | 80% |
| 1 to 4 weeks | 1.43 | **0.78** | 79% |
| 1 to 3 months | 1.53 | **0.89** | 77% |
| 3 to 12 months | 1.81 | **1.01** | 79% |
| No trade history | none available | 2.78 | 86% |

Average price error in points per 100 of face value. The last-trade column was recomputed on Dec 9 on the same test
trades. Simulated trades carry a buy/sell flag and full reference data, which the real extract does not; that is most
of the gap between the simulated and real results. A linear regression baseline scores 1.39 overall against the model's 0.71.

- **Stable across time.** Four separate 30-day test windows, each with its own fit: error 0.71 ± 0.02, coverage
  79.6% ± 0.7%. One lucky window does not explain the result.
- **What each design choice is worth** (ablations, each retrained from scratch): removing trade size and side costs
  the most (0.71 to 1.15), then reference fields (0.83), then the bond's own history (0.81). Going back to the
  mid-quarter v1 target (absolute yield instead of spread) gives 0.88 and drops coverage to 77%.
- **Where it fails.** Bonds with no trade history miss by 2.78 points, so for them the tool mostly signals
  uncertainty (the range is about three times wider). The twenty worst misses are listed in the report; many are
  never-traded bonds.
- **Honest caveat on the comparison.** Part of the model's edge over the lookup is that it knows which side of the
  trade you are on. A careful holder could partly adjust for the dealer markup by hand.

### 4. Bond math against printed prices (real document)

`python evaluate_statement.py` (`reports/statement_evaluation.md`), on the City of Chicago's 462-page official
statement for $2.01B of O'Hare airport revenue bonds (Dec 2018, 34 CUSIPs).

- **34 of 34** printed prices reproduced from their printed yields to within **0.003 points** per 100, including
  premium bonds priced to the 2029 call.
- The statement reader's spread curve fits the 34 printed reoffering yields with a mean error of **4.09 bp** (13.83 bp
  before calibration). This is an in-sample fit: it shows the model can describe the issue's pricing, not that it
  predicts other issues.
- 31 of 31 indicators found in the document, each with a page number and quoted text.

### 3. Nothing is made up

Checked by `evaluate_statement.py` and `tests/test_statement.py` on the O'Hare statement:

| Outcome for the 34 O'Hare CUSIPs (priced as of Dec 1, 2026) | Count |
|---|---|
| Priced by the market model, inputs from the statement | 25 |
| Not priced: already redeemed | 7 |
| Not priced: taxable series, outside the tax-exempt model | 2 |

Eight of the nine market-model inputs come from the statement for every CUSIP. Bank-qualified status is not read, so
it is defaulted and the app lists it as defaulted. The taxable exclusion was added during the merge, after the first
merged run priced the taxable bonds with the tax-exempt model.

### Real trade data in the volume model

`munibond trades` on the same 582,025-trade MSRB extract (`examples/trade-calibration.txt`):
odd lots are 52.1% of trades but 2.49% of par; 42% of a new issue's first 90 days of trading happens before
settlement. These calibrate the trading-volume model. The extract contains no trades more than a year after issue, so
it cannot calibrate steady-state trading, and the tool says so rather than fitting it.

### 5. Expert review

On Dec 2, Ibukun demoed the statement workflow to Justin Marlowe, a municipal finance professor at the University of Chicago. He called the gap identification
"100% correct", said EMMA 2.0 still lacks this, and that the tool replicates work institutional analysts do by hand
daily. His recommendation, comparable bonds with their recent trading, is built (see the decision log). We have not yet
shown him the final version.

### Automated tests

`pytest -q`: **340 passed, 28 skipped** (Dec 9). The suite covers both halves and the bridge, never touches the
network, and runs on every push. The 28 skipped tests need the cached text of the O'Hare PDF, which is not in the
repository; they skip cleanly so a fresh clone runs green. Highlights:

- a buyer always pays more than a seller for the same bond (caught the backwards buy/sell labels at mid-quarter);
- no feature ever uses a future trade;
- callable premium bonds are priced to call, discount bonds to maturity;
- matured and taxable bonds are refused with a reason, not priced;
- comparable bonds exclude the bond itself and anything already matured.

## Failures, reported honestly

| Failure | How it showed up | What we did |
|---|---|---|
| Model drifted as rates moved (v1) | Errors grew from -0.05 to -0.12 yield points over the test window | Predict spread over a market benchmark |
| Calibration hid a broken model (v1) | 77% coverage came from aiming at 85% | Calibrate at 80%, per staleness bucket |
| Our own simulator fooled us | Removing trade history improved the model | Rebuilt the simulator with more bond-specific spread and thinner trading |
| Callable bonds collapsed to one yield | 2030 and 2053 maturities both at 3.627% | Price to worst at every step, project to final maturity |
| 22 years of interest in one coupon | Premium bonds rose to 190 before crashing to par | Accrue from the current period |
| Airport "upgrades" scored as credit news | 3 of 8 headlines flipped the signal | Rating words need a credit context |
| Taxable bonds priced by the tax-exempt model | First merged run on O'Hare | Refuse with a reason |
| Benchmark noise hid the bond's own last yield | First real-data run: 9.3 bp, lost to the lookup | Last yield against today's benchmark as a feature: 8.7 bp |
| **Model loses to the last trade for bonds traded this week** | Real data: 7.1 bp against 6.7 bp | Not fixed; the app tells the user to rely on the last trade for these bonds |
| Real extract lacks side, coupon and reference fields | Load report warnings | Side treated as inter-dealer, coupon implied per CUSIP, reference fields from a statement where one is supplied |
