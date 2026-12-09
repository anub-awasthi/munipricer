# Context for someone picking this up

Written for an engineer joining the project. It covers what the code is for,
how the pieces fit, and — most importantly — the decisions that look wrong
until you know why they are there. Reading the source will tell you *what* it
does; this tells you what it cost to learn.

No municipal bond knowledge is assumed. Terms are explained where they matter.

---

## 1. What it is

A municipal bond is debt issued by a city, state or public authority. When one
is sold, the issuer publishes an **official statement** — a PDF, often several
hundred pages, describing the bonds and the credit behind them. Each individual
maturity within the deal has a nine-character identifier called a **CUSIP**.

This tool reads those statements and tells you three kinds of thing:

1. Which disclosed facts look **supportive or adverse** for the bond's price
   and for how much it will trade.
2. What a given CUSIP is **worth**, how its price and trading volume are
   expected to move quarter by quarter until it is repaid, and whether it looks
   **cheap against its last traded price**.
3. For a whole issue, a **table** of every CUSIP with yield, coupon, odds of
   profit and expected trading activity.

The output depends on what you give it: a statement, a list of CUSIPs, or both.
See [`docs/situations.md`](docs/situations.md).

It began as a transcription of a spreadsheet,
`O_Hare_2018_OS_Predictive_Data_Points.xlsx`, which listed 31 data points in a
municipal official statement that might predict price and trading volume, each
with a hypothesis about which way it cuts. That spreadsheet is still the spine:
`src/munibond/data/framework.json` is its machine-readable form, and
`tools/framework_from_xlsx.py` regenerates it if the spreadsheet changes.

## 2. Orientation in five minutes

```bash
pip install -e ".[dev]"
pytest                       # 300 tests, ~12s, no network needed
munibond indicators          # the 31-point scoring framework
munibond serve               # the local web interface
```

Then look at a finished output rather than the code:
[`examples/ohare-2018-cusip/ohare-2018-cusip.report.html`](examples/ohare-2018-cusip/ohare-2018-cusip.report.html).
It is one real 462-page filing, analysed, with the charts and the reasoning.

## 3. How a run flows

```
PDF ──► pdf.py ──────────► text, page by page, whitespace repaired
         │
         ├─► maturities.py ──► one record per CUSIP from the cover tables
         │                     (par, coupon, price, yield, call flags, insurer)
         │
         ├─► indicators.py ──► 31 extractors, each returning a value plus the
         │                     page and quote it came from
         │                          │
         │                     scoring.py ──► −2..+2 per indicator, converted to
         │                                    basis points and a volume multiplier
         │
         ├─► pricing.py ─────► fair yield and price per CUSIP, then calibrated
         │                     against the statement's own reoffering yields
         │
         ├─► volume.py ──────► expected trades per year per CUSIP
         │
         ├─► news.py ────────► web search, scored against a keyword lexicon
         │
         ├─► pricefeed.py ───► last traded price, from your data not the web
         │
         └─► situations.py ──► decides which of the three outputs to build
                                    │
                               trajectory.py ──► quarterly price and volume paths
                                    │
                               report/ ──► console, Markdown, HTML, JSON, CSV
```

`pipeline.py` is the orchestrator and the best single file to read first.
`models.py` holds the dataclasses that travel between stages.

Supporting modules: `bondmath.py` (price/yield arithmetic), `curves.py`
(benchmark yield curves), `costs.py` (trading costs), `charts.py` (hand-drawn
SVG), `xlsxread.py` (streaming spreadsheet reader), `workspace.py` +
`server.py` + `webui.py` (the local interface).

## 4. Decisions that look wrong until you know why

This is the section to read before changing anything. Each of these was a real
bug, found by the output being visibly wrong, and each will come back if the
reasoning is undone.

### Price the benchmark at maturity, not at the call date

Many municipal bonds can be repaid early at the issuer's option — "called". A
premium bond is conventionally quoted to its call date. It is tempting to treat
such a bond as if it simply ends there.

Do not. If interest rates rise, the issuer will not call, and the holder is
left owning a thirty-year bond. Ending the projection at the call hides exactly
the risk that matters.

> **Symptom if you undo it:** every callable bond in a deal collapses onto one
> predicted yield. On the test filing, the 2030 and 2053 maturities both came
> out at 3.627% against actual reoffering yields of 3.47% and 4.20%, and the
> probability of profit was a uniform, meaningless 99% across sixteen bonds.

The projection runs to final maturity and prices **to worst** at every quarter
(`trajectory.project`, `bondmath.price_to_worst_scheduled`).

### The first coupon accrues from the current period, not from the dated date

A new issue is "dated" at delivery, and its first interest payment covers an
irregular stretch from that date. Many issues also skip the first short period
entirely — the statement says interest is payable "January 1 and July 1,
**commencing July 1, 2019**" — and the tool extracts that.

The first implementation accrued the opening coupon from the dated date
however long ago that was. That is correct only when you are pricing the bond
on its issue date, which is the only case the original tests covered.

> **Symptom if you undo it:** pricing a 2018 bond for settlement in 2040 pays
> twenty-two years of interest in a single coupon. Premium bonds appear to rise
> to 190 before crashing to par.

`bondmath._accrual_start` finds the start of the period actually running.
`tests/test_bondmath.py` pins both cases.

### Rating words need a credit context

The news lexicon scores "upgrade" as a rating action. On an airport credit,
most headlines containing "upgrade" are about runways, terminals and routers.

> **Symptom if you undo it:** three of eight scored headlines in a live run
> were about air-traffic-control equipment, and they flipped the overall signal
> positive.

Terms carry a `requires` pattern; see `news.CREDIT_CONTEXT`.

### A problem word can appear in a headline about the problem being solved

"Chicago sees progress in cutting projected 2027 deficit" is good news that
contains the word "deficit".

`news.IMPROVING` and `news.WORSENING` invert a term when the surrounding
headline points the other way. Note that **"record" is deliberately not** a
worsening word: a record deficit is already caught by the deficit term, while
record passengers are good news the modifier would otherwise invert.

### A double dagger is not two single daggers

Cover pages mark maturities with footnote symbols: `†` commonly means "priced
to the call date" and `††` means "insured". If you test with `"†" in marks` the
insured bonds also read as priced-to-call.

> **Symptom if you undo it:** on the test filing, the 2043 BAM-insured and 2053
> AGM-insured bonds were both mislabelled.

`maturities._marker_kind` matches whole marker runs. The meaning of each symbol
is read from the page's own footnote legend, not assumed — the convention
varies by issuer.

### In a table row, the total is the largest figure, not the last one

Sources-and-uses tables have one column per series and a total column. Taking
the last figure works until a column is mangled by the PDF's justification
(`45,101,0 86.42`), after which "last" is a fragment.

`indicators._row_total` takes the maximum, which is the total in any layout and
survives the mangling.

### Carry stops at redemption

A bond maturing in five weeks does not pay a year of coupon. The profit
calculation truncates the horizon at remaining life.

> **Symptom if you undo it:** bonds weeks from maturity score 100% probability
> of profit.

### Maturities that have already redeemed are not investable

A 2018 statement lists bonds maturing in 2020. Analysed in 2026, those no
longer exist. They are marked `matured` and excluded from pricing and scoring.

### Do not scrape EMMA

The MSRB publishes every municipal trade on EMMA for people to read in a
browser, and refuses programmatic access — a request from a program returns
403, including a request for `robots.txt`. This was tested, not assumed.

The tool does not work around that and should not grow a scraper. Prices come
from data you point it at (`pricefeed.py`). Where there is none, the price is
reported unavailable with a link to check by hand. **No price is ever
invented.** The machine-readable feed is an MSRB subscription, which they
provide free to academic researchers; see [`docs/price-feeds.md`](docs/price-feeds.md).

## 5. What is measured, and what is assumed

Be careful not to present the second kind as the first.

| | Status |
|---|---|
| Bond price/yield arithmetic | **Verified.** Reproduces all 34 of the test filing's stated prices to within 0.003 of a point |
| Credit spread level and shape | **Calibrated** against the filing's own reoffering yields: 4.09 bp mean absolute error over 34 CUSIPs |
| AMT penalty | **Measured** from the issue itself, by comparing matching maturities across its AMT and non-AMT series (21.7 bp on the test filing) |
| Odd-lot share, average trade size | **Measured** from 582,025 real trades |
| New-issue seasoning curve | **Measured** from 10,102 issues observed 90+ days |
| Steady-state trade counts | **Assumed.** The available trade sample held no bonds more than a year past issue, so there was nothing to fit. The *shape* is defensible; the levels are order-of-magnitude |
| Size-to-frequency slope | **Fitted but not applied.** A trade extract carries par *traded*, not par *outstanding*; the proxy biases the slope toward zero, so it is reported as a lower bound and needs `--use-size-slope` to take |
| Indicator weights | **Judgement**, from the source spreadsheet's hypotheses. Editable in `data/framework.json` |
| News scores | **Judgement**, from an explicit lexicon. Bounded at ±35 bp so they can tilt the model but never dominate it |
| Benchmark yield curves | **Approximate** month-end snapshots, not a licensed feed. Use `--curve`, or rely on `--fit-to-os` which removes most of the level dependence |

The tool is designed to say which of these applies to any number it prints.
Keep that property. When something cannot be computed, the correct output is a
statement of why, not a plausible number.

## 6. Where to make common changes

| Task | Start here |
|---|---|
| Add or reweight an indicator | `data/framework.json`, then an extractor in `indicators.py` |
| Change the scoring bands | `data/framework.json` — no code change needed |
| Change pricing or volume coefficients | `data/model.json` |
| Supply real yield curves | `data/curves.json`, or pass `--curve` |
| Support a new sector | `indicators._SECTORS`, plus sector-specific indicators tagged with `sector` |
| Improve news scoring | `news.LEXICON` and the context/direction rules around it |
| Add a price source | Subclass `PriceProvider` in `pricefeed.py` |
| Change a report | `report/` — one module per format |
| Change the web interface | `webui.py` (HTML/CSS/JS), `server.py` (routes) |

Three data files hold everything the models do, and all three can be replaced
at the command line without touching code. That is deliberate: the arguable
numbers should be visible and editable, not buried.

## 7. Testing conventions

- **The suite never touches the network.** `tests/conftest.py` sets
  `MUNIBOND_NO_NETWORK`, which short-circuits the news search. Test scoring
  against fixed headlines instead.
- **Tests that need the real 462-page filing skip cleanly** when its cached
  text extraction is absent, so a fresh clone runs green. Nothing in the repo
  depends on a file that is not in it.
- **The filing's own prices are the test vectors** for the bond math. A misread
  coupon, price, yield or call flag fails a test immediately.
- Fixtures in `tests/fixtures/` are a small synthetic statement and trade file
  that exercise the same paths as the real ones.

Run `ruff check src tests tools` as well; CI runs both on Python 3.9, 3.11 and
3.13.

## 8. Known limits and obvious next steps

- **Scanned statements need OCR first.** Extraction needs a text layer.
- **Sector coverage is uneven.** Five of the 31 indicators are airport-specific.
  On a water, toll road or general obligation issue they report "not found" and
  the composite is taken over the rest. Adding sector-specific indicator sets is
  the most valuable extension.
- **The volume model needs seasoned trade data** to calibrate its levels. A
  sample containing bonds several years past issue would turn the estimates
  into fitted predictions.
- **The syndicate count is approximate.** Cover pages are set in small caps that
  render with unreliable case.
- **The news lexicon is blunt.** It is auditable, which is why it is there, but
  a classifier over headline text would be better if it could stay explainable.
- **Benchmark curves should be a real feed**, not bundled snapshots.

## 9. Ground rules worth keeping

1. **Never invent a number.** Unavailable is a valid, useful output.
2. **Every figure carries its basis.** The reports state where each number came
   from and, for prices, how stale it is.
3. **The arguable parts live in JSON**, not in code.
4. **Evidence is traceable.** Every extracted value cites the PDF page and
   quotes the text.
5. **It is a valuation tool, not advice.** The buy signal is a screen comparing
   a model value with a traded price net of costs. Keep the disclaimer and the
   framing.

## 10. Further reading

| Document | What it covers |
|---|---|
| [`README.md`](README.md) | Overview, installation, commands |
| [`docs/situations.md`](docs/situations.md) | The three input cases and their outputs |
| [`docs/methodology.md`](docs/methodology.md) | The models in detail, and their assumptions |
| [`docs/framework.md`](docs/framework.md) | All 31 indicators and their scoring rules |
| [`docs/trade-data.md`](docs/trade-data.md) | Trade extracts, and what a sample can calibrate |
| [`docs/price-feeds.md`](docs/price-feeds.md) | Where prices come from and why there is no API |
| [`docs/interface.md`](docs/interface.md) | The local web interface |
