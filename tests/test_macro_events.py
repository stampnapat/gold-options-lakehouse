from datetime import date

from cme_bulletin.calendar import is_business_day
from cme_bulletin.macro_events import COVERED_UNTIL, EVENTS, events_in_window


def _find(event, day):
    return next(e for e in EVENTS if e.event == event and e.release_date == date.fromisoformat(day))


def test_morning_release_is_priced_the_same_day():
    cpi = _find("CPI", "2026-11-10")
    assert cpi.priced_on == date(2026, 11, 10)


def test_fomc_after_settlement_is_priced_next_business_day():
    fomc = _find("FOMC", "2026-12-09")  # Wednesday 14:00 ET
    assert fomc.priced_on == date(2026, 12, 10)


def test_priced_on_skips_holiday_and_weekend():
    # PCE 2026-11-25 is a morning release on a business day: same day.
    assert _find("PCE", "2026-11-25").priced_on == date(2026, 11, 25)
    # A Friday FOMC (hypothetical) would land on Monday.
    from cme_bulletin.macro_events import MacroEvent

    assert MacroEvent(date(2026, 12, 11), "FOMC", "x").priced_on == date(2026, 12, 14)


def test_window_is_open_at_start_closed_at_end():
    # CPI on 11/10: in (11/9, 11/13], not in (11/10, 11/13].
    assert [e.label for e in events_in_window(date(2026, 11, 9), date(2026, 11, 13))] == [
        "CPI (Oct 2026)"
    ]
    assert events_in_window(date(2026, 11, 10), date(2026, 11, 13)) == []


def test_fomc_on_expiry_day_is_outside_that_window():
    # The 12/9 statement comes after 12/9's settlement.
    assert all(e.event != "FOMC" for e in events_in_window(date(2026, 12, 8), date(2026, 12, 9)))
    labels = [e.label for e in events_in_window(date(2026, 12, 9), date(2026, 12, 10))]
    assert labels == ["CPI (Nov 2026)", "FOMC (Dec 2026 meeting)"]


def test_event_list_is_clean():
    assert len(set(EVENTS)) == len(EVENTS)
    for e in EVENTS:
        assert is_business_day(e.release_date), e
        assert e.release_date <= COVERED_UNTIL


def test_window_past_the_list_is_unknown_not_empty():
    """Missing is not zero: a pair the list can't cover must not count as 'no release'."""
    from datetime import timedelta

    assert events_in_window(COVERED_UNTIL - timedelta(days=3), COVERED_UNTIL) is not None
    assert events_in_window(COVERED_UNTIL - timedelta(days=3), COVERED_UNTIL + timedelta(1)) is None


def test_outcome_row_marks_an_uncovered_window_as_unknown():
    from cme_bulletin.macro_events import macro_columns

    assert macro_columns(None) == {"macro_event_count": None, "macro_events": None}
    assert macro_columns([]) == {"macro_event_count": 0, "macro_events": None}
    cpi = _find("CPI", "2026-11-10")
    assert macro_columns([cpi]) == {"macro_event_count": 1, "macro_events": "CPI (Oct 2026)"}


def test_event_list_covers_the_next_quarter():
    """Fails in CI about a quarter before backtest windows turn NULL, as a reminder."""
    from datetime import timedelta

    assert date.today() + timedelta(days=90) <= COVERED_UNTIL, (
        "Add the next FOMC, CPI, NFP and PCE dates to cme_bulletin/macro_events.py "
        "and move COVERED_UNTIL"
    )


def test_every_month_up_to_covered_until_has_its_monthly_releases():
    """Raising COVERED_UNTIL without adding the dates would count missing releases as none."""
    months = {}
    for e in EVENTS:
        months.setdefault(e.event, set()).add((e.release_date.year, e.release_date.month))
    monthly = ("CPI", "NFP", "PCE")
    year, month = max(min(months[k]) for k in monthly)
    while (year, month) <= (COVERED_UNTIL.year, COVERED_UNTIL.month):
        for kind in monthly:
            assert (year, month) in months[kind], f"no {kind} release in {year}-{month:02d}"
        year, month = year + (month == 12), month % 12 + 1
