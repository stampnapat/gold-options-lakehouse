"""Which bulletin should already be uploaded, and what to say when it isn't."""

from datetime import date

from gold_options.freshness import expected_trade_date, freshness_message, missing_trade_dates


def test_expected_is_the_previous_business_day():
    assert expected_trade_date(date(2026, 11, 18)) == date(2026, 11, 17)  # Wed -> Tue
    assert expected_trade_date(date(2026, 11, 21)) == date(2026, 11, 20)  # Sat -> Fri
    assert expected_trade_date(date(2026, 11, 23)) == date(2026, 11, 20)  # Mon -> Fri


def test_expected_skips_cme_holidays():
    assert expected_trade_date(date(2026, 11, 27)) == date(2026, 11, 25)  # Thanksgiving


def test_up_to_date_gives_no_message():
    assert freshness_message(date(2026, 11, 20), today=date(2026, 11, 21)) is None
    assert freshness_message(date(2026, 11, 20), today=date(2026, 11, 23)) is None


def test_missing_days_are_business_days_after_the_latest():
    assert missing_trade_dates(date(2026, 11, 20), today=date(2026, 11, 26)) == [
        date(2026, 11, 23),
        date(2026, 11, 24),
        date(2026, 11, 25),
    ]


def test_message_says_what_can_still_be_downloaded():
    msg = freshness_message(date(2026, 11, 20), today=date(2026, 11, 26))
    assert "2026-11-25" in msg  # still on the CME page: upload it today
    assert "2 earlier" in msg  # 23rd and 24th are gone


def test_empty_table_is_stale():
    assert "no bulletin" in freshness_message(None, today=date(2026, 11, 26))
