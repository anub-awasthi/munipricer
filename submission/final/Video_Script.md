# Video walkthrough: outline and speaking notes (target 5:30, hard limit 6:00)

Three presenters, all on camera the whole time (a webcam box in the corner while the screen is shared is enough). The
rubric marks down scripted delivery, so treat the lines below as talking points: say them in your own words. At a
relaxed pace, about 140 words a minute, the spoken text below runs about 5:20.

**Before recording:** deploy the merged branch to Streamlit, open the app in one tab and the GitHub repo in another,
zoom the browser to 125%, and close notifications. Rehearse once with a timer.

| Time | Who | On screen |
|---|---|---|
| 0:00 to 0:40 | Anu | Faces on camera, then the app's first page |
| 0:40 to 1:50 | Anu | *Price a bond* tab |
| 1:50 to 2:50 | Ibukun | *Read an official statement* tab |
| 2:50 to 3:50 | Ibukun | Code: `munibond/`, `statement.py` |
| 3:50 to 4:20 | Anu | Code: `features.py`, `predict.py` |
| 4:20 to 5:20 | Eno | Evaluation report, decision log, practitioner notes |
| 5:20 to 5:30 | All | Close |

---

## 0:00 to 0:40 · The problem (Anu)

*On camera, all three visible.*

- "We're Anu, Ibukun and Eno, and this is MuniPricer."
- "About a million municipal bonds are outstanding and on a typical day about 2% of them trade. If you own one of the
  other 98%, nobody can tell you what it's worth today."
- "Institutions pay for pricing feeds. A retiree or a small-town treasurer has a months-old trade on EMMA and a
  four-hundred-page PDF. MuniPricer gives them a price, a range and a reason."

## 0:40 to 1:50 · Product: pricing a bond (Anu)

*Price a bond tab. Press Enter on the example CUSIP.*

- "Here's a bond that last traded almost a year ago. The model says about 109, with an 80% range of 107 to 110.5."
- *Switch to Selling to a dealer.* "If I'm selling instead of buying, the price drops by the dealer's markup. That's
  the number small holders never see."
- *Point at the explanation and chart.* "Every sentence here comes from the model's own feature contributions: the
  bond's last trade, similar bonds, the dealer markup. We don't let an AI write the reason freely, because it could
  give a reason the model never used."
- *Scroll to Comparable bonds.* "This is new since we showed it to a practitioner: the twelve most similar bonds, when
  they last traded, and a price from the comps alone. If the two disagree, that's a reason to look closer."

## 1:50 to 2:50 · Product: reading a statement (Ibukun)

*Read an official statement tab, O'Hare 2018 selected.*

- "This is the City of Chicago's 462-page statement for two billion dollars of O'Hare airport bonds. The tool read all
  34 bonds off the cover and found all 31 factors we look for."
- *Table.* "Each bond is priced by Anu's model using what the statement says: coupon, maturity, rating, call date,
  insurer. Seven have already been repaid and two are taxable, so the tool tells you why it won't price them instead
  of making up a number."
- *Pick 167593L59, show 'Where each input came from'.* "Every input has a page number."
- *Scorecard.* "And factor by factor: airline concentration, United and American at 80% of traffic, is a negative;
  thin debt-service coverage, a negative; the size of the deal, a positive. Each one links to the quote."

## 2:50 to 3:50 · Back end: the statement reader and the merge (Ibukun)

*GitHub: `munibond/indicators.py`, then `docs/statement/CONTEXT.md` section 4, then `statement.py`.*

- "Extraction is rules, not an LLM, because every value needs a page and a quote. A summary can't promise that."
- "We used the 34 prices printed on the cover as test cases. That caught bugs that looked perfectly fine in the code,
  like a callable bond priced as if it ends at the call date. All 34 now match to within three thousandths of a
  point."
- "CONTEXT.md records each of those decisions with the symptom you get if you undo it, so neither a teammate nor
  Claude quietly reintroduces it."
- *statement.py.* "This file is the merge. Trade data has no rating or call date. The statement does. So the statement
  fills the model's inputs, and callable bonds get priced to worst with bond math we'd already verified."

## 3:50 to 4:20 · Back end: the market model (Anu)

*`features.py` docstring, then `reports/evaluation.md` ablation table.*

- "The model predicts a bond's spread over a market average, not its yield. Our first version predicted yield and
  drifted as rates moved, because tree models can't extrapolate. Switching the target cut the error by about a fifth,
  and the ablation table keeps both versions side by side."

## 4:20 to 5:20 · Data, evaluation and what's next (Eno)

*`reports/evaluation.md` staleness table, then the decision log.*

- "I sourced our data. The real extract is 582,000 MSRB trades. It told us things we'd only assumed: half of all
  trades are odd lots, but they're two and a half percent of the money."
- "Against what a holder does today, the last-trade lookup, the model roughly halves the error at every staleness
  level, and the range covers 79% when we aim for 80. Those numbers are on simulated trades, and we say so in the app.
  Retraining on the real extract is our first next step."
- "We showed the tool to Justin, who works in the muni market. He said our gap was 100% right, that analysts at firms
  like Nuveen do this by hand every day, and asked for comparable bonds, which we built."

## 5:20 to 5:30 · Close (all, on camera)

- Anu: "A price, a range, and a reason, for the bonds nobody else is pricing."
- "Thanks for watching."

---

**[TEAM]** If you retrain on real trades before recording, replace Eno's second point with the real numbers. If the
practitioner's name should not appear, say "a muni market practitioner".
