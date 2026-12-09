# Working with executed-trade data

The tool reads an MSRB RTRS-style trade extract and uses it two ways: to set the
model's predictions against what actually traded, and to calibrate the volume
model against real market behaviour.

```bash
# Summarise an extract and see what it can calibrate
munibond trades TRADES.xlsx --cache .cache

# Write a calibrated model config
munibond trades TRADES.xlsx --calibrate calibrated-model.json

# Analyse a statement against executed trades
munibond analyze STATEMENT.pdf --trades TRADES.xlsx --cache .cache

# Use the calibrated coefficients
munibond analyze STATEMENT.pdf --model calibrated-model.json
```

## Input format

One row per trade. Columns are matched by name, so RTRS exports
(`(par_traded) The par value of the trade`), EMMA downloads (`Par Amount`) and
plain headers (`par`) all load without configuration.

| Field | Required | Also accepted as |
|---|---|---|
| `cusip` | yes | CUSIP |
| `trade_date` | yes | Trade Date, date of trade |
| `par_traded` | yes | par value, par amount, quantity |
| `dollar_price` | no | price |
| `yield` | no | |
| `dated_date` | no | dated date |
| `maturity_date` | no | maturity |

`.xlsx`, `.xlsm`, `.csv` and `.tsv` are all read. Dates may be Excel serials,
ISO (`2026-04-01`) or US (`4/1/2026`). Yields are taken as percentages and
stored as decimals.

Large extracts are parsed by streaming, and `--cache` keeps a flat copy keyed on
the source file's size and modification time, which takes a repeat run of a
26 MB file from about 25 seconds to under 4.

## Realised versus predicted

For every CUSIP that appears in both the statement and the trade file, the
report compares:

- predicted trades per year against the actual count, annualised over the
  file's window, as a ratio
- predicted average trade size against the observed median
- predicted odd-lot share against the observed share
- predicted fair price against the median traded price, and the yield error in
  basis points

If none of the statement's CUSIPs appear in the file, that is stated plainly
rather than shown as an empty table. The file is still used as a market sample.

## What a sample can and cannot calibrate

`munibond trades` reports its own limits rather than fitting a parameter the
data cannot support. The checks it makes:

- **Is there any seasoned trading?** If almost every trade is within a year of
  issue, the sample measures new-issue behaviour. It cannot calibrate the
  steady-state trade count or the first-year multiple, because it contains no
  steady state to compare against.
- **Is par outstanding known?** A trade extract carries par *traded*, not par
  *outstanding*. Total par traded stands in for issue size when fitting the
  size-to-frequency slope, and measurement error in an explanatory variable
  biases a slope toward zero, so the fitted value is a lower bound. It is
  therefore **not** applied unless you pass `--use-size-slope`.
- **Is the window long enough?** Under 270 days, annualised figures extrapolate
  from less than a year and carry that period's seasonality.

What is applied by default: the odd-lot share and average trade size per size
bucket, both directly observed, and the seasoning curve.

## Worked example

A 582,025-trade RTRS extract covering October 2025 to June 2026:

```
582,025 trades in 41,953 CUSIPs
window: 2025-10-24 to 2026-06-30 (250 days)
trade size: median $75,000, mean $682,191
odd lots: 52.1% of trades, 2.49% of par

odd-lot share by CUSIP size:
  Small (<$5M)        55.1%   median trade $200,714
  Medium ($5-50M)     51.6%   median trade $932,000
  Large (>=$50M)      48.4%   median trade $2,059,744

seasoning, from 10,102 issues observed 90+ days after issue:
  when-issued (before settlement)     42.0%
  days 0-30                           26.3%
  days 31-90                          26.2%
  days 91-365                          5.6%

trades per CUSIP per day, by age:
  days 0-7       0.2057
  days 8-30      0.1391
  days 31-60     0.0883
  days 61-90     0.0724

size to frequency: log10(trades) = -1.848 + 0.412 x log10(par traded)
  (n=41,426, R^2=0.29)
```

Two results worth drawing out.

**Odd lots are most trades but almost no par.** 52.1% of trades are under
$100,000, yet they move 2.49% of the par. The share barely moves with issue
size (55% to 48%), which is flatter than the tool previously assumed — small
CUSIPs are not nearly as odd-lot-dominated as a size-bucket rule of thumb
suggests, and the calibration corrects that.

**New-issue trading is front-loaded and decays fast.** 42% of a new issue's
first ninety days of trading happens *before settlement*, in the when-issued
market, and daily intensity falls by a factor of about 2.8 from the first week
to the third month. Only issues observed for at least 90 days are counted, so
the later bands are not understated by the file simply ending.

That extract contained no trades more than a year after issue, so the tool
declined to recalibrate the steady-state trade count from it and said so.
