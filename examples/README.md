# Examples

## ohare-2018

City of Chicago, Chicago O'Hare International Airport, General Airport Senior
Lien Revenue and Revenue Refunding Bonds, Series 2018A/B/C — $2,012,880,000
across 34 CUSIPs, from a 462-page official statement dated 4 December 2018,
analysed against a 582,025-trade RTRS extract covering October 2025 to June 2026.

```bash
munibond analyze ES1223210-ES954659-ES1356129.pdf \
  --trades do77xleebadg5qj7.xlsx --cache .cache \
  -o examples/ohare-2018 -f text -f markdown -f html -f json -f csv
```

| File | What it is |
|---|---|
| `ohare-2018.report.txt` | the terminal report |
| `ohare-2018.report.md` | Markdown, including the reasoning behind every verdict |
| `ohare-2018.report.html` | a standalone dashboard, no external assets |
| `ohare-2018.analysis.json` | the complete result, with every extracted metric and evidence quote |
| `ohare-2018.indicators.csv` | one row per indicator: direction, score, value, page, rationale |
| `ohare-2018.predictions.csv` | one row per CUSIP: price and volume predictions with their components |

Note that none of this issue's 34 CUSIPs appear in that trade extract — it
covers bonds issued in 2026, while these were issued in 2018 — so the report
states that there is no realised-versus-predicted comparison instead of showing
an empty table. The extract is still used to calibrate the volume model.

## ohare-2018-cusip

The same statement with two CUSIPs named, which is the full per-CUSIP view:

```bash
munibond analyze ES1223210-ES954659-ES1356129.pdf \
  --cusip 167593L59 --cusip 167593M41 --trades do77xleebadg5qj7.xlsx \
  -o examples/ohare-2018-cusip -f text -f markdown -f html -f json
```

The HTML report carries four SVG charts — a price trajectory and a volume
trajectory for each CUSIP, quarter by quarter to redemption — along with the
news headlines found at the time of the run, each with its score and a link.

Both CUSIPs show a signal of "no view": neither appears in that trade extract,
so there is no traded price to compare the model's value against, and the tool
reports that instead of guessing. Supply an extract covering the CUSIP, or
configure `--price-source`, to get a buy or do-not-buy verdict.

## Trade calibration

`trade-calibration.txt` is the output of:

```bash
munibond trades do77xleebadg5qj7.xlsx --calibrate calibrated-model.json
```

and `calibrated-model.json` is the model config it produced, usable with
`munibond analyze --model calibrated-model.json`. See
[`../docs/trade-data.md`](../docs/trade-data.md) for how to read it.

Neither source file is committed: the official statement is a public filing
available from the MSRB's EMMA system, and the trade extract is an RTRS data
product. Point the commands at your own copies to reproduce these outputs.
