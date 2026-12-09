"""US macro releases that move gold, and which settlement each one reaches.

A backtest pair compares the settlement on bulletin date D with the settlement
on expiry date E, so what matters is whether a release was *priced into* a
settlement in (D, E]. COMEX gold settles at 13:30 ET:

- CPI, jobs report (NFP) and PCE come out at 08:30 ET -> same day's settlement.
- The FOMC statement comes out at 14:00 ET, after settlement -> the next
  business day's settlement.

Dates are copied by hand from the official schedules (never scraped):
- FOMC: federalreserve.gov/monetarypolicy/fomccalendars.htm (last day of each
  meeting; 2027 dates are tentative until confirmed at the meeting before)
- CPI: bls.gov/schedule/news_release/cpi.htm
- Jobs report: bls.gov/schedule/news_release/empsit.htm
- PCE (Personal Income and Outlays): bea.gov/news/schedule
Checked 2026-12-07. Extend when the agencies publish the next year.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time, timedelta

from cme_bulletin.calendar import is_business_day

SETTLEMENT_ET = time(13, 30)
RELEASE_ET = {"FOMC": time(14, 0), "CPI": time(8, 30), "NFP": time(8, 30), "PCE": time(8, 30)}


@dataclass(frozen=True)
class MacroEvent:
    release_date: date
    event: str  # FOMC | CPI | NFP | PCE
    reference: str  # data month the release covers, or the meeting

    @property
    def release_time_et(self) -> time:
        return RELEASE_ET[self.event]

    @property
    def priced_on(self) -> date:
        """First settlement that reflects the release."""
        d = self.release_date
        if self.release_time_et >= SETTLEMENT_ET or not is_business_day(d):
            d += timedelta(days=1)
            while not is_business_day(d):
                d += timedelta(days=1)
        return d

    @property
    def label(self) -> str:
        return f"{self.event} ({self.reference})"


def _e(day: str, event: str, reference: str) -> MacroEvent:
    return MacroEvent(date.fromisoformat(day), event, reference)


EVENTS: tuple[MacroEvent, ...] = (
    # FOMC decisions
    _e("2026-10-28", "FOMC", "Oct 2026 meeting"),
    _e("2026-12-09", "FOMC", "Dec 2026 meeting"),
    _e("2027-01-27", "FOMC", "Jan 2027 meeting"),
    _e("2027-03-17", "FOMC", "Mar 2027 meeting"),
    _e("2027-04-28", "FOMC", "Apr 2027 meeting"),
    _e("2027-06-09", "FOMC", "Jun 2027 meeting"),
    # CPI
    _e("2026-11-10", "CPI", "Oct 2026"),
    _e("2026-12-10", "CPI", "Nov 2026"),
    _e("2027-01-13", "CPI", "Dec 2026"),
    _e("2027-02-11", "CPI", "Jan 2027"),
    _e("2027-03-10", "CPI", "Feb 2027"),
    _e("2027-04-13", "CPI", "Mar 2027"),
    _e("2027-05-12", "CPI", "Apr 2027"),
    _e("2027-06-10", "CPI", "May 2027"),
    # Employment Situation (non-farm payrolls)
    _e("2026-11-06", "NFP", "Oct 2026"),
    _e("2026-12-04", "NFP", "Nov 2026"),
    _e("2027-01-08", "NFP", "Dec 2026"),
    _e("2027-02-05", "NFP", "Jan 2027"),
    _e("2027-03-05", "NFP", "Feb 2027"),
    _e("2027-04-02", "NFP", "Mar 2027"),
    _e("2027-05-07", "NFP", "Apr 2027"),
    _e("2027-06-04", "NFP", "May 2027"),
    # Personal Income and Outlays (PCE inflation)
    _e("2026-10-29", "PCE", "Sep 2026"),
    _e("2026-11-25", "PCE", "Oct 2026"),
    _e("2026-12-23", "PCE", "Nov 2026"),
    _e("2027-01-28", "PCE", "Dec 2026"),
    _e("2027-02-25", "PCE", "Jan 2027"),
    _e("2027-03-31", "PCE", "Feb 2027"),
    _e("2027-04-29", "PCE", "Mar 2027"),
    _e("2027-05-27", "PCE", "Apr 2027"),
    _e("2027-06-25", "PCE", "May 2027"),
)

# Last release date the list is known to be complete through.
COVERED_UNTIL = date(2027, 6, 30)


def events_in_window(start: date, end: date, events=EVENTS) -> list[MacroEvent] | None:
    """Releases priced into a settlement in (start, end], ordered by that settlement.

    None when the window ends after COVERED_UNTIL: the list can't say whether a
    release fell in it, and "unknown" must not be counted as "no release".
    """
    if end > COVERED_UNTIL:
        return None
    hits = [e for e in events if start < e.priced_on <= end]
    return sorted(hits, key=lambda e: (e.priced_on, e.event))


def macro_columns(events: list[MacroEvent] | None) -> dict:
    """The backtest's macro columns; both NULL when the window isn't covered."""
    if events is None:
        return {"macro_event_count": None, "macro_events": None}
    return {
        "macro_event_count": len(events),
        "macro_events": ", ".join(e.label for e in events) or None,
    }
