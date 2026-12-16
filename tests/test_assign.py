"""Per-strike assignment of (side, expiry) hypotheses to bulletin rows."""

from datetime import date

from cme_bulletin.infer import assign

W2, W3 = date(2026, 11, 18), date(2026, 11, 25)


def h(score, side, expiry):
    return (score, side, expiry, "DEC26", 4000.0, 0.2, 0.0)


def test_a_row_whose_only_fit_is_taken_still_gets_it():
    # Greedy gives A its best (C, W2) and leaves B with nothing.
    hyps = {0: [h(1.0, "C", W2), h(2.0, "C", W3)], 1: [h(1.5, "C", W2)]}
    out = assign(hyps)
    assert {i: (x[1], x[2]) for i, x in out.items()} == {0: ("C", W3), 1: ("C", W2)}


def test_lowest_total_score_when_every_row_fits():
    # Greedy: A (C, W2) at 1.0 forces B to (P, W2) at 5.0, total 6.0; the swap costs 2.3.
    hyps = {0: [h(1.0, "C", W2), h(1.2, "P", W2)], 1: [h(1.1, "C", W2), h(5.0, "P", W2)]}
    out = assign(hyps)
    assert (out[0][1], out[1][1]) == ("P", "C")


def test_each_key_used_once_and_rows_without_hypotheses_left_out():
    hyps = {0: [h(1.0, "C", W2)], 1: [h(1.0, "C", W2)], 2: []}
    out = assign(hyps)
    assert len(out) == 1 and 2 not in out


def test_six_rows_six_keys_are_all_assigned():
    keys = [(s, e) for e in (W2, W3, date(2026, 12, 2)) for s in "CP"]
    hyps = {i: [h(abs(i - j) + 0.1, *k) for j, k in enumerate(keys)] for i in range(6)}
    out = assign(hyps)
    assert sorted((x[1], x[2]) for x in out.values()) == sorted(keys)
    assert all((out[i][1], out[i][2]) == keys[i] for i in range(6))
