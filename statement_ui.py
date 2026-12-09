"""
"Read an official statement" tab of the Streamlit app.

Upload a bond's official statement (or use the bundled sample). The statement
reader extracts each CUSIP and scores 31 credit and structure indicators with
page citations. Each CUSIP is then priced by the market model, using the
fields the statement supplied, and set against the statement-based value.

Authors: Anubhav Awasthi, Ibukun Agbaje
"""
from __future__ import annotations

import datetime as dt
import hashlib
import os
import tempfile

import pandas as pd
import streamlit as st

import comps as C
import statement as S

SAMPLE = os.path.join(os.path.dirname(__file__), "tests", "munibond", "fixtures", "sample_cover.txt")
OHARE = os.path.join(os.path.dirname(__file__), "examples", "ohare-2018", "ohare-2018.analysis.json")
ARROW = {"positive": "▲", "negative": "▼", "neutral": "●", "unknown": "—"}


@st.cache_data(show_spinner=False, max_entries=8)
def _analyze(key: str, name: str, data: bytes | None, text: str | None, use_news: bool, as_of: dt.date):
    if text is not None:
        return S.analyze_statement(name, text, use_news=use_news, as_of=as_of)
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as fh:
        fh.write(data)
        path = fh.name
    try:
        return S.analyze_statement(path, use_news=use_news, as_of=as_of)
    finally:
        os.unlink(path)


def render_comps(pricer, bond: dict, res: dict, key: str = "comps"):
    """Comparable bonds and how their category trades, with a comps-only price beside the model's."""
    as_of = pricer.as_of
    if pricer.ref.empty:              # licensed per-bond table not unlocked in this copy
        return
    comps = C.find_comps(pricer.ref, bond, as_of, n=12)
    if comps.empty:
        st.caption("No comparable bonds in the reference data.")
        return
    cat = C.category_summary(comps)
    cp = C.comps_price(comps, bond, res["benchmark"], as_of)
    st.markdown("#### Comparable bonds")
    k1, k2, k3, k4 = st.columns(4)
    if cp:
        k1.metric("Price from comps alone", f"{cp['price']:.2f}",
                  f"{cp['price'] - res['price']:+.2f} vs model", delta_color="off")
    k2.metric("Median comp spread", f"{cat['median_spread_bps']:+.0f} bps")
    k3.metric("Comps traded in last 30 days", f"{cat['share_traded_30d']:.0%}")
    if "median_trades_per_year" in cat:
        k4.metric("Median trades a year", f"{cat['median_trades_per_year']:.0f}")
    tbl = C.comps_table(comps)
    # a model trained on the MSRB trade file has no state, sector or rating: hide the three empty columns
    tbl = tbl.drop(columns=[c for c in ("State", "Sector", "Rating") if c in tbl and tbl[c].nunique() <= 1
                            and str(tbl[c].iloc[0]) in ("UNK", "NR", "General Obligation") and not pricer.synthetic])
    st.dataframe(tbl, hide_index=True, width="stretch", key=key)
    st.caption("The 12 bonds closest to this one on sector, rating, years to maturity, coupon, state, call and "
               "insurance, with their last trade. The comps-only price adds the median comp spread to today's market "
               "benchmark; it is the check an analyst would do by hand, and a large gap from the model is a reason "
               "to look closer. Comp trades mix buys, sells and dealer trades, so compare it with the dealer-to-dealer price.")


@st.cache_resource(show_spinner=False)
def _ohare():
    return S.load_analysis_json(OHARE)


def render(pricer):
    st.markdown("Upload a bond's **official statement** (the PDF the issuer files when it sells the bonds). "
                "The tool reads the bonds out of it, scores 31 credit and structure factors with the page each came "
                "from, and prices every CUSIP with the market model using what the statement says.")
    sources = ["Chicago O'Hare 2018 (real 462-page statement, read in advance)",
               "Sample statement (short and synthetic, read live)", "Upload a PDF"]
    src = st.radio("Statement", sources, key="os_source")
    use_news = False
    as_of = pricer.as_of.date()
    if src == sources[0]:
        result = _ohare()
        st.caption("Read from the City of Chicago's official statement for $2.0B of O'Hare airport revenue bonds "
                   "(Dec 2018). The PDF is not in the repo; this is the saved analysis of it.")
    elif src == sources[1]:
        text = open(SAMPLE, encoding="utf-8").read()
        result = _analyze("sample", "sample_cover.txt", None, text, False, as_of)
    else:
        c1, c2 = st.columns([2, 1])
        up = c1.file_uploader("Official statement (PDF)", type=["pdf"])
        use_news = c2.checkbox("Search recent news", value=False,
                               help="Searches the web for headlines about the issuer and scores them. Slower.")
        if up is None:
            st.info("Upload a statement to begin. A text-based PDF is needed; scanned statements need OCR first.")
            return
        data = up.getvalue()
        with st.spinner("Reading the statement (a long PDF takes up to a minute)..."):
            result = _analyze(hashlib.sha1(data).hexdigest(), up.name, data, None, use_news, as_of)

    s = result.summary
    st.subheader(s.issuer or "Issuer not identified")
    st.caption(" · ".join(x for x in [
        s.obligor, f"statement dated {s.os_date}" if s.os_date else None,
        f"${s.total_par / 1e6:,.0f}M across {s.n_cusips} CUSIPs" if s.total_par else None,
        f"{result.n_pages} pages", f"{s.indicators_found} of {s.indicators_total} indicators found"] if x))
    m1, m2 = st.columns(2)
    m1.metric("Credit and structure, for price", f"{s.composite_price_score:+.2f}", s.price_verdict, delta_color="off")
    m2.metric("For trading activity", f"{s.composite_volume_score:+.2f}", s.volume_verdict, delta_color="off")
    for w in result.warnings[:5]:
        st.caption(f"Note: {w}")

    # ------------------------------------------------------------------ per-CUSIP pricing
    st.markdown("#### Every bond in the issue, priced")
    sc1, sc2 = st.columns(2)
    if getattr(pricer, "has_side", True):
        side = sc1.radio("Your side", ["Buying from a dealer", "Selling to a dealer"], horizontal=True, key="os_side")
        trade_type = "S" if side.startswith("Buying") else "P"
    else:                             # the real trade file has no buy/sell flag: mid-market prices
        sc1.caption("Mid-market prices: the real trade file has no buy/sell flag.")
        trade_type = "D"
    par = sc2.select_slider("Trade size", [5000, 25000, 100000, 1000000], value=25000, key="os_par",
                            format_func=lambda v: f"${v:,}")

    bonds = S.bonds_from_statement(result, as_of)
    rows, priced = [], {}
    for sb in bonds:
        if sb.priceable:
            rows.append({"CUSIP": sb.cusip, "Series": sb.bond["series"], "Matures": sb.bond["maturity_date"],
                         "Coupon": sb.bond["coupon"], "Model price": None, "80% range": sb.priceable,
                         "Statement value": None, "Priced to": "not priced"})
            continue
        res = S.price_bond(pricer, sb, as_of=as_of, trade_type=trade_type, par_traded=par)
        cc = S.cross_check(result, sb, res)
        priced[sb.cusip] = (sb, res, cc)
        rows.append({"CUSIP": sb.cusip, "Series": sb.bond["series"], "Matures": sb.bond["maturity_date"],
                     "Coupon": sb.bond["coupon"], "Model price": round(res["price"], 2),
                     "80% range": f"{res['price_low']:.2f} to {res['price_high']:.2f}",
                     "Statement value": round(cc.statement_price, 2) if cc.statement_price else None,
                     "Priced to": res["priced_to"]})
    table = pd.DataFrame(rows).rename(columns={"Statement value": "Statement value (at issue)"})
    table = pd.concat([table[table["Model price"].notna()], table[table["Model price"].isna()]])  # live bonds first
    st.dataframe(table, hide_index=True, width="stretch")
    st.caption(f"Model prices are as of {as_of}. The statement value is the statement reader's fair price on the "
               "statement's own date, calibrated to its reoffering yields.")
    if pricer.synthetic:
        st.caption("Model prices come from a model trained on simulated trades. They show how the pieces fit, "
                   "not what the market is paying.")
    else:
        st.caption("Model prices come from the model trained on real MSRB trades. That trade file has no rating, "
                   "state or sector, so the model uses the statement's coupon, maturity and call date and prices "
                   "every bond as if it had no trade history; the statement's credit factors are in the scorecard "
                   "below, not in the price.")

    if priced:
        pick = st.selectbox("Look at one bond", list(priced))
        sb, res, cc = priced[pick]
        a, b = st.columns([1.2, 1])
        with a:
            st.markdown(f"**{pick}**: {res['price']:.2f} per 100, 80% range {res['price_low']:.2f} to "
                        f"{res['price_high']:.2f}, priced to {res['priced_to']}.")
            st.write(pricer.explain(res, res["bond"]))
            st.info(cc.note)
        with b:
            st.markdown("**Where each input came from**")
            st.dataframe(pd.DataFrame([{"Field": k, "Value": str(sb.bond[k]), "Source": v}
                                       for k, v in sb.sources.items()]), hide_index=True, width="stretch")
            if sb.defaulted:
                st.caption("Defaulted, not read from the statement: " + ", ".join(sb.defaulted))
        render_comps(pricer, res["bond"], res, key="os_comps")

    # ------------------------------------------------------------------ scorecard
    st.markdown("#### What the statement says, factor by factor")
    sc = [{"#": x.n, "Factor": x.name, "Price": f"{ARROW.get(x.price_direction, '')} {x.price_score:+.1f}",
           "Volume": f"{ARROW.get(x.volume_direction, '')} {x.volume_score:+.1f}",
           "bp": round(x.price_bp_effect, 1) if x.found else None, "Found in the statement": x.display_value,
           "Page": ", ".join(str(e.page) for e in x.evidence[:2] if e.page)} for x in result.scores]
    st.dataframe(pd.DataFrame(sc), hide_index=True, width="stretch", height=420)
    st.caption("▲ supports a higher price or more trading, ▼ the opposite. bp is the effect on the credit spread "
               "(positive = cheaper bond). Weights are the team's judgement, editable in munibond/data/framework.json.")

    with st.expander("Evidence: the quoted text behind each factor"):
        for x in result.scores:
            if x.found and x.evidence:
                e = x.evidence[0]
                st.markdown(f"**{x.n}. {x.name}** (p. {e.page}): {x.price_rationale}  \n> {e.quote[:400]}")

    news = result.situation.news if result.situation else None
    if news is not None and news.found:
        with st.expander(f"News: {len(news.items)} headlines, {news.price_spread_bp:+.0f} bp on the credit spread"):
            for h in news.items[:10]:
                st.markdown(f"- {h.title}")

    from munibond.report.html import render_html
    st.download_button("Download the full statement report (HTML)", render_html(result),
                       file_name=f"{(s.issuer or 'statement').replace(' ', '_')}_report.html", mime="text/html")
