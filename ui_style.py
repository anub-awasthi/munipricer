"""
Look and feel for the Streamlit app: one stylesheet, the page header and the factor chart.
Nothing here changes a number; it only changes how the page is drawn.
"""
import altair as alt
import streamlit as st

GREEN, INK, MUTED, LINE, UP, DOWN = "#1f5f4a", "#1b2230", "#5b6472", "#e4e1d8", "#1f7a5c", "#c2573f"

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Fraunces:opsz,wght@9..144,600&display=swap');
html, body, [class*="st-"], .stMarkdown, button, input, textarea { font-family: 'Inter', -apple-system, 'Segoe UI', sans-serif; }
.block-container { max-width: 1240px; padding-top: 2.2rem; padding-bottom: 4rem; }
[data-testid="stHeader"] { background: transparent; }

.mp-hero { background: linear-gradient(120deg, #17463a 0%, #1f5f4a 55%, #2c7a5f 100%); color: #fff; border-radius: 18px;
           padding: 30px 36px 26px; margin-bottom: 18px; box-shadow: 0 10px 30px rgba(23, 70, 58, .18); }
.mp-hero h1 { font-family: 'Fraunces', Georgia, serif; font-size: 2.6rem; line-height: 1.1; margin: 0 0 6px; padding: 0;
              color: #fff; letter-spacing: -.01em; }
.mp-hero p { margin: 0; font-size: 1.05rem; color: rgba(255,255,255,.88); max-width: 760px; }
.mp-hero .mp-team { margin-top: 14px; font-size: .82rem; color: rgba(255,255,255,.7); }
.mp-chips { margin-top: 16px; display: flex; gap: 8px; flex-wrap: wrap; }
.mp-chip { background: rgba(255,255,255,.14); border: 1px solid rgba(255,255,255,.22); border-radius: 999px;
           padding: 4px 12px; font-size: .78rem; color: #fff; }

h2, h3, h4 { color: #1b2230; letter-spacing: -.01em; }
h3 { font-weight: 650 !important; }

[data-testid="stMetric"] { background: #fff; border: 1px solid #e4e1d8; border-radius: 14px; padding: 15px 15px 13px;
                           box-shadow: 0 1px 2px rgba(27, 34, 48, .04); min-height: 124px; }
[data-testid="stMetricLabel"] p { font-size: .74rem; text-transform: uppercase; letter-spacing: .06em; color: #5b6472;
                                  font-weight: 600; }
[data-testid="stMetricValue"] { font-weight: 650; color: #1b2230; font-size: 1.45rem; line-height: 1.25; }
[data-testid="stMetricValue"] > div, [data-testid="stMetricDelta"], [data-testid="stMetricDelta"] > div {
    white-space: normal !important; overflow: visible !important; text-overflow: clip !important; }
[data-testid="stMetricDelta"] { font-size: .78rem; height: auto !important; }
[data-testid="stMetricDelta"] * { white-space: normal !important; overflow: visible !important; }

[data-baseweb="tab-list"] { gap: 6px; border-bottom: 1px solid #e4e1d8; }
[data-baseweb="tab"] { padding: 10px 18px; border-radius: 10px 10px 0 0; }
[data-baseweb="tab"] p { font-size: 1rem; font-weight: 600; }
[data-baseweb="tab"][aria-selected="true"] { background: #fff; }
[data-baseweb="tab-highlight"] { height: 3px; border-radius: 3px; }

[data-testid="stAlert"] { border-radius: 12px; border: 1px solid rgba(27, 34, 48, .06); }
[data-testid="stDataFrame"] { border: 1px solid #e4e1d8; border-radius: 12px; overflow: hidden; background: #fff; }
[data-testid="stExpander"] details { border-radius: 12px; border-color: #e4e1d8; background: #fff; }
[data-testid="stTextInput"] input, [data-baseweb="select"] > div { border-radius: 10px; }
[data-testid="stVegaLiteChart"] { background: #fff; border: 1px solid #e4e1d8; border-radius: 14px; overflow: hidden; }
.stButton button, [data-testid="stDownloadButton"] button { border-radius: 10px; font-weight: 600; }
hr { border-color: #e4e1d8 !important; margin: 1.6rem 0 !important; }
[data-testid="stCaptionContainer"] { color: #5b6472; }
</style>
"""


def inject():
    st.markdown(CSS, unsafe_allow_html=True)


def hero(chips: list[str]):
    tags = "".join(f'<span class="mp-chip">{c}</span>' for c in chips)
    st.markdown(
        '<div class="mp-hero"><h1>MuniPricer</h1>'
        "<p>A fair-price estimate for any municipal bond, even one that hasn't traded in months: "
        "a price, a range and a reason.</p>"
        f'<div class="mp-chips">{tags}</div>'
        '<div class="mp-team">Built by Anubhav Awasthi, Ibukun Agbaje and Eno Okon for AI Essentials, Booth Fall 2026</div>'
        "</div>", unsafe_allow_html=True)


def factor_chart(chart_df):
    """Horizontal bars of each factor's price impact: green pushes the price up, red pushes it down."""
    d = chart_df.reset_index().rename(columns={chart_df.index.name or "index": "label"})
    d["direction"] = d["price_pts"].map(lambda v: "Pushes price up" if v >= 0 else "Pushes price down")
    base = alt.Chart(d).encode(
        y=alt.Y("label:N", sort=alt.SortField("price_pts", order="descending"), title=None,
                axis=alt.Axis(labelLimit=220, labelFontSize=13, labelColor=INK, ticks=False, domain=False)),
        x=alt.X("price_pts:Q", title="Price impact (points per 100)",
                axis=alt.Axis(gridColor="#eeece6", labelColor=MUTED, titleColor=MUTED, domain=False, ticks=False)),
        tooltip=[alt.Tooltip("label:N", title="Factor"), alt.Tooltip("price_pts:Q", title="Points", format="+.2f")])
    bars = base.mark_bar(cornerRadius=4, height=18).encode(
        color=alt.Color("direction:N", scale=alt.Scale(domain=["Pushes price up", "Pushes price down"], range=[UP, DOWN]),
                        legend=alt.Legend(title=None, orient="bottom", labelColor=MUTED)))
    zero = alt.Chart(d).mark_rule(color="#9aa1ac").encode(x=alt.datum(0))
    st.altair_chart((bars + zero).properties(height=max(200, 34 * len(d) + 60)).properties(padding={"left": 14, "right": 22, "top": 16, "bottom": 10})
                    .configure_view(strokeWidth=0),
                    width="stretch")
