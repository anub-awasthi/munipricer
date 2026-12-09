# Indicator framework

**O'Hare 2018 OS predictive data points** (v1.0.0)

Source: `O_Hare_2018_OS_Predictive_Data_Points.xlsx (Predictive Data Points tab)`

31 official-statement data points that may predict municipal bond price and trade volume, transcribed from O_Hare_2018_OS_Predictive_Data_Points.xlsx. Each indicator carries a scoring rule that turns the extracted value into a -2..+2 verdict for price and for trade volume, plus the basis-point and trade-count effects used by the prediction models.

Scores run from **-2** to **+2**, where positive means the evidence in the
filing is supportive of a higher price (price score) or of more trading
(volume score). Each score converts into basis points on the credit spread and
a multiplier on the expected trade count; `bp_scale` and `pct_scale` below are
the size of those effects per score point.

Indicators marked **per CUSIP** are reported at issue level for direction but
applied inside the per-CUSIP structure adjustment of the price model, so their
effect is not also added to the issue-wide spread.

## Issue structure

### 1. Total par amount

- **Spreadsheet row:** Total par amount
- **Model feature:** `log(issue_par)`
- **Hypothesis:** Larger size -> lower yield, higher volume
- **Usually found in:** cover page
- **Why it may move price:** Large, benchmark-size deals usually carry a smaller liquidity premium, so they price tighter than small issues of similar credit.
- **Why it may move volume:** Bigger issues spread across more holders and dealers, so more secondary trading; size is one of the strongest predictors of muni trade frequency.
- **Price scoring:** `issue_par`: 0–2.5e+07 → -2; 2.5e+07–1e+08 → -1; 1e+08–5e+08 → +0.5; 5e+08–1e+09 → +1.5; 1e+09–+ → +2 · 4 bp per point
- **Volume scoring:** `issue_par`: 0–2.5e+07 → -2; 2.5e+07–1e+08 → -1; 1e+08–5e+08 → +0.5; 5e+08–1e+09 → +1.5; 1e+09–+ → +2 · 6% per point
- **Framework theme:** Liquidity / transaction-cost trends

## Tax status

### 2. AMT series present · **per CUSIP**

- **Spreadsheet row:** Series 2018A: AMT
- **Model feature:** `is_AMT (0/1)`
- **Hypothesis:** AMT -> higher yield, lower retail volume
- **Usually found in:** cover page; inside cover
- **Why it may move price:** AMT bonds have to pay more yield because the buyer base excludes investors subject to the alternative minimum tax.
- **Why it may move volume:** Fewer buyers (individuals subject to AMT avoid it; some funds restrict it), so retail trading is likely thinner than in non-AMT bonds.
- **Price scoring:** `has_amt`: true → -1, false → +0
- **Volume scoring:** `has_amt`: true → -1, false → +0
- **Framework theme:** Tax exemption

### 3. Non-AMT tax-exempt series present · **per CUSIP**

- **Spreadsheet row:** Series 2018B: Non-AMT tax-exempt
- **Model feature:** `is_tax_exempt (0/1)`
- **Hypothesis:** Non-AMT -> lowest yield, highest retail volume
- **Usually found in:** cover page; inside cover
- **Why it may move price:** Broadest tax-exempt buyer base, so lowest yields of the series at comparable maturities.
- **Why it may move volume:** Appeals to retail and muni funds, so likely the most frequent odd-lot trading.
- **Price scoring:** `has_non_amt`: true → +1, false → +0
- **Volume scoring:** `has_non_amt`: true → +1, false → +0
- **Framework theme:** Tax exemption

### 4. Taxable series present · **per CUSIP**

- **Spreadsheet row:** Series 2018C: Taxable
- **Model feature:** `is_taxable (0/1)`
- **Hypothesis:** Taxable -> Treasury-linked pricing, block-size trades
- **Usually found in:** cover page; inside cover
- **Why it may move price:** Priced as a spread to Treasuries/corporates rather than the muni curve, so it moves with the taxable market.
- **Why it may move volume:** Draws non-traditional buyers (insurers, pensions, foreign investors), so likely fewer but larger institutional block trades.
- **Price scoring:** `has_taxable`: true → +0, false → +0
- **Volume scoring:** `has_taxable`: true → -0.5, false → +0
- **Framework theme:** Tax exemption

### 5. In-state income tax treatment

- **Spreadsheet row:** Illinois state tax
- **Model feature:** `state_tax_exempt (0/1)`
- **Hypothesis:** Not state-exempt -> higher yield, lower in-state retail volume
- **Usually found in:** cover page; TAX MATTERS
- **Why it may move price:** Losing the usual in-state tax advantage means local investors may need a higher yield.
- **Why it may move volume:** Less of the home-state retail demand that normally drives muni trading.
- **Price scoring:** `state_tax_exempt`: true → +1, false → -1 · 3 bp per point
- **Volume scoring:** `state_tax_exempt`: true → +1, false → -1 · 6% per point
- **Framework theme:** Tax exemption

## Security

### 6. Type of pledge

- **Spreadsheet row:** Type of pledge
- **Model feature:** `is_revenue_bond (0/1); sector`
- **Hypothesis:** Revenue bond -> higher yield, event-driven volume
- **Usually found in:** cover page; SECURITY FOR THE BONDS
- **Why it may move price:** Revenue bonds typically yield more than general obligation bonds; credit depends on the enterprise rather than taxing power.
- **Why it may move volume:** Trades react to news about the pledged enterprise (traffic, airline health, utility demand).
- **Price scoring:** `is_revenue_bond`: true → -1, false → +1 · 3 bp per point
- **Volume scoring:** `is_revenue_bond`: true → +0.5, false → +0 · 3% per point
- **Framework theme:** GO vs. revenue bonds

### 7. Lien position and parity debt outstanding

- **Spreadsheet row:** Lien and parity debt
- **Model feature:** `parity_debt_outstanding`
- **Hypothesis:** More comparables -> more accurate pricing, higher liquidity
- **Usually found in:** SECURITY / AIRPORT OBLIGATIONS
- **Why it may move price:** A large family of same-credit bonds gives many secondary-market comparables, which supports price discovery and tighter pricing.
- **Why it may move volume:** A well-known, heavily issued credit has many dealers making markets, so it trades more readily.
- **Price scoring:** `parity_debt`: 0–5e+08 → -1; 5e+08–2e+09 → +0; 2e+09–5e+09 → +1; 5e+09–+ → +1.5 · 3 bp per point
- **Volume scoring:** `parity_debt`: 0–5e+08 → -1; 5e+08–2e+09 → +0; 2e+09–5e+09 → +1; 5e+09–+ → +1.5 · 5% per point
- **Framework theme:** Liquidity

## Credit

### 8. Underlying ratings

- **Spreadsheet row:** Underlying ratings
- **Model feature:** `rating_notch (numeric); n_ratings`
- **Hypothesis:** Higher rating -> lower yield; rating actions -> volume spikes
- **Usually found in:** RATINGS
- **Why it may move price:** Ratings are the main driver of credit spread. A missing major agency can exclude rating-constrained buyers.
- **Why it may move volume:** Rating changes or outlook changes often trigger bursts of trading.
- **Price scoring:** `rating_notch`: 1–2 → +2; 2–4 → +1.5; 4–6 → +0.5; 6–8 → -0.5; 8–11 → -1.5; 11–+ → -2 · 12 bp per point
- **Volume scoring:** `n_ratings`: 0–1 → -1; 1–2 → -0.5; 2–3 → +0.5; 3–+ → +1 · 4% per point
- **Framework theme:** Credit ratings

### 9. Bond insurance · **per CUSIP**

- **Spreadsheet row:** Bond insurance
- **Model feature:** `is_insured (0/1); insurer`
- **Hypothesis:** Insured -> lower yield, more retail trades
- **Usually found in:** cover page; BOND INSURANCE; RATINGS
- **Why it may move price:** Insurance lifts the rating, which should lower the yield versus uninsured bonds of the same credit.
- **Why it may move volume:** Insured bonds are favoured by retail buyers, so they may trade more often in small lots.
- **Price scoring:** `any_insured`: true → +1, false → +0
- **Volume scoring:** `any_insured`: true → +0.5, false → +0
- **Framework theme:** Credit ratings / bond insurance

## Coupon and price

### 10. Premium vs. discount coupons · **per CUSIP**

- **Spreadsheet row:** Premium vs. discount coupons
- **Model feature:** `coupon; price_premium`
- **Hypothesis:** Discount coupon -> higher yield, lower liquidity in rising rates
- **Usually found in:** inside cover maturity schedule
- **Why it may move price:** Discount bonds risk falling below the tax de minimis threshold when rates rise, so they carry wider yields.
- **Why it may move volume:** Discount bonds can become hard to sell after rate rises; transaction costs as a percent of price rise when prices fall.
- **Price scoring:** `discount_share`: 0–0.05 → +1; 0.05–0.25 → +0; 0.25–0.5 → -1; 0.5–+ → -1.5
- **Volume scoring:** `discount_share`: 0–0.05 → +0.5; 0.05–0.25 → +0; 0.25–0.5 → -0.5; 0.5–+ → -1
- **Framework theme:** Interest-rate risk; transaction costs

## Call features

### 11. Optional par call · **per CUSIP**

- **Spreadsheet row:** Optional par call
- **Model feature:** `years_to_call; priced_to_call (0/1)`
- **Hypothesis:** Callable -> higher yield vs. non-call; volume rises near the call date
- **Usually found in:** REDEMPTION PROVISIONS
- **Why it may move price:** Premium callable bonds are priced to the call date, creating negative convexity; the yield-to-worst switches as rates move.
- **Why it may move volume:** Trading tends to rise near the call date and around refunding announcements. CUSIPs change if bonds are partially refunded.
- **Price scoring:** `callable_share`: 0–0.1 → +0.5; 0.1–0.5 → +0; 0.5–+ → -0.5
- **Volume scoring:** `callable_share`: 0–0.1 → +0; 0.1–0.5 → +0.25; 0.5–+ → +0.5
- **Framework theme:** Call risk

### 12. Make-whole call · **per CUSIP**

- **Spreadsheet row:** Make-whole call (taxable)
- **Model feature:** `make_whole (0/1); MW spread (bp)`
- **Hypothesis:** Small call premium
- **Usually found in:** REDEMPTION PROVISIONS
- **Why it may move price:** A make-whole call protects investors, so there is little call-risk premium in the yield.
- **Why it may move volume:** Little call-driven trading.
- **Price scoring:** `has_make_whole`: true → +0.5, false → +0
- **Volume scoring:** fixed score +0
- **Framework theme:** Call risk

## Maturity structure

### 13. Sinking-fund term bonds · **per CUSIP**

- **Spreadsheet row:** Sinking-fund term bonds
- **Model feature:** `avg_life_years; is_term (0/1)`
- **Hypothesis:** Shorter average life -> lower duration risk
- **Usually found in:** REDEMPTION PROVISIONS - mandatory sinking fund
- **Why it may move price:** The average life of a sinking-fund term bond is shorter than its stated maturity, so it should be priced off average life.
- **Why it may move volume:** Large term bonds are the institutional trading vehicles of the deal.
- **Price scoring:** `has_sinking_fund`: true → +0.5, false → +0
- **Volume scoring:** `has_sinking_fund`: true → +0.5, false → +0
- **Framework theme:** Interest-rate risk

### 14. Size distribution by CUSIP · **per CUSIP**

- **Spreadsheet row:** Size by maturity
- **Model feature:** `log(cusip_par)`
- **Hypothesis:** Larger CUSIP -> more trades, tighter bid/ask
- **Usually found in:** inside cover maturity schedule
- **Why it may move price:** Small serial CUSIPs carry larger liquidity premiums when they are resold.
- **Why it may move volume:** Small CUSIPs trade rarely and in odd lots, which costs materially more than block trades. Large CUSIPs trade more often.
- **Price scoring:** `median_cusip_par`: 0–2e+06 → -1.5; 2e+06–1e+07 → -0.5; 1e+07–5e+07 → +0.5; 5e+07–+ → +1.5
- **Volume scoring:** `share_par_in_large_cusips`: 0–0.3 → -1; 0.3–0.6 → +0.5; 0.6–+ → +1.5
- **Framework theme:** Transaction costs (odd-lot vs. block)

## Pricing at issue

### 15. Reoffering yield range

- **Spreadsheet row:** Reoffering yields
- **Model feature:** `yield_at_issue; spread_to_benchmark`
- **Hypothesis:** Issue spread -> future spread
- **Usually found in:** inside cover maturity schedule
- **Why it may move price:** The initial yield is the baseline for secondary pricing. The spread to the AAA benchmark at issue measures the credit and liquidity premium.
- **Why it may move volume:** A big gap between the initial and later trade prices often brings heavy trading in the first days after issue.
- **Price scoring:** fixed score +0
- **Volume scoring:** fixed score +0
- **Framework theme:** Pricing

## Distribution

### 16. Minimum denomination

- **Spreadsheet row:** Denominations
- **Model feature:** `min_denom`
- **Hypothesis:** More retail trades
- **Usually found in:** THE BONDS - general description
- **Why it may move price:** A standard $5,000 minimum has no direct price effect.
- **Why it may move volume:** A low minimum lets retail investors buy, so there are more small trades (at higher per-trade cost).
- **Price scoring:** fixed score +0
- **Volume scoring:** `min_denom`: 0–5,001 → +1; 5,001–100,001 → -0.5; 100,001–+ → -1.5 · 6% per point
- **Framework theme:** Retail access / transaction costs

### 17. Underwriting syndicate and discount

- **Spreadsheet row:** Underwriting syndicate
- **Model feature:** `n_underwriters; uw_discount_per_1000`
- **Hypothesis:** More dealers -> more secondary trading
- **Usually found in:** UNDERWRITING
- **Why it may move price:** The spread paid to underwriters reflects how hard the deal was to sell; a wider spread suggests weaker demand.
- **Why it may move volume:** A larger syndicate means more dealers holding and making markets in the bonds.
- **Price scoring:** `uw_discount_per_1000`: 0–4 → +1; 4–6 → +0.5; 6–8 → -0.5; 8–+ → -1.5 · 3 bp per point
- **Volume scoring:** `n_underwriters`: 0–3 → -1; 3–8 → +0; 8–15 → +0.75; 15–+ → +1.5 · 5% per point
- **Framework theme:** Distribution / liquidity

### 18. Retail distribution agreements

- **Spreadsheet row:** Retail distribution agreements
- **Model feature:** `retail_distribution (0/1)`
- **Hypothesis:** More retail -> higher trade count
- **Usually found in:** UNDERWRITING
- **Why it may move price:** Broad retail placement can support tighter initial pricing.
- **Why it may move volume:** Retail holders trade in small lots, so expect a higher trade count with lower average size.
- **Price scoring:** `has_retail_distribution`: true → +0.5, false → +0 · 2 bp per point
- **Volume scoring:** `has_retail_distribution`: true → +1, false → +0 · 8% per point
- **Framework theme:** Transaction costs (retail)

## Use of proceeds

### 19. Sources and uses of funds

- **Spreadsheet row:** Sources and uses
- **Model feature:** `pct_new_money; dsrf_pct`
- **Hypothesis:** Reserve / capitalized interest -> modestly lower risk
- **Usually found in:** SOURCES AND USES OF FUNDS
- **Why it may move price:** New-money construction carries build risk; a debt service reserve and capitalized interest cushion early debt service.
- **Why it may move volume:** Neutral for volume; refunded portions retire older CUSIPs.
- **Price scoring:** `reserve_plus_capi_share`: 0–0.02 → -0.5; 0.02–0.08 → +0.5; 0.08–+ → +1 · 2 bp per point
- **Volume scoring:** fixed score +0
- **Framework theme:** Credit

## Credit

### 20. Rate covenant / coverage requirement

- **Spreadsheet row:** Rate covenant
- **Model feature:** `coverage_covenant`
- **Hypothesis:** Higher covenant -> lower yield
- **Usually found in:** SECURITY - rate covenant / coverage requirement
- **Why it may move price:** A stronger rate covenant supports credit quality by requiring rates sufficient to cover debt service.
- **Why it may move volume:** A covenant breach would trigger a disclosure event and heavy trading.
- **Price scoring:** `coverage_covenant`: 0–1.1 → -1.5; 1.1–1.2 → +0; 1.2–1.35 → +1; 1.35–+ → +1.5 · 4 bp per point
- **Volume scoring:** fixed score +0
- **Framework theme:** Credit

### 21. Historical debt service coverage

- **Spreadsheet row:** Historical senior lien coverage
- **Model feature:** `dscr_actual`
- **Hypothesis:** Low coverage -> higher yield
- **Usually found in:** financial appendix - coverage table
- **Why it may move price:** Thin realised coverage suggests a wider spread; the credit leans on rate-setting agreements rather than a cushion.
- **Why it may move volume:** Coverage trends in annual filings act as a trading trigger.
- **Price scoring:** `dscr_actual`: 0–1.05 → -2; 1.05–1.15 → -1; 1.15–1.4 → +0.5; 1.4–2 → +1.5; 2–+ → +2 · 8 bp per point
- **Volume scoring:** fixed score +0
- **Framework theme:** Credit

### 22. Airline use and lease agreements (residual) · *airport sector only*

- **Spreadsheet row:** Airline Use and Lease Agreements
- **Model feature:** `residual_agreement (0/1)`
- **Hypothesis:** Stable -> lower yield
- **Usually found in:** AIRLINE USE AND LEASE AGREEMENTS
- **Why it may move price:** Residual-style agreements make the airlines responsible for shortfalls, which supports credit.
- **Why it may move volume:** Lowers event risk, so steadier trading.
- **Price scoring:** `residual_agreement`: true → +1, false → -0.5 · 3 bp per point
- **Volume scoring:** fixed score +0
- **Framework theme:** Credit

### 23. Airline / customer concentration · *airport sector only*

- **Spreadsheet row:** Airline concentration
- **Model feature:** `top2_airline_share`
- **Hypothesis:** Concentration -> higher yield, event volume
- **Usually found in:** airline market share discussion
- **Why it may move price:** Heavy exposure to two carriers means their credit health feeds directly into the bonds' spread.
- **Why it may move volume:** Airline credit events trigger trading spikes.
- **Price scoring:** `top2_share`: 0–0.4 → +1; 0.4–0.6 → +0; 0.6–0.8 → -1; 0.8–+ → -2 · 6 bp per point
- **Volume scoring:** `top2_share`: 0–0.4 → +0; 0.4–0.6 → +0.25; 0.6–+ → +0.75 · 4% per point
- **Framework theme:** Credit / event risk

## Demand

### 24. Passenger traffic and growth · *airport sector only*

- **Spreadsheet row:** Passenger traffic
- **Model feature:** `enplanement_growth; od_share`
- **Hypothesis:** Higher growth -> lower yield
- **Usually found in:** AIRLINE TRAFFIC / enplanements
- **Why it may move price:** Growing traffic and a strong local origin-and-destination base support revenues and tighter spreads.
- **Why it may move volume:** Traffic shocks (pandemic, recession) drive repricing and volume.
- **Price scoring:** `enplanement_cagr`: -1–0 → -1.5; 0–0.015 → +0; 0.015–0.035 → +1; 0.035–+ → +1.5 · 5 bp per point
- **Volume scoring:** fixed score +0
- **Framework theme:** Credit

## Credit

### 25. Airline cost per enplaned passenger (CPE) · *airport sector only*

- **Spreadsheet row:** Airline cost per enplaned passenger (CPE)
- **Model feature:** `cpe`
- **Hypothesis:** Higher CPE -> higher yield
- **Usually found in:** financial appendix - cost per enplaned passenger
- **Why it may move price:** A low CPE means the airport is cost-competitive and has room to raise charges; a rising CPE from the capital programme is a risk.
- **Why it may move volume:** Neutral for volume.
- **Price scoring:** `cpe`: 0–10 → +1.5; 10–18 → +0.5; 18–25 → -0.5; 25–+ → -1.5 · 3 bp per point
- **Volume scoring:** fixed score +0
- **Framework theme:** Credit

### 26. Leverage (debt per enplanement) · *airport sector only*

- **Spreadsheet row:** Leverage
- **Model feature:** `debt_per_enplanement`
- **Hypothesis:** Higher leverage -> higher yield
- **Usually found in:** financial appendix - debt per enplanement
- **Why it may move price:** Rising leverage per passenger widens spreads.
- **Why it may move volume:** Neutral for volume.
- **Price scoring:** `debt_per_enplanement`: 0–100 → +1.5; 100–180 → +0.5; 180–250 → -0.5; 250–+ → -1.5 · 6 bp per point
- **Volume scoring:** fixed score +0
- **Framework theme:** Credit

## Supply

### 27. Future capital programme / planned issuance

- **Spreadsheet row:** Future capital program
- **Model feature:** `planned_issuance`
- **Hypothesis:** More supply -> wider spreads, more trading
- **Usually found in:** capital programme appendix
- **Why it may move price:** Heavy future borrowing by the same credit pressures spreads and raises leverage.
- **Why it may move volume:** New deals create comparable bonds and cause portfolio swaps, lifting secondary activity around each new sale.
- **Price scoring:** `capital_program_to_par`: 0–1 → +0.5; 1–3 → +0; 3–6 → -1; 6–+ → -1.5 · 5 bp per point
- **Volume scoring:** `capital_program_to_par`: 0–1 → +0; 1–3 → +0.5; 3–+ → +1 · 5% per point
- **Framework theme:** Supply / market capacity

## Disclosure

### 28. Continuing disclosure record

- **Spreadsheet row:** Continuing disclosure record
- **Model feature:** `disclosure_lapses (count)`
- **Hypothesis:** Late filings -> small yield premium
- **Usually found in:** CONTINUING DISCLOSURE
- **Why it may move price:** A weaker disclosure track record can add a risk premium.
- **Why it may move volume:** Delayed information means trading catches up when news is finally filed.
- **Price scoring:** `disclosure_lapses`: 0–1 → +1; 1–3 → -0.5; 3–+ → -1.5 · 2 bp per point
- **Volume scoring:** fixed score +0
- **Framework theme:** Information quality

## Credit

### 29. Related-government pension / fiscal stress

- **Spreadsheet row:** City pension exposure
- **Model feature:** `parent_city_rating`
- **Hypothesis:** Related-government stress -> wider spreads
- **Usually found in:** pension / retirement funds discussion
- **Why it may move price:** Headline risk from the parent government's finances can spill over, even where the enterprise revenues are legally separate.
- **Why it may move volume:** Parent downgrade news may spark trading across all of the issuer's CUSIPs.
- **Price scoring:** `pension_stress_flagged`: true → -1, false → +0.5 · 4 bp per point
- **Volume scoring:** `pension_stress_flagged`: true → +0.5, false → +0 · 3% per point
- **Framework theme:** Credit / headline risk

## Distribution

### 30. Global clearance (DTC / Euroclear / ISIN)

- **Spreadsheet row:** Global clearance
- **Model feature:** `global_clearance (0/1)`
- **Hypothesis:** More buyers -> tighter pricing
- **Usually found in:** BOOK-ENTRY / GLOBAL CLEARANCE
- **Why it may move price:** A wider investor base, especially for a taxable series, supports tighter pricing.
- **Why it may move volume:** Foreign institutional access supports block trading.
- **Price scoring:** `global_clearance`: true → +0.5, false → +0 · 2 bp per point
- **Volume scoring:** `global_clearance`: true → +0.5, false → +0 · 4% per point
- **Framework theme:** Liquidity

## Timing

### 31. Pricing and delivery dates

- **Spreadsheet row:** Pricing and delivery dates
- **Model feature:** `pricing_date; benchmark level`
- **Hypothesis:** Context variable
- **Usually found in:** cover page date / delivery date
- **Why it may move price:** Market conditions on the pricing date (rate levels, fund flows) set the starting point for every maturity.
- **Why it may move volume:** Year-end issuance often coincides with lower dealer balance-sheet capacity.
- **Price scoring:** fixed score +0
- **Volume scoring:** fixed score +0
- **Framework theme:** Market context

