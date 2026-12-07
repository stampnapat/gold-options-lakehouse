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
