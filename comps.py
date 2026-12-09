"""
Comparable bonds: the 10+ bonds most like this one, and how they have been trading.

Added after the practitioner review (Justin, Dec 2026): munis are highly varied
but comparable within categories, and an analyst judges a bond that rarely
trades by looking at similar bonds that do. This module does that in the open:

  * `find_comps`        ranks every bond in the reference table by similarity
                        (sector, rating, years to maturity, coupon, state,
                        call and insurance), and returns the closest ones with
                        their last trade and recent activity.
  * `category_summary`  summarises the group: how often it trades, how many
                        traded in the last 30 days, and its median spread.
  * `comps_price`       a transparent price from the comps alone (median comp
                        spread + today's benchmark), shown beside the model's
                        price as a check an analyst can follow by hand.

Authors: Anubhav Awasthi, Ibukun Agbaje, Eno Okon
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from features import RATING_NUM, price_from_yield

# similarity weights: one unit of distance = one of these
W_RATING = 1.0        # per rating notch
W_YEARS = 0.5         # per year of maturity difference
W_COUPON = 1.0        # per percentage point of coupon
W_STATE = 0.5         # different state
W_CALL = 0.75         # different call status
W_INSURED = 0.5       # different insurance status
SECTOR_PENALTY = 4.0  # a different sector is a weak comp; used only if the sector has too few bonds


def activity_from_trades(df: pd.DataFrame, as_of) -> pd.DataFrame:
    """Per-CUSIP trade counts over the last 90 and 365 days before `as_of` (for bond_reference.csv)."""
    as_of = pd.Timestamp(as_of)
    d = df[df["trade_date"] <= as_of]
    g = d.groupby("cusip")["trade_date"]
    out = pd.DataFrame({
        "n_trades_90d": g.apply(lambda s: int((s > as_of - np.timedelta64(90, "D")).sum())),
        "n_trades_365d": g.apply(lambda s: int((s > as_of - np.timedelta64(365, "D")).sum())),
    })
    return out.reset_index()


def _years(ref: pd.DataFrame, as_of) -> pd.Series:
    return (pd.to_datetime(ref["maturity_date"]) - pd.Timestamp(as_of)).dt.days / 365.25


def find_comps(ref: pd.DataFrame, bond: dict, as_of, n: int = 12, min_same_sector: int = 10) -> pd.DataFrame:
    """The `n` bonds in `ref` most similar to `bond`, closest first, excluding the bond itself."""
    as_of = pd.Timestamp(as_of)
    r = ref.copy()
    if "cusip" in bond:
        r = r[r["cusip"] != str(bond["cusip"]).upper()]
    r = r[pd.to_datetime(r["maturity_date"]) > as_of]
    years = _years(r, as_of)
    target_years = (pd.Timestamp(bond["maturity_date"]) - as_of).days / 365.25
    rnum = r["rating"].map(RATING_NUM).fillna(RATING_NUM["NR"])
    target_r = RATING_NUM.get(bond.get("rating", "NR"), RATING_NUM["NR"])
    same_sector = r["sector"] == bond.get("sector")
    dist = (W_RATING * (rnum - target_r).abs()
            + W_YEARS * (years - target_years).abs()
            + W_COUPON * (r["coupon"].astype(float) - float(bond["coupon"])).abs()
            + W_STATE * (r["state"] != bond.get("state")).astype(float)
            + W_CALL * (r["callable"].astype(bool) != bool(bond.get("callable", False))).astype(float)
            + W_INSURED * (r["insured"].astype(bool) != bool(bond.get("insured", False))).astype(float))
    if same_sector.sum() >= min_same_sector:
        r, dist, years = r[same_sector], dist[same_sector], years[same_sector]
    else:
        dist = dist + SECTOR_PENALTY * (~same_sector).astype(float)
    out = r.assign(years_to_maturity=years, distance=dist).nsmallest(n, "distance")
    out["days_since_last_trade"] = (as_of - pd.to_datetime(out["last_trade_date"])).dt.days
    return out.reset_index(drop=True)


def category_summary(comps: pd.DataFrame) -> dict:
    """How the comparable group trades: what an analyst would say about the category."""
    if comps.empty:
        return {"n": 0}
    out = {
        "n": len(comps),
        "median_spread_bps": float(np.nanmedian(comps["last_spread"]) * 100),
        "spread_iqr_bps": float((np.nanpercentile(comps["last_spread"], 75)
                                 - np.nanpercentile(comps["last_spread"], 25)) * 100),
        "median_days_since_trade": float(comps["days_since_last_trade"].median()),
        "share_traded_30d": float((comps["days_since_last_trade"] <= 30).mean()),
    }
    if "n_trades_365d" in comps:
        out["median_trades_per_year"] = float(comps["n_trades_365d"].median())
    return out


def comps_price(comps: pd.DataFrame, bond: dict, benchmark: float, as_of) -> dict | None:
    """Price from the comps alone: median comp spread over today's benchmark, converted with bond math.

    The comps' spreads are as of their own last trades. Using the median keeps one odd-lot print from moving it.
    The middle half of comp spreads gives the range."""
    s = comps["last_spread"].dropna()
    if len(s) < 3:
        return None
    years = max((pd.Timestamp(bond["maturity_date"]) - pd.Timestamp(as_of)).days / 365.25, 0.25)
    c = float(bond["coupon"])
    y, lo, hi = benchmark + s.median(), benchmark + s.quantile(0.25), benchmark + s.quantile(0.75)
    return {"price": float(price_from_yield(c, y, years)[0]), "yield": float(y),
            "price_low": float(price_from_yield(c, hi, years)[0]), "price_high": float(price_from_yield(c, lo, years)[0]),
            "n": int(len(s))}


def comps_table(comps: pd.DataFrame) -> pd.DataFrame:
    """Display version of the comps for the app."""
    cols = {"cusip": "CUSIP", "state": "State", "sector": "Sector", "rating": "Rating", "coupon": "Coupon",
            "years_to_maturity": "Years left", "last_trade_date": "Last trade", "days_since_last_trade": "Days ago",
            "last_price": "Last price", "last_yield": "Last yield", "last_spread": "Spread (bps)",
            "n_trades_365d": "Trades, last year"}
    t = comps[[c for c in cols if c in comps]].copy()
    t["last_spread"] = (t["last_spread"] * 100).round(0)
    t["years_to_maturity"] = t["years_to_maturity"].round(1)
    t["last_trade_date"] = pd.to_datetime(t["last_trade_date"]).dt.date
    return t.rename(columns=cols)
