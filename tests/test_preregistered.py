"""The pre-registered counting rules, on synthetic pairs.

docs/pre-registered-tests.md is the registration; these tests hold the code to the
parts of it that are mechanical: the period boundary, the rank-1 subset, excluded
pairs that must never read as a miss, and the H2 tie going to the forward.
"""

from datetime import date

import pytest

from options_math.preregistered import (
    ALL_PAIRS,
    DEVELOPMENT,
    HOLDOUT,
    RANK_1,
    TESTS,
    period_of,
    preregistered_rows,
)


def pair(**overrides) -> dict:
    """A scored pair as gold.backtest_outcomes holds it, every metric known.

    The default expiry is in the holdout, which is what `cell()` reads by default."""
    return {
        "expiry": date(2027, 1, 5),
        "expiry_rank": 1,
        "in_1sd": True,
        "in_2sd": True,
        "in_3sd": True,
        "max_pain_closer": True,
        "inside_walls": True,
        "positive_gamma": True,
        "move_sd": 0.5,
    } | overrides


def cell(rows, hypothesis, metric, period=HOLDOUT, subset=RANK_1) -> dict:
    (found,) = [
        r
        for r in preregistered_rows(rows)
        if r["hypothesis"] == hypothesis
        and r["metric"] == metric
        and r["period"] == period
        and r["subset"] == subset
    ]
    return found


def test_period_splits_at_the_new_year():
    assert period_of(date(2026, 12, 30)) == DEVELOPMENT
    assert period_of(date(2026, 12, 31)) == DEVELOPMENT
    assert period_of(date(2027, 1, 1)) == HOLDOUT
    assert period_of(date(2027, 1, 4)) == HOLDOUT


def test_a_pair_is_counted_in_exactly_one_period():
    rows = [pair(expiry=date(2026, 12, 31)), pair(expiry=date(2027, 1, 1))]

    assert cell(rows, "H1", "in_1sd", period=DEVELOPMENT)["n"] == 1
    assert cell(rows, "H1", "in_1sd", period=HOLDOUT)["n"] == 1


def test_rank_1_subset_keeps_only_the_next_expiry():
    rows = [pair(expiry_rank=r) for r in (1, 2, 3)]

    assert cell(rows, "H1", "in_1sd", subset=RANK_1)["n"] == 1
    assert cell(rows, "H1", "in_1sd", subset=ALL_PAIRS)["n"] == 3


def test_a_null_metric_is_excluded_and_never_a_miss():
    rows = [pair(in_1sd=True), pair(in_1sd=None), pair(in_1sd=False)]

    out = cell(rows, "H1", "in_1sd")
    assert (out["n"], out["hits"], out["n_excluded"]) == (2, 1, 1)
    assert out["rate"] == pytest.approx(0.5)  # not 1/3: the NULL left the denominator


def test_every_metric_null_leaves_the_rate_null_and_the_row_present():
    nulls = dict.fromkeys(
        ("in_1sd", "in_2sd", "in_3sd", "max_pain_closer", "inside_walls", "positive_gamma")
    )
    rows = [pair(move_sd=None, **nulls)]

    for hypothesis, metric in [(t.hypothesis, t.metric) for t in TESTS]:
        out = cell(rows, hypothesis, metric)
        assert (out["n"], out["rate"], out["mean_value"]) == (0, None, None)
        assert out["n_excluded"] == 1


def test_h2_tie_against_the_forward_counts_as_a_miss_not_an_exclusion():
    # evaluate() already resolves the tie to False; the count must keep it in n.
    rows = [pair(max_pain_closer=False), pair(max_pain_closer=True)]

    out = cell(rows, "H2", "max_pain_closer")
    assert (out["n"], out["hits"], out["n_excluded"]) == (2, 1, 0)
    assert out["rate"] == pytest.approx(0.5)
    assert out["baseline"] == 0.5


def test_gamma_regimes_are_separate_denominators():
    rows = [
        pair(positive_gamma=True, move_sd=0.5),
        pair(positive_gamma=True, move_sd=-1.5),
        pair(positive_gamma=False, move_sd=3.0),
    ]

    positive = cell(rows, "H3", "abs_move_sd_positive_gamma")
    negative = cell(rows, "H3", "abs_move_sd_negative_gamma")
    assert positive["n"] == 2
    assert positive["mean_value"] == pytest.approx(1.0)  # |0.5| and |-1.5|
    assert positive["n_excluded"] == 0  # the negative pair is elsewhere, not excluded
    assert negative["n"] == 1 and negative["mean_value"] == pytest.approx(3.0)
    assert positive["hits"] is None and positive["rate"] is None


def test_an_unknown_gamma_regime_is_excluded_from_both_regimes():
    rows = [pair(positive_gamma=None)]

    for metric in ("abs_move_sd_positive_gamma", "abs_move_sd_negative_gamma"):
        out = cell(rows, "H3", metric)
        assert (out["n"], out["n_excluded"]) == (0, 1)


def test_a_known_regime_without_a_move_is_excluded_from_its_own_regime():
    rows = [pair(positive_gamma=True, move_sd=None)]

    assert cell(rows, "H3", "abs_move_sd_positive_gamma")["n_excluded"] == 1
    assert cell(rows, "H3", "abs_move_sd_negative_gamma")["n_excluded"] == 0


def test_every_test_is_reported_for_both_periods_and_both_subsets():
    rows = preregistered_rows([pair()])

    assert len(rows) == len(TESTS) * 4
    assert {(r["hypothesis"], r["metric"]) for r in rows} == {
        (t.hypothesis, t.metric) for t in TESTS
    }
    keys = {(r["hypothesis"], r["metric"], r["period"], r["subset"]) for r in rows}
    assert len(keys) == len(rows)


def test_h4_registers_no_baseline():
    """The walls have no theoretical containment share, so none is published."""
    assert cell([pair()], "H4", "inside_walls")["baseline"] is None


def test_band_baselines_are_the_textbook_shares():
    out = {(r["hypothesis"], r["metric"]): r["baseline"] for r in preregistered_rows([pair()])}
    assert [out[("H1", f"in_{k}sd")] for k in (1, 2, 3)] == [0.683, 0.954, 0.997]


def test_an_empty_period_reports_zero_not_a_crash():
    out = cell([pair(expiry=date(2026, 12, 1))], "H1", "in_1sd", period=HOLDOUT)

    assert (out["n"], out["hits"], out["rate"], out["n_excluded"]) == (0, 0, None, 0)
