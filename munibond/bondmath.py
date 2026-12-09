"""Price/yield conversion for semi-annual municipal bonds.

Municipal bonds pay semi-annually on a 30/360 basis. Everything here works in
decimals (0.05 = a 5% coupon) and prices as a percent of par (107.607).
"""

from __future__ import annotations

import datetime as _date_mod

FREQ = 2  # semi-annual coupons


def price_from_yield(
    coupon: float,
    years: float,
    ytm: float,
    redemption: float = 100.0,
    freq: int = FREQ,
) -> float:
    """Present-value a bullet bond at *ytm*, returning price as a percent of par.

    ``redemption`` is the call or maturity price (100 for a par call). Partial
    periods are handled by discounting the whole schedule from the first coupon,
    which is the convention used to price to a call date.
    """
    if years <= 0:
        return redemption
    n = max(1, int(round(years * freq)))
    c = coupon * 100.0 / freq
    y = ytm / freq
    if abs(y) < 1e-12:
        return c * n + redemption
    discount = (1.0 + y) ** -n
    annuity = (1.0 - discount) / y
    return c * annuity + redemption * discount


def yield_from_price(
    coupon: float,
    years: float,
    price: float,
    redemption: float = 100.0,
    freq: int = FREQ,
    tol: float = 1e-10,
    max_iter: int = 200,
) -> float:
    """Invert :func:`price_from_yield` by bisection.

    Bisection rather than Newton: it cannot diverge on deep-discount or very
    long bonds, and 200 iterations over a fixed bracket is still instant.
    """
    if years <= 0:
        return 0.0
    lo, hi = -0.5, 2.0
    p_lo = price_from_yield(coupon, years, lo, redemption, freq)
    p_hi = price_from_yield(coupon, years, hi, redemption, freq)
    if (p_lo - price) * (p_hi - price) > 0:
        # Price outside the bracket; return the nearer bound.
        return lo if abs(p_lo - price) < abs(p_hi - price) else hi
    for _ in range(max_iter):
        mid = (lo + hi) / 2.0
        p_mid = price_from_yield(coupon, years, mid, redemption, freq)
        if abs(p_mid - price) < tol:
            return mid
        if (p_lo - price) * (p_mid - price) <= 0:
            hi = mid
            p_hi = p_mid
        else:
            lo = mid
            p_lo = p_mid
    return (lo + hi) / 2.0


def macaulay_duration(coupon: float, years: float, ytm: float, freq: int = FREQ) -> float:
    if years <= 0:
        return 0.0
    n = max(1, int(round(years * freq)))
    c = coupon * 100.0 / freq
    y = ytm / freq
    pv_total = 0.0
    weighted = 0.0
    for t in range(1, n + 1):
        cf = c + (100.0 if t == n else 0.0)
        pv = cf / (1.0 + y) ** t
        pv_total += pv
        weighted += pv * t
    if pv_total == 0:
        return 0.0
    return weighted / pv_total / freq


def modified_duration(coupon: float, years: float, ytm: float, freq: int = FREQ) -> float:
    return macaulay_duration(coupon, years, ytm, freq) / (1.0 + ytm / freq)


def price_to_worst(
    coupon: float,
    years_to_maturity: float,
    years_to_call: float | None,
    ytm: float,
    call_price: float = 100.0,
) -> tuple[float, float]:
    """Return (price, years_used) for a callable bond priced to worst.

    For a premium callable bond the call date is the worst case; for a discount
    bond the maturity is. The lower of the two prices at a given yield is the
    one a buyer would pay.
    """
    p_mat = price_from_yield(coupon, years_to_maturity, ytm)
    if years_to_call is None or years_to_call <= 0:
        return p_mat, years_to_maturity
    p_call = price_from_yield(coupon, years_to_call, ytm, redemption=call_price)
    if p_call <= p_mat:
        return p_call, years_to_call
    return p_mat, years_to_maturity


def de_minimis_threshold(price: float, years: float) -> float:
    """The IRS de minimis cut-off, as a price.

    Market discount below 0.25% of par per year to maturity is taxed as capital
    gain; below that threshold the discount becomes ordinary income, which is
    why deep-discount bonds need extra yield.
    """
    return 100.0 - 0.25 * max(0.0, years)


def de_minimis_depth(price: float, years: float) -> float:
    """How far a price sits below the de minimis threshold, in points.

    Zero when the bond is above the threshold.
    """
    return max(0.0, de_minimis_threshold(price, years) - price)


# ---------------------------------------------------------------------------
# Schedule-based pricing
#
# The simple annuity formulas above assume a regular first coupon period. A new
# issue almost never has one: the bonds are dated at delivery and the first
# coupon falls on the next scheduled payment date, so that coupon is long (or
# short) and pays interest accrued from the dated date. Ignoring this misprices
# the front of the curve by over 10 bp, so anything with known dates is priced
# off a real coupon schedule instead.
# ---------------------------------------------------------------------------


def days_30_360(start: _date_mod.date, end: _date_mod.date) -> int:
    """Day count on the 30/360 basis municipal bonds use."""
    d1, d2 = min(start.day, 30), end.day
    if d1 == 30 and d2 == 31:
        d2 = 30
    return (end.year - start.year) * 360 + (end.month - start.month) * 30 + (d2 - d1)


def coupon_dates(
    maturity: _date_mod.date,
    after: _date_mod.date,
    freq: int = FREQ,
    first_coupon: _date_mod.date | None = None,
) -> list[_date_mod.date]:
    """Scheduled coupon dates after *after*, stepping back from *maturity*.

    New issues commonly skip the first short period and pay their first coupon
    on the following date instead ("interest payable January 1 and July 1,
    commencing July 1, 2019"). Pass *first_coupon* to drop the earlier dates.
    """
    step = 12 // freq
    dates: list[_date_mod.date] = []
    current = maturity
    while current > after:
        dates.append(current)
        month = current.month - step
        year = current.year
        while month <= 0:
            month += 12
            year -= 1
        day = min(current.day, [31, 29 if year % 4 == 0 else 28, 31, 30, 31, 30,
                                31, 31, 30, 31, 30, 31][month - 1])
        current = _date_mod.date(year, month, day)
    dates = sorted(dates)
    if first_coupon is not None:
        dates = [d for d in dates if d >= first_coupon]
    return dates


def price_from_schedule(
    coupon: float,
    ytm: float,
    dated: _date_mod.date,
    settle: _date_mod.date,
    redemption_date: _date_mod.date,
    redemption: float = 100.0,
    freq: int = FREQ,
    first_coupon: _date_mod.date | None = None,
) -> float:
    """Clean price from a yield, using the bond's actual coupon schedule.

    The first coupon pays interest accrued from *dated*, which makes an
    irregular first period price correctly. Accrued interest to *settle* is
    deducted so the result is a clean price, quoted as a percent of par.
    """
    dates = coupon_dates(redemption_date, settle, freq, first_coupon)
    if not dates:
        return redemption
    period_days = 360 / freq
    # The first payment covers the period that is currently running: from the
    # dated date when the bond is still in its first period, and otherwise from
    # the previous coupon date. Using the dated date unconditionally would pay
    # every year since issue in one coupon when settling on a seasoned bond.
    accrual_start = _accrual_start(dates, settle, freq, dated)
    pv = 0.0
    for i, date in enumerate(dates):
        if i == 0:
            cash = coupon * 100.0 * days_30_360(accrual_start, date) / 360.0
        else:
            cash = coupon * 100.0 / freq
        if date == dates[-1]:
            cash += redemption
        exponent = days_30_360(settle, date) / period_days
        pv += cash / (1.0 + ytm / freq) ** exponent

    accrued = coupon * 100.0 * days_30_360(accrual_start, settle) / 360.0
    return pv - accrued


def _accrual_start(
    dates: list[_date_mod.date], settle: _date_mod.date, freq: int, dated: _date_mod.date
) -> _date_mod.date:
    """The date interest has accrued from as at settlement.

    That is the last coupon date on or before settlement, or the dated date when
    none has been paid yet. Stepping back only one period is not enough: when
    the issuer skips a short first period, the period before the first payment
    can itself still fall after settlement, which would otherwise produce a
    negative accrual.
    """
    step = 12 // freq
    candidate = dates[0]
    while candidate > settle:
        month, year = candidate.month - step, candidate.year
        while month <= 0:
            month += 12
            year -= 1
        try:
            candidate = _date_mod.date(year, month, candidate.day)
        except ValueError:  # pragma: no cover - day overflow
            candidate = _date_mod.date(year, month, 28)
    return max(candidate, dated)


def yield_from_schedule(
    coupon: float,
    price: float,
    dated: _date_mod.date,
    settle: _date_mod.date,
    redemption_date: _date_mod.date,
    redemption: float = 100.0,
    freq: int = FREQ,
    tol: float = 1e-10,
    max_iter: int = 200,
    first_coupon: _date_mod.date | None = None,
) -> float:
    """Invert :func:`price_from_schedule` by bisection."""
    lo, hi = -0.5, 2.0

    def f(y: float) -> float:
        return price_from_schedule(
            coupon, y, dated, settle, redemption_date, redemption, freq, first_coupon
        ) - price

    f_lo, f_hi = f(lo), f(hi)
    if f_lo * f_hi > 0:
        return lo if abs(f_lo) < abs(f_hi) else hi
    for _ in range(max_iter):
        mid = (lo + hi) / 2.0
        f_mid = f(mid)
        if abs(f_mid) < tol:
            return mid
        if f_lo * f_mid <= 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2.0


def price_to_worst_scheduled(
    coupon: float,
    ytm: float,
    dated: _date_mod.date,
    settle: _date_mod.date,
    maturity_date: _date_mod.date,
    call_date: _date_mod.date | None,
    call_price: float = 100.0,
    freq: int = FREQ,
    first_coupon: _date_mod.date | None = None,
) -> tuple[float, _date_mod.date]:
    """Price to worst across the maturity and (optional) call date."""
    p_mat = price_from_schedule(
        coupon, ytm, dated, settle, maturity_date, 100.0, freq, first_coupon
    )
    if call_date is None or call_date <= settle:
        return p_mat, maturity_date
    p_call = price_from_schedule(
        coupon, ytm, dated, settle, call_date, call_price, freq, first_coupon
    )
    if p_call <= p_mat:
        return p_call, call_date
    return p_mat, maturity_date
