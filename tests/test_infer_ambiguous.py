"""Rows whose side the price can't settle: inference must leave them open, not guess.

Uses the synthetic-bulletin helpers of test_infer.
"""

from datetime import date

from test_infer import TRADE_DATE, row

from cme_bulletin import calendar as cal
from cme_bulletin.infer import infer


def _monthly():
    return [
        row(f"OG {name}", month, side, k, cal.monthly_expiry(month))
        for month in ("DEC26", "JAN27")
        for side, name in (("C", "CALL"), ("P", "PUT"))
        for k in range(3800, 4250, 25)
    ]


def test_expiring_at_the_money_pair_is_not_given_one_side_twice():
    # Expiring today at strike == forward, call and put both settle near 0: the
    # price cannot tell them apart, so neither may claim a side by rounding noise.
    from dataclasses import replace

    live = row("GMW MON", "NOV26", "C", 4000, date(2026, 11, 16))
    atm = [replace(live, settle=0.1, delta=1.0, open_interest=0) for _ in "CP"]
    out = infer(_monthly() + atm, TRADE_DATE)[-2:]
    sides = [o.side for o in out]
    assert sides.count("P") < 2 and sides.count("C") < 2


def test_printed_zero_delta_is_treated_like_no_delta():
    from dataclasses import replace

    wing = row("GWW WED", "NOV26", "P", 3600, date(2026, 11, 18))
    no_delta, zero_delta = (
        replace(wing, settle=0.1, delta=None),
        replace(wing, settle=0.1, delta=0.0),
    )
    a, b = infer(_monthly() + [no_delta, zero_delta], TRADE_DATE)[-2:]
    assert (a.method, a.side) == (b.method, b.side) == ("moneyness", "P")


def test_minimum_tick_wing_of_a_later_week_does_not_take_the_expiring_series():
    # GMW MON expires on the trade date. Far out of the money, today's call settles
    # at 0 and next week's trades at the 0.1 tick with no delta; both are within
    # INTRINSIC_TOL of intrinsic, but only one row can be today's call.
    from dataclasses import replace

    wing = row("GMW MON", "NOV26", "C", 4600, date(2026, 11, 16))
    expiring = replace(wing, settle=0.0, delta=None, open_interest=0)
    next_week = replace(wing, settle=0.1, delta=None, open_interest=17)
    a, b = infer(_monthly() + [next_week, expiring], TRADE_DATE)[-2:]
    assert (b.method, b.side, b.expiry) == ("intrinsic", "C", TRADE_DATE)
    assert (a.method, a.side, a.expiry) == ("moneyness", "C", None)
