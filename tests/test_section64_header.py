"""Bulletin header fields silver ranks on: trade date, status and bulletin number."""

from datetime import date

import pytest

from cme_bulletin.section64 import parse_lines

TITLE = "PG64 BULLETIN # {num}@ METALS OPTION PRODUCTS Tue, Mar 03, 2026 PG64"


@pytest.mark.parametrize("status", ["FINAL", "PRELIMINARY"])
def test_status_and_number_are_read_from_the_header(status):
    res = parse_lines([(1, 1, TITLE.format(num=42)), (1, 2, status)])
    assert (res.trade_date, res.status, res.bulletin_number) == (date(2026, 3, 3), status, 42)


def test_a_bulletin_without_a_status_line_has_no_status():
    # silver ranks FINAL first; a missing status must stay NULL, not default to FINAL.
    res = parse_lines([(1, 1, TITLE.format(num=42))])
    assert res.status is None and res.bulletin_number == 42


def test_status_word_inside_other_text_is_not_the_status():
    res = parse_lines([(1, 1, TITLE.format(num=42)), (1, 2, "FINAL SETTLEMENT PRICES")])
    assert res.status is None
