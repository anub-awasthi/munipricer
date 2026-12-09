"""
MuniPricer: fair-price estimates for municipal bonds that rarely trade.

  streamlit run app.py

Author: Anubhav Awasthi
"""
import os

import numpy as np
import pandas as pd
import streamlit as st

import explain_llm
import ui_style
from features import RATING_ORDER, STALE_LABELS
from predict import MuniPricer

REAL_DIR = "models_msrb"          # trained on real MSRB trades (train.py data/wrds_rtrs.csv --out models_msrb)
MODEL_DIR = os.environ.get("MUNIPRICER_MODELS", "models")

st.set_page_config(page_title="MuniPricer", page_icon="📈", layout="wide")

HAS_REAL = "MUNIPRICER_MODELS" not in os.environ and os.path.exists(f"{REAL_DIR}/meta.json")


def _stamp(model_dir):
    """Changes whenever the pricing code or the model files change, so a redeploy never reuses a stale cached pricer."""
    files = ["predict.py", "features.py"] + [f"{model_dir}/{f}" for f in ("meta.json", "lgb_yield.txt", "bond_reference.csv")]
    return tuple(os.path.getmtime(f) if os.path.exists(f) else 0 for f in files)


@st.cache_resource
def _load(model_dir, stamp):
    return MuniPricer(model_dir)


def load(model_dir):
    return _load(model_dir, _stamp(model_dir))


if not os.path.exists(f"{MODEL_DIR}/meta.json"):
    # First launch on a fresh clone or on Streamlit Community Cloud (models/ is not in git): build the synthetic
    # dataset and train once. Takes about a minute. Set MUNIPRICER_NO_BOOTSTRAP=1 to disable.
    if os.environ.get("MUNIPRICER_NO_BOOTSTRAP") or MODEL_DIR != "models":
        st.error(f"No trained model in `{MODEL_DIR}/`. Run `python make_synthetic.py` then `python train.py` first.")
        st.stop()
    import subprocess
    import sys
    with st.status("No trained model found. Building the synthetic dataset and training (about a minute)...", expanded=True) as s:
        if not os.path.exists("data/trades_synthetic.csv"):
            st.write("Generating synthetic trades")
            subprocess.run([sys.executable, "make_synthetic.py"], check=True, capture_output=True)
        st.write("Training LightGBM models")
        subprocess.run([sys.executable, "train.py"], check=True, capture_output=True)
        s.update(label="Model ready", state="complete", expanded=False)
    st.rerun()

ui_style.inject()
ui_style.hero(["Price, 80% range and a reason", "Reads official statements with page citations", "Comparable bonds",
               "Tested on 191,105 real MSRB trades"])
REAL_LABEL, SIM_LABEL = "Real MSRB trades", "Simulated market (demo)"
if HAS_REAL:
    which = st.radio("Model", [REAL_LABEL, SIM_LABEL], horizontal=True, key="model_choice",
                     help="The real model is trained on MSRB trade reports. The simulated one is a demo market that "
                          "also has ratings, states and sectors, which the MSRB trade file does not carry.")
    p = load(REAL_DIR if which == REAL_LABEL else MODEL_DIR)
else:
    p = load(MODEL_DIR)
meta = p.meta
mt = meta["metrics"]
HAS_REF = not p.ref.empty
# the MSRB trade file has no rating, state or sector, so a model trained on it has one category for each
PLAIN_FIELDS = len(meta["categories"]["sector"]) <= 1

if not p.synthetic:
    st.success(f"This model is trained on **real MSRB trades**: {mt['n_fit'] + mt['n_valid'] + mt['n_test']:,} trades from "
               f"{meta.get('t0', '')} to {meta['as_of']}, with the last {mt['n_test']:,} held out to test it. Prices are as of "
               f"**{meta['as_of']}**, the last day in the data. The trade file has no rating, state, sector or "
               "buy/sell flag, so this model gives a mid-market price from coupon, maturity, trade size and trade history.", icon="✅")
if p.synthetic:
    st.warning("This model is trained on **simulated** trade data. The numbers show how the tool works, not what the "
               "market is doing. Retrain on MSRB data (see README) before using any price here.", icon="⚠️")

tab_price, tab_statement, tab_about = st.tabs(["Price a bond", "Read an official statement", "How it works"])


def price_tab():
    left, right = st.columns([1, 1.4], gap="large")

    # ----------------------------------------------------------------------------- inputs
    with left:
        if HAS_REF:
            mode = st.radio("How do you want to describe the bond?", ["Look up a CUSIP", "Enter the details myself"], horizontal=True)
        else:
            mode = "Enter the details myself"
            st.caption("CUSIP lookup and comparable bonds are off: this model has no per-bond reference table. "
                       "Describe the bond below instead.")
        bond = {}
        if mode == "Look up a CUSIP":
            example = p.ref["cusip"].iloc[0]
            if not p.synthetic:       # show the case the tool is for: a bond that has gone quiet for a month or more
                quiet = p.ref[(p.as_of - p.ref["last_trade_date"]).dt.days.between(30, 120)]
                example = quiet["cusip"].iloc[0] if len(quiet) else example
            cusip = st.text_input("CUSIP", value=example, help="9-character bond ID. Try the example or paste your own.")
            row = p.lookup(cusip)
            if row is None:
                st.warning("That CUSIP isn't in our reference data. Switch to manual entry and describe the bond; "
                           "if you know its last trade, add it there too.")
                return
            bond = row.to_dict()
            if PLAIN_FIELDS:
                st.markdown(f"**{bond['coupon']:.2f}% coupon, matures {pd.Timestamp(bond['maturity_date']).date()}**")
            else:
                st.markdown(
                    f"**{bond['state']} · {bond['sector']} · {bond['rating']}**  \n"
                    f"{bond['coupon']:.2f}% coupon, matures {pd.Timestamp(bond['maturity_date']).date()}  \n"
                    f"Issue size ${bond['issue_size_mm']:.0f}M · "
                    f"{'callable' if bond['callable'] else 'non-callable'}"
                    f"{' · insured' if bond['insured'] else ''}{' · bank qualified' if bond['bank_qualified'] else ''}")
            days = (p.as_of - pd.Timestamp(bond["last_trade_date"])).days
            st.info(f"Last traded **{pd.Timestamp(bond['last_trade_date']).date()}** ({days} days ago) at "
                    f"**{bond['last_price']:.2f}**, a {bond['last_yield']:.2f}% yield.")
        else:
            c1, c2 = st.columns(2)
            bond["coupon"] = c1.number_input("Coupon (%)", 0.25, 10.0, 4.0, 0.25)
            bond["maturity_date"] = c2.date_input("Maturity date", value=p.as_of.date() + pd.Timedelta(days=365 * 10),
                                                  min_value=p.as_of.date() + pd.Timedelta(days=120))
            if PLAIN_FIELDS:
                bond.update(rating="NR", state=meta["categories"]["state"][0], sector=meta["categories"]["sector"][0],
                            issue_size_mm=20.0, callable=False, insured=False, bank_qualified=False)
                st.caption("Rating, state, sector, size and call features are not asked for here because the MSRB "
                           "trade file does not carry them, so this model never learned from them. The last trade "
                           "below matters most.")
            else:
                bond["rating"] = c1.selectbox("Rating", RATING_ORDER, index=2)
                bond["state"] = c2.selectbox("State", meta["categories"]["state"])
                bond["sector"] = st.selectbox("Sector", meta["categories"]["sector"])
                bond["issue_size_mm"] = st.number_input("Issue size ($M)", 1.0, 5000.0, 25.0, 5.0)
                c3, c4, c5 = st.columns(3)
                bond["callable"] = c3.checkbox("Callable", True)
                bond["insured"] = c4.checkbox("Insured", False)
                bond["bank_qualified"] = c5.checkbox("Bank qualified", False)
            with st.expander("Last known trade (optional, narrows the range a lot)"):
                has = st.checkbox("I know the last trade")
                if has:
                    bond["last_yield"] = st.number_input("Last trade yield (%)", 0.0, 12.0, 3.5, 0.05)
                    bond["last_trade_date"] = st.date_input("Last trade date", value=p.as_of.date() - pd.Timedelta(days=90),
                                                            max_value=p.as_of.date())

        st.divider()
        if getattr(p, "has_side", True):
            st.markdown("**Your side of the trade**")
            tt = st.radio("side", ["Buying from a dealer", "Selling to a dealer", "Dealer-to-dealer / neutral"], label_visibility="collapsed")
        else:
            tt = "Dealer-to-dealer / neutral"
            st.caption("This is a mid-market price. The MSRB file this model learned from has no buy/sell flag, so it "
                       "cannot add a dealer's markup. The simulated demo (switch at the top) shows that feature.")
        # MSRB convention: S = dealer sells to a customer (you buy), P = dealer purchases from a customer (you sell)
        bond["trade_type"] = {"Buying from a dealer": "S", "Selling to a dealer": "P", "Dealer-to-dealer / neutral": "D"}[tt]
        bond["par_traded"] = st.select_slider("Trade size (face value)", [5000, 10000, 25000, 50000, 100000, 250000, 1000000],
                                              value=25000, format_func=lambda v: f"${v:,}")
        use_llm = False
        if explain_llm.available():
            use_llm = st.toggle("Rewrite the explanation with Claude", value=False,
                                help="Rewrites the templated paragraph for readability. Numbers are checked and kept exactly.")

    res = p.price(bond)

    # ----------------------------------------------------------------------------- results
    with right:
        st.subheader("Estimated fair price")
        m1, m2, m3 = st.columns(3)
        m1.metric("Price (per 100)", f"{res['price']:.2f}")
        m2.metric("80% range", f"{res['price_low']:.1f} to {res['price_high']:.1f}")
        m3.metric("Yield", f"{res['yield']:.2f}%",
                  delta=f"{res['spread'] * 100:+.0f} bps vs market {res['benchmark']:.2f}%", delta_color="off")
        conf_color = {"high": "green", "medium": "orange", "low": "red"}[res["confidence"]]
        st.markdown(f"Confidence: :{conf_color}[**{res['confidence']}**] "
                    f"(yield range {(res['yield_high'] - res['yield_low']) * 100:.0f} bps, "
                    f"price range {res['price_high'] - res['price_low']:.2f} points)")

        if mode == "Look up a CUSIP":
            delta = res["price"] - bond["last_price"]
            st.markdown(f"That is **{abs(delta):.2f} points {'above' if delta > 0 else 'below'}** the last trade. "
                        f"{'Rates or spreads have moved since then.' if abs(delta) > 1 else 'Not much has changed since then.'}")
            if days < 7:
                st.caption("This bond traded in the last week. On real MSRB trades, the last trade was a slightly better "
                           "guide than the model for bonds this fresh (6.7 vs 7.1 bp of yield error); the model earns its "
                           "keep on bonds that have not traded for weeks or months. See reports/real_evaluation.md.")

        st.subheader("What drove this number")
        text = p.explain(res, bond)
        if use_llm:
            with st.spinner("Rewriting..."):
                text, used = explain_llm.rewrite(text, bond)
            if not used:
                st.caption("Claude rewrite unavailable or failed its number check; showing the template text.")
        st.write(text)

        contrib = pd.DataFrame(res["contributions"]).head(8)
        if not contrib.empty:
            short = {"this bond's last trade": "last trade of this bond", "recent trades in similar bonds": "similar bonds, 30d",
                     "market direction this week": "market direction", "trade type (buy/sell/dealer)": "buy/sell markup"}
            chart = (contrib.assign(label=contrib["label"].map(lambda l: short.get(l, l)))[["label", "price_pts"]]
                     .set_index("label").sort_values("price_pts"))
            ui_style.factor_chart(chart)
            st.caption("Price impact (points per 100) of each factor, relative to an average bond in the training data, "
                       "after the market benchmark. Positive pushes the price up, negative pushes it down.")

    if HAS_REF:
        st.divider()
        import statement_ui
        statement_ui.render_comps(p, bond, res, key="price_comps")


def about_tab():
    # ----------------------------------------------------------------------------- about
    st.markdown("""
MuniPricer has two halves that answer different questions, and the app joins them.

- **The market model** (*Price a bond*) answers "what would this bond trade at today?" from trade history: the bond's
  own last trade, recent trades in similar bonds, and its reference fields.
- **The statement reader** (*Read an official statement*) answers "what does the issuer's own disclosure say about
  this bond?" It reads the official statement PDF, pulls out every CUSIP with its coupon, maturity, call date and
  insurer, and scores 31 credit and structure factors, each citing the page and the quoted text.

The statement reader fills the gap the market model had: MSRB trade files carry no rating, issue size, call or
insurance fields. With a statement, those come from the issuer's own document, and a callable bond is priced to its
call date with bond math that reproduces all 34 prices printed in the O'Hare 2018 statement.

Two rules from the statement reader now apply to the whole tool: **never invent a number** (a matured or taxable bond
gets a reason, not a price, and any input that was defaulted rather than read is listed), and **every figure carries
its source**.
""")
    with st.expander("About the market model and its accuracy", expanded=True):
        bs = mt.get("by_staleness", {})
        rows = [(lab, bs[lab]["mae"], bs[lab]["coverage"], bs[lab]["n"]) for lab in STALE_LABELS if lab in bs]
        st.markdown(f"""
    - **Model:** gradient-boosted trees (LightGBM) predicting the bond's **spread over a trailing market benchmark**,
      then converted to price with standard bond math. Predicting spread rather than yield keeps the model honest when
      rates move, because trees cannot extrapolate a level they were never trained on.
    - **Range:** two more models predict the 10th and 90th percentile of spread; the band is then widened on held-out
      data (conformal calibration), separately for each staleness bucket, so stale bonds get wider ranges.
    - **Training data:** {mt['n_fit']:,} trades (fit) + {mt['n_valid']:,} (calibration). Tested on the final {mt['n_test']:,}
      trades, which the model never saw. Data: `{meta.get('data_path', 'unknown')}`.
    - **Accuracy on the test period:** average price error **{mt['lgb_mae_price']:.2f} points**, vs {mt['baseline_mae_price']:.2f}
      for a linear baseline. The 80% range contained the real price **{mt['range_coverage']:.0%}** of the time.
    - **Biggest drivers overall:** {', '.join(list(meta['importance'].keys())[:4])}.
    """)
        if rows:
            st.markdown("**Accuracy by how recently the bond last traded** (the whole point of the tool):")
            st.dataframe(pd.DataFrame(rows, columns=["Last traded", "Price MAE", "Range coverage", "Test trades"])
                         .set_index("Last traded").style.format({"Price MAE": "{:.2f}", "Range coverage": "{:.0%}"}),
                         width="stretch")
        st.markdown("Explanations are templated from the model's own feature contributions (SHAP), so every number comes from "
                    "the model. The optional Claude rewrite only changes wording and is checked to keep every number.")


with tab_price:
    price_tab()
with tab_statement:
    import statement_ui
    statement_ui.render(p)
with tab_about:
    about_tab()
