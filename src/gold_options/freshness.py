"""Is the latest bulletin uploaded? Bulletins arrive by hand, so a missed day is silent.

The CME Daily Bulletin page keeps only the previous trade date's bulletin, so a day
that isn't downloaded before the next one is published is lost for good. The daily
freshness job (src/checks/freshness.py) records a status row, and the SQL alert
bulletin_freshness emails its message while the expected bulletin can still be fetched.
"""

from __future__ import annotations

from datetime import date, timedelta

from cme_bulletin.calendar import (
    HOLIDAYS_COVERED_THROUGH,
    CalendarNotCovered,
    is_business_day,
)


def require_covered(today: date) -> None:
    """Refuse to name an expected bulletin from days CME_HOLIDAYS does not cover.

    Past the list's end every weekday looks like a business day, so a holiday would be
    reported as a missing bulletin every day, with no way to clear it.
    """
    if today - timedelta(days=1) > HOLIDAYS_COVERED_THROUGH:
        raise CalendarNotCovered(
            f"CME_HOLIDAYS ends {HOLIDAYS_COVERED_THROUGH}, so the freshness check cannot "
            f"tell a holiday from a missing bulletin on {today}: add next year's CME "
            "holidays to cme_bulletin/calendar.py"
        )


def expected_trade_date(today: date) -> date:
    """The latest trade date whose bulletin should be uploaded by `today`."""
    require_covered(today)
    d = today - timedelta(days=1)
    while not is_business_day(d):
        d -= timedelta(days=1)
    return d


def missing_trade_dates(latest: date, today: date) -> list[date]:
    """Business days after `latest` up to the expected trade date."""
    expected = expected_trade_date(today)
    out, d = [], latest + timedelta(days=1)
    while d <= expected:
        if is_business_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def freshness_message(latest: date | None, today: date) -> str | None:
    """None when up to date, otherwise what to download and what is already lost."""
    expected = expected_trade_date(today)
    if latest is None:
        return f"no bulletin loaded yet; download the {expected.isoformat()} bulletin today"
    missing = missing_trade_dates(latest, today)
    if not missing:
        return None
    lost = len(missing) - 1
    msg = (
        f"Latest bulletin loaded is {latest.isoformat()}. Download and upload the "
        f"{expected.isoformat()} bulletin today, before CME replaces it"
    )
    if lost:
        msg += f"; {lost} earlier trade date(s) are no longer on the CME page"
    return msg + "."


def freshness_status(latest: date | None, today: date) -> dict:
    """One row for ops.bulletin_freshness; `message` is None when up to date.

    An uncovered calendar is reported in `message` rather than raised: the alert puts
    the message in the email, while a failed task's email would not say why.
    """
    try:
        require_covered(today)
    except CalendarNotCovered as e:
        return {
            "today": today,
            "latest_trade_date": latest,
            "expected_trade_date": None,
            "missing_days": None,
            "lost_days": None,
            "message": str(e),
        }
    missing = None if latest is None else len(missing_trade_dates(latest, today))
    return {
        "today": today,
        "latest_trade_date": latest,
        "expected_trade_date": expected_trade_date(today),
        "missing_days": missing,
        "lost_days": None if missing is None else max(missing - 1, 0),
        "message": freshness_message(latest, today),
    }
