"""OI zones on synthetic strikes: bucketing, shares, ranks and unknown changes."""

import pytest

from options_math.zones import DEFAULT_WIDTH, ZoneStrike, oi_zones, zone_center


def strikes(*specs) -> list[ZoneStrike]:
    """(strike, call_oi, put_oi[, call_chg, put_chg]) tuples as ZoneStrike rows."""
    return [ZoneStrike(*s) for s in specs]


def by_center(zones) -> dict[float, dict]:
    return {z["zone_center"]: z for z in zones}


def test_a_strike_on_the_upper_boundary_goes_to_the_higher_zone():
    w = DEFAULT_WIDTH
    assert zone_center(4000.0) == 4000.0
    assert zone_center(4000.0 + w / 2) == 4000.0 + w  # 4012.5 -> 4025, not 4000
    assert zone_center(4000.0 + w / 2 - 0.01) == 4000.0
    assert zone_center(4000.0 - w / 2) == 4000.0  # the zone's own lower edge


def test_strikes_inside_one_width_share_a_zone():
    zones = oi_zones(strikes((3990.0, 1, 0), (4000.0, 2, 0), (4010.0, 3, 0)), forward=4000.0)

    assert [z["zone_center"] for z in zones] == [4000.0]
    assert (zones[0]["zone_low"], zones[0]["zone_high"]) == (3987.5, 4012.5)
    assert zones[0]["call_oi"] == 6


def test_shares_of_expiry_oi_sum_to_one():
    zones = oi_zones(
        strikes((3950.0, 10, 5), (4000.0, 20, 0), (4025.0, 0, 7), (4100.0, 3, 1)),
        forward=4000.0,
    )

    assert sum(z["share_of_expiry_oi"] for z in zones) == pytest.approx(1.0)
    assert sum(z["total_oi"] for z in zones) == 46


def test_an_expiry_with_no_open_interest_leaves_the_share_null():
    zones = oi_zones(strikes((4000.0, 0, 0), (4100.0, None, None)), forward=4000.0)

    assert [z["share_of_expiry_oi"] for z in zones] == [None, None]


def test_ranks_order_by_size_and_break_ties_on_the_lower_zone_center():
    zones = by_center(
        oi_zones(
            strikes(
                (3950.0, 5, 0, 1, 0),  # smallest OI, largest growth
                (4000.0, 40, 0, 0, 0),
                (4100.0, 40, 0, -5, 0),  # same OI as 4000, higher centre
            ),
            forward=4000.0,
        )
    )

    assert [zones[c]["rank_by_oi"] for c in (4000.0, 4100.0, 3950.0)] == [1, 2, 3]
    assert [zones[c]["rank_by_oi_chg"] for c in (3950.0, 4000.0, 4100.0)] == [1, 2, 3]


def test_row_order_does_not_change_the_ranking():
    rows = strikes((3950.0, 40, 0, 1, 0), (4000.0, 40, 0, 1, 0), (4100.0, 40, 0, 1, 0))
    ranks = [z["rank_by_oi"] for z in oi_zones(rows, forward=4000.0)]

    assert ranks == [1, 2, 3]
    assert [z["rank_by_oi"] for z in oi_zones(rows[::-1], forward=4000.0)] == ranks


def test_a_zone_with_no_known_change_stays_null_and_ranks_last():
    zones = by_center(
        oi_zones(strikes((4000.0, 10, 10), (4100.0, 10, 10, 4, None)), forward=4000.0)
    )

    unknown, known = zones[4000.0], zones[4100.0]
    assert unknown["total_oi_chg"] is None
    assert unknown["prior_oi"] is None and unknown["pct_chg"] is None
    assert unknown["rank_by_oi_chg"] == 2  # after every zone with a known change
    assert known["total_oi_chg"] == 4  # the put side's unknown change counts as 0
    assert known["rank_by_oi_chg"] == 1


def test_a_partly_known_change_sums_the_known_rows():
    zones = oi_zones(strikes((3995.0, 10, 0, None, None), (4005.0, 10, 0, 3, 2)), forward=4000.0)

    assert len(zones) == 1
    assert zones[0]["call_oi_chg"] == 3 and zones[0]["put_oi_chg"] == 2
    assert zones[0]["total_oi_chg"] == 5
    assert zones[0]["prior_oi"] == 15


def test_pct_chg_is_null_when_the_whole_zone_is_new():
    zones = oi_zones(strikes((4000.0, 12, 0, 12, 0)), forward=4000.0)

    assert zones[0]["prior_oi"] == 0  # every lot opened today
    assert zones[0]["pct_chg"] is None


def test_pct_chg_is_null_when_prior_oi_is_negative():
    """OI minus its printed change can go below 0 on a misparsed or revised row."""
    zones = oi_zones(strikes((4000.0, 10, 0, 20, 0)), forward=4000.0)

    assert zones[0]["prior_oi"] == -10
    assert zones[0]["pct_chg"] is None


def test_pct_chg_measures_growth_against_yesterday():
    zones = oi_zones(strikes((4000.0, 150, 0, 50, 0)), forward=4000.0)

    assert zones[0]["prior_oi"] == 100
    assert zones[0]["pct_chg"] == pytest.approx(50.0)


def test_distance_to_forward_is_zero_inside_the_zone_and_the_gap_outside():
    zones = by_center(
        oi_zones(strikes((3900.0, 1, 1), (4000.0, 1, 1), (4100.0, 1, 1)), forward=4005.0)
    )

    assert zones[4000.0]["distance_to_forward"] == 0.0
    assert zones[3900.0]["distance_to_forward"] == pytest.approx(4005.0 - 3912.5)
    assert zones[4100.0]["distance_to_forward"] == pytest.approx(4087.5 - 4005.0)


def test_distance_to_forward_is_null_without_a_forward():
    zones = oi_zones(strikes((4000.0, 1, 1)), forward=None)

    assert zones[0]["distance_to_forward"] is None
    assert zones[0]["total_oi"] == 2  # the rest of the zone is still computed


def test_null_open_interest_counts_as_zero():
    zones = oi_zones(strikes((4000.0, None, 5), (4005.0, 3, None)), forward=4000.0)

    assert zones[0]["call_oi"] == 3 and zones[0]["put_oi"] == 5
    assert zones[0]["total_oi"] == 8


def test_a_wider_zone_merges_the_neighbours():
    rows = strikes((3975.0, 1, 0), (4000.0, 1, 0), (4025.0, 1, 0))

    assert len(oi_zones(rows, forward=4000.0)) == 3
    assert len(oi_zones(rows, forward=4000.0, width=100.0)) == 1
