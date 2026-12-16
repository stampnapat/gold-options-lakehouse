"""A bulletin of a monthly expiry date: the expiring month's futures price must still
be read, from its options settling at intrinsic, so backtest pairs expiring that day
have an outcome."""

import math
from datetime import date

from cme_bulletin import calendar as cal
from cme_bulletin.infer import forward_curve, infer
from cme_bulletin.section64 import OptionRow
from options_math import black76

EXPIRY_DAY = cal.monthly_expiry("DEC26")  # OG DEC26 expires; DEC26 futures still trade
DEC_SETTLE, FEB_FORWARD = 4012.3, 4051.0


def _row(month, side, strike, settle, delta):
    name = "CALL" if side == "C" else "PUT"
    return OptionRow(
        product_code=f"OG {name}", product_desc="synthetic", contract_month=month,
        side=side, strike=float(strike), settle=settle, settle_chg=0.0, is_new=False,
        delta=delta, exercises=0, outcry_vol=0, globex_vol=0, pnt_vol=0, open_interest=10,
        oi_chg=0, page=1, line_no=0,
    )  # fmt: skip


def _bulletin():
    rows = []
    for side in "CP":
        for k in range(3850, 4200, 25):
            intrinsic = black76.price(side, DEC_SETTLE, k, 0.0)
            itm = intrinsic > 0
            rows.append(_row("DEC26", side, k, round(intrinsic, 1), 1.0 if itm else 0.0))
            t = cal.business_days_between(EXPIRY_DAY, cal.monthly_expiry("JAN27")) / 252
            v = 0.22 * math.sqrt(t)
            rows.append(_row("JAN27", side, k, round(black76.price(side, FEB_FORWARD, k, v), 1),
                             round(black76.delta(side, FEB_FORWARD, k, v), 4)))  # fmt: skip
    return rows


def test_expiring_month_forward_is_read_from_intrinsic():
    curve = forward_curve(_bulletin(), EXPIRY_DAY)
    assert abs(curve["DEC26"] - DEC_SETTLE) <= 0.05  # premiums are rounded to 0.1
    assert abs(curve["FEB27"] - FEB_FORWARD) <= 0.5


def test_without_the_trade_date_the_expiring_month_has_no_forward():
    assert "DEC26" not in forward_curve(_bulletin())


def test_expiring_monthly_rows_carry_that_forward():
    rows = _bulletin()
    out = infer(rows, EXPIRY_DAY)
    dec = [o for r, o in zip(rows, out, strict=True) if r.contract_month == "DEC26"]
    assert {o.underlying for o in dec} == {"DEC26"}
    assert all(abs(o.forward - DEC_SETTLE) <= 0.05 for o in dec)
    assert {o.expiry for o in dec} == {EXPIRY_DAY}


def test_near_the_money_expiring_rows_are_not_used():
    # In the money by less than EXPIRING_MIN_SETTLE: too close to call, left out.
    rows = [_row("DEC26", "C", 4000, 0.4, 1.0)] * 5
    assert "DEC26" not in forward_curve(rows, EXPIRY_DAY)


def test_expiry_day_is_a_business_day_inside_the_calendar():
    assert cal.is_business_day(EXPIRY_DAY) and EXPIRY_DAY == date(2026, 11, 24)
