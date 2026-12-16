import math

import pytest

from options_math import levels
from options_math.levels import Strike


def test_max_pain_minimizes_holder_payout():
    strikes = [Strike(90, put_oi=100), Strike(100, call_oi=10, put_oi=10), Strike(110, call_oi=100)]
    assert levels.max_pain(strikes) == 100


def test_max_pain_none_without_open_interest():
    assert levels.max_pain([Strike(100)]) is None


def test_walls_stay_inside_the_band_and_on_their_side():
    strikes = [
        Strike(3900, put_oi=999),  # outside the band
        Strike(3980, put_oi=50, call_oi=500),  # call OI below the forward is ignored
        Strike(3990, put_oi=80),
        Strike(4050, call_oi=70),
        Strike(4300, call_oi=999),  # outside the band
    ]
    w = levels.walls(strikes, low=3950, high=4100, forward=4000)
    assert (w["put_wall"], w["put_wall_oi"], w["call_wall"], w["call_wall_oi"]) == (
        3990, 80, 4050, 70,
    )  # fmt: skip


def test_atm_vol_interpolates_otm_side():
    strikes = [Strike(3950, put_iv=0.30, call_iv=0.99), Strike(4050, call_iv=0.20, put_iv=0.99)]
    assert levels.atm_vol(strikes, 4000) == pytest.approx(0.25)


def test_sd_bands_widen_with_k():
    b = levels.sd_bands(4000, 0.25, 5 / 252)
    assert b["sd3_low"] < b["sd2_low"] < b["sd1_low"] < 4000 < b["sd1_high"] < b["sd2_high"]


def test_gamma_flip_sits_between_put_and_call_open_interest():
    # Mirror image: puts below, calls above -> GEX crosses zero at the forward.
    strikes = [Strike(3950, put_oi=100, put_iv=0.2), Strike(4050, call_oi=100, call_iv=0.2)]
    flip = levels.gamma_flip(strikes, forward=4000, years=5 / 252, vol=0.2)
    assert flip == pytest.approx(4000, abs=5)
    assert (
        levels.gex_at(strikes, 3950, 5 / 252, 0.2) < 0 < levels.gex_at(strikes, 4050, 5 / 252, 0.2)
    )


def test_expiry_levels_without_vol_skips_vol_fields():
    out = levels.expiry_levels([Strike(4000, call_oi=1, put_oi=3)], forward=4000, years=0.01)
    assert out["put_call_oi_ratio"] == 3
    assert "sd1_low" not in out


def test_max_pain_tie_is_the_lowest_strike_in_any_order():
    strikes = [Strike(100, call_oi=10), Strike(110, put_oi=10)]  # payout 100 at both
    assert levels.max_pain(strikes) == levels.max_pain(strikes[::-1]) == 100


def test_wall_tie_is_the_strike_nearest_the_forward_in_any_order():
    strikes = [Strike(4060, call_oi=50), Strike(4050, call_oi=50)]
    for order in (strikes, strikes[::-1]):
        assert levels.walls(order, low=3900, high=4100, forward=4000)["call_wall"] == 4050


def test_gex_is_dollars_of_futures_delta_per_one_percent_move():
    # One call, 100 oz: gamma * OI * 100 * F^2 * 1%, with gamma = n(d1) / (F v)
    # written out here, not taken from black76.
    years, iv, f = 5 / 252, 0.2, 4000.0
    v = iv * math.sqrt(years)
    gamma = math.exp(-((v / 2) ** 2) / 2) / math.sqrt(2 * math.pi) / (f * v)
    expected = gamma * 1 * 100 * f * f * 0.01
    one = levels.gex_at([Strike(4000, call_oi=1, call_iv=iv)], f, years, iv)
    assert one == pytest.approx(expected, rel=1e-9)
    assert one == pytest.approx(56_638.6, abs=0.1)
    two = levels.gex_at([Strike(4000, call_oi=2, call_iv=iv)], f, years, iv)
    assert two == pytest.approx(2 * one)
    # Close to the real change in dollar delta over a +1% move (curvature aside).
    up = f * 1.01
    d0 = levels.black76.delta("C", f, 4000, v) * 100 * f
    d1 = levels.black76.delta("C", up, 4000, v) * 100 * up
    assert one == pytest.approx(
        d1 - d0 - levels.black76.delta("C", f, 4000, v) * 100 * f * 0.01, rel=0.05
    )
