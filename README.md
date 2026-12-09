# MuniPricer

Fair-price estimates for municipal bonds that rarely trade. AI Essentials final project, Chicago Booth, Fall 2026.
Team: Anubhav Awasthi, Ibukun Agbaje, Eno Okon.

Enter a CUSIP (or describe the bond), or upload the bond's official statement. Get a predicted price per 100 of face
value, an 80% range, a plain-English explanation of what drove the number, and, with a statement, a 31-factor
credit scorecard that cites the page behind every finding. Built for small holders and local treasurers who do not
have a Bloomberg terminal.

## Two halves, one tool

The final version merges two tools the team built in parallel after the mid-quarter update.

| | Market model (Anubhav) | Statement reader (Ibukun), `munibond/` |
|---|---|---|
| Question it answers | What would this bond trade at today? | What does the issuer's own disclosure say about it? |
| Input | Trade history (MSRB layout) | The official statement PDF, CUSIPs, trade extracts |
| Method | LightGBM on spread over a market benchmark, quantile range, conformal calibration, SHAP explanations | 31 rule-based extractors with page citations, judgement-weighted scorecard, bond math verified against the filing, spread curve calibrated to reoffering yields |
| Evidence | Rolling backtest, ablations (simulated trades) | Reproduces all 34 stated prices in the 462-page O'Hare 2018 statement; 4.09 bp mean fit error; 582,025 real trades |

`statement.py` joins them. The statement supplies the reference fields MSRB trade files lack (coupon, maturity,
rating, issue size, call date, insurer, state, sector), each with its page; the market model prices each CUSIP from
those fields; and a callable bond is priced **to worst** with the statement reader's bond math. The app's
*Read an official statement* tab shows both views side by side. Why the halves were merged this way, and what was
taken from each, is in [`docs/decision-log.md`](docs/decision-log.md).

Rules carried across from the statement reader: never invent a number (matured and taxable bonds get a reason, not a
price; defaulted inputs are listed), and every figure carries its source.

## Quick start

Python 3.10 or newer. On a Mac, `brew install libomp` first (LightGBM needs it).

```bash
pip install -r requirements.txt
python make_synthetic.py      # builds data/trades_synthetic.csv (about a second)
python train.py               # trains, evaluates, saves models/ (about 30 seconds)
streamlit run app.py          # opens the app; it trains itself on first launch if models/ is missing
```

Other commands:

```bash
python predict.py <CUSIP>                        # price one bond from the command line
python evaluate.py                               # rolling backtest, ablations, error report -> reports/
python export_demo.py                            # refresh demo_data.json for the web demo
python explain_llm.py <CUSIP>                    # compare template vs Claude-rewritten explanation (needs ANTHROPIC_API_KEY)
pytest -q                                        # all tests, both halves (about 30 seconds)
python -m munibond analyze STATEMENT.pdf --cusip 167593L59   # statement reader on its own (see docs/statement/)
python -m munibond serve                         # the statement reader's local interface for recurring runs
```

## Real data from WRDS

This is the critical path. Nothing in the accuracy numbers means anything until the model is retrained on real trades.

1. Log in to [WRDS](https://wrds-www.wharton.upenn.edu) with Booth credentials. If you have no account, email the Booth
   library or the Kilts Center and ask for a student account with the **MSRB** dataset. Allow one to two days.
2. Open the MSRB transaction data, pick a date range (6 to 12 months is plenty), and export as CSV. Keep every column;
   the loader picks the ones it needs. Save the export under `data/raw/`.
3. Run the loader. It matches column names loosely, so WRDS, MSRB academic-file and EMMA layouts all work:

   ```bash
   python load_msrb.py data/raw/*.csv                              # -> data/wrds_msrb.csv + reports/load_report.md
   python load_msrb.py data/raw/trades.xlsx                        # RTRS extracts too ("(par_traded) ..." headers)
   python load_msrb.py data/raw/*.csv --ref data/raw/emma_ref.csv  # also join rating, size, call, insured, BQ by CUSIP
   ```

   Read `reports/load_report.md`. It lists what was dropped and where each reference field came from. MSRB trade data
   carries no rating, sector, issue size, call, insurance or bank-qualified field. Without a reference file the loader
   parses state and sector from the security description, sets rating to `NR`, issue size to $20M and the flags to
   false. The model still runs (trade history does most of the work) but a reference file from EMMA, Mergent or
   Bloomberg keyed by CUSIP will help a lot.
4. Retrain and evaluate:

   ```bash
   python train.py data/wrds_msrb.csv --out models_real
   python evaluate_real.py data/wrds_msrb.csv     # against the last-trade lookup -> reports/real_evaluation.md
   python export_demo.py
   ```

   Expect worse numbers than synthetic. Real spreads are messier, and real reference data is thinner.

The trade file layout the model expects (what `load_msrb.py` produces and `make_synthetic.py` imitates):

| Column | Meaning |
|---|---|
| `cusip` | 9-character ID |
| `trade_date`, `maturity_date`, `dated_date` | YYYY-MM-DD |
| `trade_type` | MSRB convention: `D` inter-dealer, `P` dealer **purchase from** a customer (the customer sold), `S` dealer **sale to** a customer (the customer bought) |
| `par_traded` | face value traded, dollars |
| `price` | per 100 |
| `yield` | percent |
| `coupon` | percent (zero-coupon bonds are dropped) |
| `state`, `sector`, `rating`, `issue_size_mm`, `callable`, `bank_qualified`, `insured` | bond reference fields |

RTRS extracts without a trade side or a coupon still load: the side is set to inter-dealer and the coupon is implied
from price and yield, and the load report counts both so nobody mistakes a filled value for a reported one.

## How the model works

- **Target is spread, not yield.** The model predicts a bond's spread over a trailing 3-day market benchmark (the mean
  yield of every trade in the market). Trees cannot extrapolate, so a model trained on absolute yield is anchored to
  the rate level it saw in training and drifts as rates move. In spread space the benchmark carries the level and the
  model only learns what is bond-specific. On synthetic data this cut price MAE from 0.85 to 0.71 and fixed the
  range coverage. The bond-history features are spreads too, for the same reason.
- **Features.** Coupon, years to maturity, rating, issue size, callable, insured, bank qualified, trade size, trade
  type, state, sector, plus history computed only from earlier trades: this bond's last trade (as a spread), days since
  it traded, the trailing 30-day spread of similar bonds (same rating and maturity bucket), and a 7-day market
  momentum term.
- **Model.** LightGBM with a Huber loss, early-stopped on a validation slice. Ridge regression as the baseline.
- **Split by time, never shuffled.** Last 60 days are the test set, the 45 days before that are for early stopping and
  calibration, everything earlier is for fitting. `evaluate.py` also runs a rolling backtest over four 30-day windows.
- **Range.** Two more LightGBM models predict the 10th and 90th percentile of spread. A conformal adjustment fit on the
  validation slice widens the band so it covers 80% out of sample, with a separate margin for each staleness bucket
  (bonds with no trade history get a much wider range).
- **Explanations.** LightGBM's built-in SHAP contributions give each feature's push on spread, converted to a price
  impact using the bond's duration and turned into template sentences. The optional Claude rewrite (`explain_llm.py`)
  only changes wording and is checked to keep every number.

## Results on real MSRB trades

191,105 trades from a 582,025-row RTRS extract (Mar to Jun 2026), last 30 days held out. Full report:
`reports/real_evaluation.md`. The extract has no buy/sell flag and no reference fields.

| Time since the bond last traded | Last-trade lookup | MuniPricer | 80% range coverage |
|---|---|---|---|
| Under 1 week | **6.7 bp** | 7.1 bp | 79% |
| 1 to 4 weeks | 10.5 bp | **9.4 bp** | 87% |
| 1 to 3 months | 12.7 bp | **11.8 bp** | 81% |
| 3 to 12 months (26 trades) | 30.5 bp | **17.0 bp** | 58% |
| No trade history | none | 24.9 bp | 76% |

The last trade is the better guide for a bond that traded this week; the model wins once a bond goes quiet.

## Current results (synthetic data)

These describe the pipeline, not the market. See `reports/evaluation.md` for the full report with charts.

| | Price MAE (points per 100) |
|---|---|
| Ridge baseline | 1.39 |
| LightGBM, v1 target (absolute yield) | 0.88 |
| LightGBM, spread target | **0.71** |

| Time since the bond last traded | Price MAE | 80% range coverage |
|---|---|---|
| Under 1 week | 0.63 | 80% |
| 1 to 4 weeks | 0.78 | 79% |
| 1 to 3 months | 0.87 | 78% |
| 3 to 12 months | 1.02 | 78% |
| No trade history | 2.76 | 83% |

Rolling backtest over four 30-day windows: MAE 0.71 ± 0.02, coverage 79.4% ± 0.4%.

## Files

| File | What it does |
|---|---|
| `make_synthetic.py` | Builds a simulated trade file in the MuniPricer layout (heavy-tailed activity, 35 bps bond-specific spread) |
| `load_msrb.py` | Turns a raw WRDS/MSRB export into that layout; cleaning, reference join, load report |
| `features.py` | Feature engineering shared by training and inference, benchmark, bond math |
| `train.py` | Split, baseline, LightGBM, quantile models, per-staleness calibration, saves `models/` |
| `evaluate.py` | Rolling backtest, ablations, error analysis, charts -> `reports/` |
| `predict.py` | `MuniPricer` class: price one bond, range, contributions, explanation |
| `explain_llm.py` | Optional Claude rewrite of the explanation |
| `app.py` | Streamlit app |
| `export_demo.py` | Precomputes predictions for the web demo (`demo_data.json`) |
| `web/index.html` | Shareable web demo (no model runtime) |
| `statement.py` | Bridge: statement fields to model inputs, price to worst, cross-check against the statement value |
| `statement_ui.py` | The app's *Read an official statement* tab |
| `munibond/` | Ibukun Agbaje's statement reader (MIT, see `LICENSE-munibond`); its own guide is `docs/statement/CONTEXT.md` |
| `examples/` | Statement reader outputs for the real O'Hare 2018 statement (the app's default statement example) |
| `docs/statement/` | Statement reader docs: methodology, the 31 factors, trade data, price feeds |
| `tests/` | pytest suite for both halves and the bridge, also run by GitHub Actions on every push |

`models/` (simulated market) and `models_msrb/` (trained on real MSRB trades, Mar to Jun 2026) are in git so the
deployed app loads at once. `data/trades_synthetic.csv` and the raw MSRB extract are not.

## Deploying the app

Streamlit Community Cloud: point it at this repo and `app.py`. The app opens on the real-data model in
`models_msrb/` and offers the simulated market as a demo; both are committed, so nothing trains at launch. To use the Claude rewrite there, add `ANTHROPIC_API_KEY` under the
app's secrets.
