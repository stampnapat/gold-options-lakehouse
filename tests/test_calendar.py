"""Expected dates are the ones printed in the bulletin's expiry table."""

from datetime import date, timedelta

import pytest

from cme_bulletin import calendar as cal


@pytest.mark.parametrize(
    ("month", "expiry"),
    [
        ("DEC26", date(2026, 11, 24)),  # Thanksgiving week
        ("JAN27", date(2026, 12, 28)),
        ("FEB27", date(2027, 1, 26)),
        ("MAR27", date(2027, 2, 23)),
        ("APR27", date(2027, 3, 24)),  # 4th last day is the eve of Good Friday
    ],
)
def test_monthly_expiry(month, expiry):
    assert cal.monthly_expiry(month) == expiry


def test_futures_month():
    assert [cal.futures_month(m) for m in ("DEC26", "JAN27", "FEB27", "MAR27")] == [
        "DEC26",
        "FEB27",
        "FEB27",
        "APR27",
    ]


def test_weekly_expiries_skip_the_monthly_expiry():
    assert cal.weekly_expiries("GWT TUE", "NOV26")[-1] == date(2026, 11, 17)  # 24th is OG Dec
    assert cal.weekly_expiries("GWW WED", "NOV26")[-1] == date(2026, 11, 25)


def test_friday_weeklies_are_nth_friday():
    assert cal.weekly_expiries("OG2 PUT", "NOV26") == [date(2026, 11, 13)]
    assert cal.weekly_expiries("OG1 CALL", "DEC26") == [date(2026, 12, 4)]


@pytest.mark.parametrize(
    ("code", "month", "expiry"),
    [
        ("OG1 CALL", "APR26", date(2026, 4, 2)),  # Good Friday
        ("OG3 PUT", "JUN26", date(2026, 6, 18)),  # Juneteenth
        ("OG4 CALL", "DEC26", date(2026, 12, 24)),  # Christmas
    ],
)
def test_holiday_friday_weekly_expires_the_business_day_before(code, month, expiry):
    assert cal.weekly_expiries(code, month) == [expiry]


def _contract_months():
    year, month = min(cal.CME_HOLIDAYS).year, 1
    while date(year, month, 1) <= cal.HOLIDAYS_COVERED_THROUGH:
        yield f"{cal.MONTHS[month - 1]}{year % 100:02d}"
        year, month = year + (month == 12), month % 12 + 1


@pytest.mark.parametrize("month", list(_contract_months()))
def test_every_weekly_expiry_is_a_business_day(month):
    codes = ["GWM MON", "GWT TUE", "GWW WED", "GWR THU"]
    codes += [f"OG{n} CALL" for n in range(1, 6)]
    for code in codes:
        for d in cal.weekly_expiries(code, month):
            assert cal.is_business_day(d), (code, month, d)


def test_underlying_switches_after_the_monthly_expiry():
    assert cal.underlying_for(date(2026, 11, 18)) == "DEC26"
    assert cal.underlying_for(date(2026, 11, 25)) == "FEB27"


def test_business_days_skip_weekends_and_holidays():
    assert cal.business_days_between(date(2026, 11, 20), date(2026, 11, 27)) == 4  # Thanksgiving


def test_coverage_end_follows_the_holiday_list():
    assert max(cal.CME_HOLIDAYS) <= cal.HOLIDAYS_COVERED_THROUGH
    assert cal.HOLIDAYS_COVERED_THROUGH == date(max(d.year for d in cal.CME_HOLIDAYS), 12, 31)


def test_near_term_inside_the_holiday_list_is_accepted():
    cal.require_covered(cal.HOLIDAYS_COVERED_THROUGH - timedelta(days=cal.NEAR_TERM_DAYS))


def test_near_term_past_the_holiday_list_fails_loudly():
    """A missing holiday would silently shift expiries and business-day counts."""
    late = cal.HOLIDAYS_COVERED_THROUGH - timedelta(days=cal.NEAR_TERM_DAYS - 1)
    with pytest.raises(cal.CalendarNotCovered, match="CME_HOLIDAYS"):
        cal.require_covered(late)


def test_inference_refuses_a_bulletin_the_calendar_does_not_cover():
    from cme_bulletin.infer import infer

    with pytest.raises(cal.CalendarNotCovered):
        infer([], cal.HOLIDAYS_COVERED_THROUGH)


def test_holiday_list_covers_the_next_quarter():
    """Fails in CI about a quarter before the pipeline would, as a reminder to extend it."""
    assert date.today() + timedelta(days=90) <= cal.HOLIDAYS_COVERED_THROUGH, (
        "Add next year's CME holidays to cme_bulletin/calendar.py"
    )
