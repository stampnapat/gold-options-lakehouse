"""Is the latest bulletin uploaded? Bulletins arrive by hand, so a missed day is silent.

The CME Daily Bulletin page keeps only the previous trade date's bulletin, so a day
that isn't downloaded before the next one is published is lost for good. The daily
freshness job (src/checks/freshness.py) fails, and emails, while the expected bulletin
can still be fetched.
"""

from __future__ import annotations

from datetime import date, timedelta

from cme_bulletin.calendar import is_business_day


def expected_trade_date(today: date) -> date:
    """The latest trade date whose bulletin should be uploaded by `today`."""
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
