# Methodology

How the tool gets from a PDF to a price and a trade-volume estimate, and what
each step assumes.

## 1. Text extraction

`pypdf` gives a text layer per page. Two artefacts of justified legal typesetting
break naive matching and are repaired in `textutils.normalize`:

- stray spaces inside words — `Make Who le Period`, `stable outlo ok`,
  `U n i t e d A i r l i n e s`
- hyphenation across line breaks — `redemp-\ntion`

Newlines become single spaces so a sentence spanning three lines matches as one
string. Page boundaries are tracked separately, so any match maps back to a PDF
page number for the evidence citation. `textutils.loose()` builds a pattern that
tolerates an optional space between any two characters, used for the keywords
that matter.

Scanned statements have no text layer and need OCR first.

## 2. Maturity schedule

Official statements present the schedule two ways on the inside cover pages, and
both are parsed:

**Serial maturities**, one row per year:

```
2030 1,030,000 5.000 112.889† 3.470 167593K27 US167593K272
```

**Term bonds**, as labelled prose:

```
$115,070,000 Term Bond Due January 1, 2043††; Interest Rate: 4.00%;
Price: 95.963%; Yield: 4.270%; CUSIP: 167593L42; ISIN: US167593L429
```

The dagger markers are resolved from the page's own footnote legend rather than
assumed, because the convention varies by issuer. **Each marker run is matched
whole**: `††` is its own marker, not two instances of `†`. Treating them as
nested makes every insured maturity read as priced-to-call — on the O'Hare deal
that mislabelled the 2043 BAM-insured bond and the 2053 AGM-insured bond.

## 3. Indicator extraction

One extractor per framework indicator, each returning the normalised metrics the
scoring rules consume, a human-readable value, and the page plus quote it came
from. Extractors never raise: a statement that does not discuss an indicator
reports `found=False`, and the report shows the framework coverage.

Several extractors needed care beyond a keyword search:

- **Customer concentration.** Statements give both per-carrier shares ("United
  Airlines … accounted for 45.0 percent") and a combined figure ("United and
  American … together accounted for approximately 80.5%"). A subject naming two
  carriers is skipped, and the combined disclosure is kept separately as the
  better estimate of two-name exposure.
- **Sources and uses.** The same row labels ("Debt Service Reserve",
  "Capitalized Interest") appear in balance-sheet tables stated in *thousands*
  elsewhere in the document, so the search is confined to the sources-and-uses
  table. "USES OF FUNDS" also appears in the table of contents, so every
  occurrence is tried and the window that actually yields table rows is kept.
  Within a row, the **total is the largest figure**, which also survives a
  column mangled by justification (`45,101,0 86.42`).
- **Coverage ratios.** Read from the statistical appendix's `COVERAGE RATIO`
  row, which gives the full year-by-year series, falling back to a sentence
  stating a multiple.
- **Growth rates.** Taken from the statement's own compound-annual-growth-rate
  block when it has one, rather than derived from two sentences — a rate
  computed off a cycle low is a different and misleading number.

## 4. Scoring

Each indicator is scored on one **-2 to +2** scale per dimension, where positive
means supportive of a higher price (price score) or more trading (volume score).
Rules live in `data/framework.json`:

| Type | Use |
|---|---|
| `bands` | a numeric metric mapped to a score by range |
| `bool` | a flag, with a score for true and for false |
| `map` | a categorical value mapped to a score |
| `fixed` | a constant score for a data point whose presence is the signal |
| `none` | context only, not scored |

Conversion to model inputs:

```
price_bp_effect   = -score × bp_scale        # positive score tightens the spread
volume_multiplier = (1 + pct_scale/100) ^ score
```

Scores within ±0.25 read as *neutral* rather than being forced to a direction.
The composite is the mean over the indicators the document actually answered, so
a statement that is silent on half the framework is not dragged toward zero by
the silence.

**Per-CUSIP indicators.** Tax status, insurance, coupon, call features and CUSIP
size vary from maturity to maturity. They are scored for direction at issue level
but contribute no issue-wide basis points; their effect is applied per CUSIP in
the structure adjustment. Without this they would be counted twice.

## 5. Bond math

Semi-annual coupons on a 30/360 basis. Two conventions are implemented:

**Regular-period** (`price_from_yield`) — the standard annuity formula, used when
dates are unknown.

**Schedule-based** (`price_from_schedule`) — coupon dates stepped back from the
redemption date, each cash flow discounted at its own fractional period, with the
first coupon paying interest accrued from the dated date and accrued interest to
settlement deducted to give a clean price.

The schedule version matters. A new issue is dated at delivery, so its first
coupon period is irregular, and many issues skip the first short period
("interest payable January 1 and July 1, **commencing July 1, 2019**"), which the
tool extracts. On the O'Hare 2020 serial the regular-period approximation is off
by 13.6 bp; the schedule version reproduces the statement's price to 0.0004 of a
point.

Two related subtleties:

- **Accrued interest.** When the first short period is skipped, the coupon date
  one period before the first payment can itself still fall after settlement.
  Stepping back only one period then produces a *negative* accrual, which
  inflates the price by the amount of the skipped coupon. `_accrual_start` steps
  back until it is on or before settlement, then floors at the dated date.
- **Price to worst.** For a premium callable the call date is the worst case and
  for a discount bond the maturity is, so both are priced and the lower taken.

### Validation

Pricing each of the 34 O'Hare CUSIPs at its *stated* yield reproduces the
statement's *stated* price to within **0.003 of a point** — across short serials,
premium callables, deep-discount term bonds and the taxable par bonds. This is a
joint check on the parser and the math: a misread coupon, price, yield or call
flag would show up immediately. These prices are the test vectors in
`tests/test_bondmath.py`.

## 6. Price model

```
predicted yield = benchmark(years to maturity)
                + credit spread
                + structure adjustment
```

**Credit spread** = a base for the rating notch, plus a tenor slope, plus the sum
of the framework's issue-level indicator effects, floored at
`min_credit_spread_bp`.

**Spread tenor is years to final maturity, not years to worst.** A premium bond
priced to a 2029 call still exposes the holder to the credit until 2053 if it is
not called, and the market quotes it off the 2053 point of the scale. Using the
call tenor collapses every callable in a deal onto one predicted yield — on the
O'Hare deal that gave the 2030 and 2053 maturities the same 3.627% against actual
reoffering yields of 3.47% and 4.20%. The call date is used only to shorten the
cash flows when converting yield to price.

**Structure adjustment**, itemised per CUSIP so the report shows the breakdown:

| Term | Effect |
|---|---|
| AMT | + the measured or configured AMT penalty |
| Insurance | − the insurance benefit |
| Discount coupon | + per point below par (de minimis proximity risk) |
| De minimis breach | + per point below the 0.25%-per-year threshold |
| Optional call | + a call premium when priced to call |
| Make-whole call | − a small credit, since it protects the investor |
| Small CUSIP | + per order of magnitude below the reference par |

**The AMT penalty is measured from the issue itself.** Where the same maturity
year and coupon appear in both an AMT and a non-AMT series, the yield difference
is this credit's own AMT penalty — no assumption needed. On the O'Hare deal,
**21.7 bp** from the 2036–2039 maturities that appear in both 2018A and 2018B.

**Taxable series** are priced off the Treasury curve with a separate spread base,
because they compete with corporates for a different buyer base.

## 7. Calibration

An official statement reports an actual reoffering yield for every CUSIP. Rather
than fit one opaque regression, four parameters are fitted in order, each from
the subset of bonds that identifies it, so every fitted number keeps its meaning:

1. **Spread level and tenor slope** — par-weighted least squares on the
   tax-exempt premium and par bonds, which carry no discount effect. Absorbs the
   level and shape error in an approximate benchmark curve.
2. **Discount-coupon penalty** — from the mean residual of the tax-exempt
   discount bonds, the only bonds whose yields carry that effect.
3. **Taxable level** — from the taxable series, fitted last so it sees the final
   tenor slope.

The model's structure is untouched throughout: rating, tax status, insurance,
call and liquidity effects keep whatever the framework and config say.

On the O'Hare deal this moves the mean absolute error from **13.8 bp to 4.1 bp**
across all 34 CUSIPs, RMSE 5.3 bp, worst case 14.3 bp. The two worst residuals
are the $655,000 2021 serial, where the liquidity premium dominates, and the
AGM-insured 2053 discount bond, where insurance and discount effects interact.

Run with `--no-fit` to see the uncalibrated model.

## 8. Volume model

```
trades per year = 10 ^ (intercept + slope × log10(par))
                  × tax status × insurance × coupon × call × term × issue score
```

Size is the dominant term: a $400M term bond is held by many institutions and
quoted by many dealers, while a $655,000 serial may trade a handful of times a
year. Multipliers follow the framework's volume rationales — non-AMT bonds trade
more than AMT, taxable bonds trade less often but in larger clips, insured bonds
attract retail, discount coupons get harder to move, term bonds are the
institutional trading vehicles. A first-year multiple reflects the heavy trading
as a new issue settles into final hands.

Average trade size and odd-lot share come from the CUSIP's size bucket, and
transaction cost is estimated from them:

```
cost (bp) = base effective spread × size factor × (100 / price)
```

anchored on published MSRB transaction-cost research — average effective spreads
near half a point, odd lots costing roughly 2.4× blocks, and costs rising as a
share of price when prices fall because dealer mark-ups are relatively fixed in
dollar terms.

**The levels are order-of-magnitude estimates.** The shape — what trades more
than what, and roughly by how much — is the defensible part. Unlike the price
model there is nothing in the document to calibrate against, so recalibrate
`volume.log_par_intercept` against EMMA trade history for the credit before
treating a trade count as a forecast.

## What would make this better

- Calibrate the volume model against actual EMMA trade history, which would turn
  the counts from estimates into fitted predictions.
- Replace the bundled approximate curves with a licensed AAA MMD scale.
- Extend the framework with sector-specific indicator sets for water and sewer,
  toll road and higher education credits, so coverage on those issues matches
  what it is on airports.
- Parse the debt service schedule to compute each term bond's average life from
  its sinking-fund payments, instead of approximating with the maturity.
