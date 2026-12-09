# MSRB load report

Inputs: rtrs_extract.xlsx

## Column mapping

| MuniPricer column | Source column |
|---|---|
| `cusip` | `(cusip) CUSIP` |
| `trade_date` | `(trade_date) Trade Date` |
| `par_traded` | `(par_traded) The par value of the trade` |
| `price` | `(dollar_price) Dollar Price of the trade` |
| `yield` | `(yield) The yield of the trade` |
| `maturity_date` | `(maturity_date) Maturity date of the issue traded` |
| `dated_date` | `(dated_date) Dated date of the issue traded` |

## Cleaning

Rows in: 582,025. Rows kept: 191,105 (32.8%).

| Dropped because | Rows |
|---|---|
| missing price or yield | 13,147 |
| zero or missing coupon | 2,037 |
| when-issued (before dated date) | 329,651 |
| price outside 40-175 | 10 |
| yield outside -1 to 15 | 8 |
| exact duplicate | 46,067 |

- WARNING: 582,025 rows had no trade side (buy/sell/inter-dealer). They are loaded as `D` (inter-dealer), so the model cannot learn the dealer markup from them.

- WARNING: 568,878 rows had no coupon. It was implied from price and yield (rounded to 1/8), which understates the coupon of premium bonds priced to a call. Pass --ref with a coupon column to replace it.

## Reference fields

| Field | Source |
|---|---|
| `state` | parsed from description |
| `sector` | parsed from description |
| `rating` | default NR |
| `issue_size_mm` | default 20.0 |
| `callable` | default False |
| `bank_qualified` | default False |
| `insured` | default False |

## Output summary

- 191,105 trades across 16,548 CUSIPs, 2026-03-02 to 2026-06-30
- trade type mix: D 100%
- state: 1 values, top: UNK 100%
- sector: General Obligation 100%
- rating: NR 100%
- price median 105.22, yield median 3.93%, par median $50,000

- WARNING: 100% of rows have no state. Provide --ref or extend STATE_PATTERNS.
- WARNING: almost no ratings. The model will lean on description-derived sector and the trade history. An EMMA or Mergent reference file with ratings would help a lot.