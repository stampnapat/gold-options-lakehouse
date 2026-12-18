"""The pre-registered backtest hypotheses, frozen before the holdout data exists.

`docs/pre-registered-tests.md` is the registration and explains why each rule is
what it is. This module is the only place that decides which pairs count, so the
rules cannot drift between the doc, the pipeline and an ad-hoc query.

Each hypothesis is a row in `TESTS`, not a branch: a test names the column it
reads, the statistic it computes, its baseline, which pairs form its denominator
and what makes a pair's value unknown. Counting then runs once for every test,
period and subset.

Three-way counting, because a missing level must never read as a miss:

- `selects` False: the pair belongs to another cell (the other gamma regime) and
  is not counted anywhere here.
- `selects` None or `value` None: the pair is in scope but its metric is unknown
  (a NULL level). It is counted in `n_excluded`, never in `n` and never as a miss.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

Row = Mapping[str, object]

# Periods are cut by EXPIRY date, not trade date: a pair's outcome is only known
# once its expiry settles, so the expiry is what decides which era it belongs to.
DEVELOPMENT_END = date(2026, 12, 31)
DEVELOPMENT = "development"
HOLDOUT = "holdout"
PERIODS = (DEVELOPMENT, HOLDOUT)

# Pairs from nearby bulletins share most of their path. expiry_rank = 1, the next
# expiry from each bulletin, is the primary low-overlap subset; all pairs are
# secondary and are reported beside it.
RANK_1 = "rank_1"
ALL_PAIRS = "all_pairs"
SUBSETS = (RANK_1, ALL_PAIRS)

RATE = "rate"
MEAN = "mean"


def period_of(expiry: date) -> str:
    """Development through 31 Dec 2026, holdout from 1 Jan 2027."""
    return DEVELOPMENT if expiry <= DEVELOPMENT_END else HOLDOUT


def in_subset(row: Row, subset: str) -> bool:
    return subset == ALL_PAIRS or int(row["expiry_rank"]) == 1


def _flag(column: str) -> Callable[[Row], bool | None]:
    """A BOOLEAN outcome column, NULL kept as None rather than False."""

    def read(row: Row) -> bool | None:
        value = row.get(column)
        return None if value is None else bool(value)

    return read


def _negated(read: Callable[[Row], bool | None]) -> Callable[[Row], bool | None]:
    def negate(row: Row) -> bool | None:
        value = read(row)
        return None if value is None else not value

    return negate


def _abs_move_sd(row: Row) -> float | None:
    move_sd = row.get("move_sd")
    return None if move_sd is None else abs(float(move_sd))


def _always(row: Row) -> bool:
    return True


@dataclass(frozen=True)
class PreregisteredTest:
    """One pre-registered metric: what to read, over which pairs, against what."""

    hypothesis: str
    metric: str
    statistic: str  # RATE or MEAN
    baseline: float | None
    value: Callable[[Row], bool | float | None]
    # A plain function default: dataclass __init__ writes it to the instance, so it
    # stays a function and never binds as a method.
    selects: Callable[[Row], bool | None] = _always


_positive_gamma = _flag("positive_gamma")

TESTS: Sequence[PreregisteredTest] = (
    # H1: a lognormal band priced at the bulletin's own ATM vol should hold these shares.
    PreregisteredTest("H1", "in_1sd", RATE, 0.683, _flag("in_1sd")),
    PreregisteredTest("H1", "in_2sd", RATE, 0.954, _flag("in_2sd")),
    PreregisteredTest("H1", "in_3sd", RATE, 0.997, _flag("in_3sd")),
    # H2: max pain against the forward as the naive forecast. A tie counts for the
    # forward (options_math.backtest.evaluate), so 50% is the coin-flip reference.
    PreregisteredTest("H2", "max_pain_closer", RATE, 0.5, _flag("max_pain_closer")),
    # H3: move size by gamma regime. The two regimes are separate denominators, so
    # each test selects its own pairs instead of excluding the other as unknown.
    PreregisteredTest(
        "H3",
        "abs_move_sd_positive_gamma",
        MEAN,
        None,
        _abs_move_sd,
        selects=_positive_gamma,
    ),
    PreregisteredTest(
        "H3",
        "abs_move_sd_negative_gamma",
        MEAN,
        None,
        _abs_move_sd,
        selects=_negated(_positive_gamma),
    ),
    # H4: containment between the OI walls. No theoretical share to compare against,
    # so the doc registers it as descriptive with the 1 SD rate beside it.
    PreregisteredTest("H4", "inside_walls", RATE, None, _flag("inside_walls")),
)


def tally(rows: Iterable[Row], test: PreregisteredTest) -> dict:
    """Count one test over already filtered pairs."""
    n = excluded = 0
    total = 0.0
    for row in rows:
        selected = test.selects(row)
        if selected is False:
            continue
        value = None if selected is None else test.value(row)
        if value is None:
            excluded += 1
            continue
        n += 1
        total += float(value)
    is_rate = test.statistic == RATE
    return {
        "hypothesis": test.hypothesis,
        "metric": test.metric,
        "statistic": test.statistic,
        "baseline": test.baseline,
        "n": n,
        "hits": int(total) if is_rate else None,
        "rate": (total / n if n else None) if is_rate else None,
        "mean_value": None if is_rate else (total / n if n else None),
        "n_excluded": excluded,
    }


def preregistered_rows(rows: Iterable[Row]) -> list[dict]:
    """One row per test, period and subset, in a fixed order."""
    pairs = list(rows)
    out = []
    for test in TESTS:
        for period in PERIODS:
            for subset in SUBSETS:
                cell = [
                    row
                    for row in pairs
                    if period_of(row["expiry"]) == period and in_subset(row, subset)
                ]
                out.append(tally(cell, test) | {"period": period, "subset": subset})
    return out
