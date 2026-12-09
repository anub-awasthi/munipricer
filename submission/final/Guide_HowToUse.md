# How to use MuniPricer

## In the browser (no install)

Open https://munipricer.streamlit.app. The app has three tabs.

### 1. Price a bond

Use this when you hold a bond and want to know what it is worth today.

1. **Describe the bond.** Either type its CUSIP (the 9-character ID on your statement) or choose *Enter the details
   myself* and fill in coupon, maturity, rating, state and sector. If you know the bond's last trade, add it: the range
   gets much narrower.
2. **Pick your trade size.** The app opens on the model trained on real MSRB trades. That file has no buy/sell flag,
   so the price is mid-market. To see the dealer markup feature, choose *Simulated market (demo)* at the top and pick
   *Buying from a dealer* or *Selling to a dealer*: dealers mark up when they sell to you and mark down when they buy.
3. **Read the result.**
   - *Price (per 100)*: the estimated price for every $100 of face value.
   - *80% range*: the real price should fall inside this range four times out of five. A wide range means the model is
     unsure, usually because the bond rarely trades.
   - *What drove this number*: each factor's push on the price, in points.
   - *Comparable bonds*: the 12 bonds most like yours, when they last traded and at what spread, and a price from the
     comps alone. If the comps price and the model price are far apart, look closer before trading.

### 2. Read an official statement

Use this when you want to understand a bond issue, or price every bond in it.

1. Choose a statement. The tab opens on the real Chicago O'Hare 2018 statement (462 pages, read in advance). You can
   also pick the short sample, or upload any text-based PDF official statement (from EMMA, for example). A long PDF
   takes up to a minute.
2. **Verdicts** at the top say whether the statement as a whole reads supportive or adverse for price and for
   trading activity.
3. **Every bond in the issue, priced.** One row per CUSIP: the market model's price and range today, and the
   statement's own value at issue. Matured bonds and taxable bonds are listed with the reason they are not priced.
4. **Look at one bond** to see its explanation, the source of every input (page numbers), and its comparable bonds.
5. **What the statement says, factor by factor.** 31 factors, each scored ▲ supportive or ▼ adverse, with the page.
   Open *Evidence* for the quoted text. *Download the full statement report* saves a standalone HTML report.

### 3. How it works

A short description of both halves and the market model's accuracy, by how recently a bond last traded.

## On your own computer

Python 3.10 or newer. On a Mac, run `brew install libomp` first.

```bash
git clone https://github.com/anub-awasthi/munipricer && cd munipricer
pip install -r requirements.txt
streamlit run app.py                                  # the app
pytest -q                                             # 340 tests, about 30 seconds
python evaluate.py                                    # market model evaluation -> reports/evaluation.md
python evaluate_statement.py                          # statement checks -> reports/statement_evaluation.md
python -m munibond analyze STATEMENT.pdf --cusip 167593L59   # statement reader from the command line
python -m munibond serve                              # its local interface for recurring runs
```

To retrain on real trades: put an MSRB export (WRDS or RTRS, `.csv` or `.xlsx`) in `data/raw/`, then

```bash
python load_msrb.py data/raw/*      # cleans it and writes reports/load_report.md (read the warnings)
python train.py data/wrds_msrb.csv --out models_real --test-days 30 --val-days 20
python evaluate_real.py data/wrds_msrb.csv     # model vs the last-trade lookup -> reports/real_evaluation.md
```

The raw trade file stays out of git (`.gitignore` excludes `data/wrds_*.csv` and `data/raw/`). The model the live app
uses is in `models_msrb/`: the trained trees, the daily benchmark, and one row per bond with its last trade. Rebuild
it with `python train.py data/wrds_rtrs.csv --out models_msrb --test-days 30 --val-days 20`.

## What it is not

A valuation check, not a quote and not advice. It does not price taxable or zero-coupon munis, read scanned PDFs, or
know about events after its data ends.
