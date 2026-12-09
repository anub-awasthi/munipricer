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

### 1 and 2. Market model: price error and range coverage (simulated trades)

`python train.py` and `python evaluate.py` (`reports/evaluation.md`). Test set: the final 60 days, 9,968 trades the
model never saw. **These are simulated trades.** They show the method works and which design choices matter, not that
the tool is accurate in the market.

| Time since the bond last traded | Last-trade lookup (today) | MuniPricer | 80% range coverage |
|---|---|---|---|
| Under 1 week | 1.36 | **0.63** | 80% |
| 1 to 4 weeks | 1.43 | **0.78** | 79% |
| 1 to 3 months | 1.53 | **0.87** | 78% |
| 3 to 12 months | 1.81 | **1.02** | 78% |
| No trade history | none available | 2.76 | 83% |

Average price error in points per 100 of face value. The last-trade column was recomputed on Dec 9 on the same test
trades. A linear regression baseline scores 1.39 overall against the model's 0.71.

- **Stable across time.** Four separate 30-day test windows, each with its own fit: error 0.71 ± 0.02, coverage
  79.4% ± 0.4%. One lucky window does not explain the result.
- **What each design choice is worth** (ablations, each retrained from scratch): removing trade size and side costs
  the most (0.71 to 1.15), then reference fields (0.83), then the bond's own history (0.81). Going back to the
  mid-quarter v1 target (absolute yield instead of spread) gives 0.88 and drops coverage to 76%.
- **Where it fails.** Bonds with no trade history miss by 2.76 points, so for them the tool mostly signals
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

### Real trade data (not yet used to train the price model)

`munibond trades` on the 582,025-trade MSRB extract (Oct 2025 to Jun 2026, `examples/trade-calibration.txt`):
odd lots are 52.1% of trades but 2.49% of par; 42% of a new issue's first 90 days of trading happens before
settlement. These calibrate the trading-volume model. The extract contains no trades more than a year after issue, so
it cannot calibrate steady-state trading, and the tool says so rather than fitting it.

### 5. Practitioner review

We demoed the statement workflow to Justin, a municipal bond market practitioner. He called the gap identification
"100% correct", said EMMA 2.0 still lacks this, and that the tool replicates work institutional analysts do by hand
daily. His recommendation, comparable bonds with their recent trading, is built (see the decision log). We have not yet
shown him the final version.

### Automated tests

`pytest -q`: **338 passed, 28 skipped** (Dec 9). The suite covers both halves and the bridge, never touches the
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
| **Price model still on simulated trades** | Not fixed | Loader now reads the real extract; retraining is the first next step |
