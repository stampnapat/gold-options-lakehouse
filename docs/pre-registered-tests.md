# Pre-registered backtest tests

Registered 18 December 2026, before any January 2027 bulletin was loaded.

## Why this exists

The backtest can be read many ways: four hypotheses, three horizons, two subsets, a
choice of which pairs to drop. Picking the reading after seeing the numbers turns noise
into a finding. This file fixes the questions, the metrics and the denominators first.
`src/options_math/preregistered.py` implements them and `gold.backtest_preregistered`
publishes the counts, so a later query cannot quietly use a different rule.

As of registration the scored data is 97 pairs from 16 bulletins, 9 November to 15
December 2026, all inside one month. That month holds one sell-off and one calm
stretch, and pairs from nearby bulletins share most of their price path. Nothing below
is a result. The numbers already reported in the README belong to the development
period and are exploratory.

## Periods

Periods are cut by **expiry date**, because a pair's outcome only exists once its
expiry settles.

| Period | Rule |
|---|---|
| `development` | `expiry <= 2026-12-31` |
| `holdout` | `expiry >= 2027-01-01` |

The development period is where the rules were written, so its numbers can only ever
be descriptive. The verdicts below are read off the holdout.

## Subsets

Pairs overlap: a bulletin scores every live expiry, and consecutive bulletins score
overlapping paths, so 97 pairs are nothing like 97 independent observations.

| Subset | Rule | Role |
|---|---|---|
| `rank_1` | `expiry_rank = 1` | **primary.** The next expiry from each bulletin, so at most one pair per trade date and the least overlap available from existing columns |
| `all_pairs` | every scored pair | secondary, reported beside it |

`rank_1` pairs still share a path across consecutive trade dates. The subset reduces
overlap; it does not remove it. No test below treats either subset as an independent
sample, which is why none of them reports a p-value.

## Which pairs count

A pair is scored at all only when the expiry date's own bulletin gives a forward for
the expiry's futures month (see README, Backtest). Unscored pairs never reach
`gold.backtest_outcomes` and are outside every test here.

Within a scored pair, a metric can still be unknown: a NULL level, or a NULL ATM vol
leaving `move_sd` NULL. Those pairs are **excluded from the numerator and the
denominator**, and counted in `n_excluded`. A missing level is never a miss. Every row
of `gold.backtest_preregistered` carries `n` and `n_excluded`, so each rate is
published with its denominator and the size of what it dropped.

For H3 the two gamma regimes are separate denominators, so a negative-gamma pair is
not an exclusion from the positive-gamma cell; it is simply in the other cell. A pair
with NULL `gex` has no known regime and is excluded from both, counted in both
`n_excluded` values.

## Minimum n for a verdict

A cell with fewer than **30** pairs gets its counts published and **no verdict**.
At n below 30, one pair moves a rate by more than 3.3 points, which is larger than the
differences H1 asks about at the 2 and 3 SD bands. This is a reporting floor, not a
pass mark; nothing about 30 makes a result at n = 31 trustworthy.

Where a verdict needs an interval, it is the 95% Wilson interval for a binomial
proportion, computed from the `n` and `hits` in the table. Wilson rather than the
normal approximation because the 3 SD rate sits near 1, where the normal interval runs
past it.

## H1 Band calibration

**Question.** Do the expiry settlements land inside the 1, 2 and 3 SD bands as often as
a lognormal band priced at the bulletin's own ATM vol says they should?

**Metric.** Share of pairs with `in_1sd` (then `in_2sd`, `in_3sd`) true.

**Baseline.** 68.3%, 95.4%, 99.7%. These come from the band construction itself, not
from this data: `options_math.levels.sd_bands` places the bands at 1, 2 and 3 standard
deviations of a lognormal around the forward, and a simulation test
(`test_calibrated_bands_hold_about_68_95_and_99_7_percent`) confirms the code scores a
correctly priced band at those shares.

**Pairs.** Every scored pair in the cell. Excluded: a pair whose band bound is NULL
(no ATM vol); reported in `n_excluded`.

**Ties.** The band test is inclusive at both bounds (`lo <= settle <= hi`). A
settlement exactly on a bound counts as inside.

**Support.** The nominal share falls inside the 95% Wilson interval of the holdout
`rank_1` rate: the band is calibrated for that horizon mix. **No support.** The nominal
share falls outside it. The direction is recorded either way, because a band that is
too narrow and one that is too wide fail differently: too narrow means the ATM vol
understates the real move, too wide means it overstates it.

Each of the three bands is judged separately. Agreement across all three is the only
thing that would be read as the band model being right rather than one band happening
to land.

## H2 Max pain vs. forward

**Question.** Is max pain closer to the expiry settlement than the forward is?

**Metric.** Share of pairs with `max_pain_closer` true, which the code defines as
`|settle - max_pain| < |settle - forward|`.

**Baseline.** 50%. The forward is the naive forecast, and with no information in max
pain there is no reason for it to land nearer rather than farther. 50% is the
coin-flip reference, not a pass mark.

**Pairs.** Every scored pair in the cell. Excluded: NULL `max_pain`.

**Ties.** A tie counts **for the forward**: `max_pain_closer` is false when the two
errors are equal, because max pain has to beat the naive forecast to be worth
anything. This matches `options_math.backtest.evaluate` as already written and
`test_max_pain_tie_counts_for_the_forward`.

**Support.** The holdout `rank_1` rate is above 50% and 50% falls outside its 95%
Wilson interval. **No support.** Anything else, including a rate above 50% whose
interval still contains it.

`avg_forward_error` and `avg_max_pain_error` in `gold.backtest_summary` stay as
context. They are not the registered metric: a mean distance is driven by a few large
moves, while the registered question is how often max pain wins.

## H3 Gamma regime

**Question.** Is the move smaller when dealer GEX at the forward is positive than when
it is negative?

**Metric.** Mean `|move_sd|` within each regime. `positive_gamma` is the sign of GEX at
the forward, not the forward's side of the gamma flip.

**Comparison.** The two regimes against each other, within the same cell. There is no
external baseline.

**Pairs.** Scored pairs with a known regime. Excluded from both regimes: NULL `gex`
(no regime) or NULL `move_sd` (no ATM vol).

**Ties.** `positive_gamma` is `gex > 0`, so GEX of exactly zero counts as the negative
regime. Exact zero does not occur with real open interest; the rule is fixed here so
it cannot be chosen later.

**Support.** Mean `|move_sd|` in the positive-gamma cell is lower than in the
negative-gamma cell, on the holdout `rank_1` subset, with both cells at n >= 30.
**No support.** Equal or higher.

No threshold on the size of the gap is registered, because nothing in the method
predicts one. A mean of absolute moves is sensitive to a single large day; the median
over the same pairs is a useful check and can be read straight off
`gold.backtest_outcomes`, but it is not the registered metric and cannot replace it
after the fact. The regime is also confounded with the horizon and with macro
releases, neither of which this test controls for; a gap in the predicted direction is
consistent with dampening, not evidence of it.

## H4 OI walls

**Question.** How often does the settlement land between the put wall and the call
wall?

**Metric.** Share of pairs with `inside_walls` true.

**Baseline.** None that can be justified. The walls are the largest open-interest
strikes inside 2 SD, so their width varies per expiry and no theoretical containment
share follows from the construction. Comparing them to a fixed share would be
inventing a number.

**Pairs.** Every scored pair in the cell. Excluded: NULL `put_wall` or NULL
`call_wall`.

**Ties.** Inclusive at both walls, like the bands.

**Reported, not judged.** H4 is **descriptive**: the holdout rate with its `n` and
`n_excluded`, beside the H1 `in_1sd` rate on the same cell as a rough width-matched
reference. The widths are not equal, so that comparison is directional at best and no
support / no support verdict is registered for H4. Turning H4 into a real test needs
the wall width in SD units per pair, which is not a column that exists today; adding it
would be a new registration.

## Rules for changing this file

1. These rules do not change after holdout data has been seen.
2. Any change starts a **new holdout from the date of the change**. Pairs whose expiry
   precedes the change become development data for the changed rule.
3. A new question is a new hypothesis with its own registration date, not an edit to an
   existing one.
4. Fixing a bug in the implementation is not a rule change, but the fix, its date and
   which published numbers it moved are recorded here.
5. Any number reported outside these rules is labelled exploratory.

## Limits that no split fixes

- The outcome is a modeled forward read from the expiry date's own option premiums, not
  a printed futures settlement. See README, Backtest.
- Settlement to settlement only. The bulletin has no intraday high or low, so an
  excursion outside a band that comes back by settlement is invisible to every test
  here.
- Pairs overlap. Even the `rank_1` subset is a run of consecutive days, so one regime
  can dominate a whole period.
- One market, one product. Nothing here generalizes past COMEX gold daily options.
- The holdout grows a few pairs per trade date. It will be months before any cell
  reaches an n where these verdicts mean much.
