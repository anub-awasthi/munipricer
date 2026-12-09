# 00 START HERE: MuniPricer final project

Anubhav Awasthi, Ibukun Agbaje and Eno Okon · BUS 43100 AI Essentials · Fall 2026

MuniPricer gives a fair price for a municipal bond that has not traded recently, with an 80% range and a plain-English
reason. Upload the bond's official statement and it also reads the issuer's disclosure: every bond in the deal priced,
a 31-factor credit scorecard citing the page behind each finding, and the comparable bonds an analyst would check.

## Read in this order

| # | File | What it is | Time |
|---|---|---|---|
| 1 | **Video_Walkthrough** | 6-minute walkthrough of the product and the code, all three of us on camera | 6 min |
| 2 | **Summary_ProjectSummary** | The 3 to 5 page summary: problem, approach, AI limits, evaluation, readiness | 10 min |
| 3 | **Guide_HowToUse** | How to use the live app in two minutes, and how to run it yourself | 3 min |
| 4 | **Evidence_DecisionLog** | How the project changed after the mid-quarter update, and why | 8 min |
| 5 | **Evidence_Evaluation** | Every accuracy claim, the command that reproduces it, and the failures | 5 min |
| 6 | Evidence_RealDataEvaluation | The market model on 191,105 real MSRB trades, against the last-trade lookup | 3 min |
| 7 | Evidence_MidQuarterUpdate, Evidence_MidQuarterPacket | Our Nov 4 mid-quarter update and its evidence packet, for the earlier history | optional |

## Try it

- **Live app:** https://munipricer.streamlit.app
- **Code:** https://github.com/anub-awasthi/munipricer (340 automated tests, run on every push)

Two minutes: open the app, press Enter on the example CUSIP, and switch between buying and selling. Scroll to
*Comparable bonds*. Then open *Read an official statement*: it opens on the real 462-page Chicago O'Hare 2018
statement, with all 34 bonds priced or refused with a reason.

## One thing to know before you look

The price model was built on simulated trades and then retrained and tested on 191,105 real MSRB trades. On real
data it beats the last-trade lookup only once a bond has gone a week or more without trading; for bonds that traded
this week, the last trade is better, and the app says so. Evidence_Evaluation has both sets of numbers. The deployed
app opens on the model trained on the real trades, with prices as of June 30, 2026 (the last day in the data). The
real trade file has no rating, state or sector, so a "Simulated market (demo)" switch at the top shows the version
with those fields.

## Who did what

- **Anubhav Awasthi**: market model (pricing, range, explanations), Streamlit app, evaluation harness.
- **Ibukun Agbaje**: statement reader (31-indicator extraction, bond math, volume model, news, price library).
- **Eno Okon**: data sourcing and all data collection, including the WRDS trade pull.
- **Ibukun** also led the Dec 2 review with Justin Marlowe (University of Chicago). **Anu**, working with Claude, merged the two versions and retrained the model on real trades.
