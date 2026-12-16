# Design review: failures that would have stayed green

This lakehouse turns the CME Daily Bulletin's gold options section into levels an
options trader watches. A Lakeflow pipeline on Databricks parses each hand-uploaded PDF
(bronze), infers each weekly option's side and expiry with Black-76 (silver), and
computes SD bands, open-interest walls, max pain, GEX and a point-in-time backtest
(gold). See the [README](../README.md) for the full method.

A review looked for one kind of problem in particular: cases where results go wrong
while every refresh still succeeds. It found four. As far as the four bulletins loaded
so far show, none of the four had been triggered yet: one would start in July 2027,
one in 2028, and two the first time the parser missed something or was changed. Three smaller fixes made the pipeline easier to test
and safer to deploy. [How the fixes were verified](#how-the-fixes-were-verified) is at
the end.

| Issue | Impact if left | Fix |
|---|---|---|
| Holiday list ends in 2027 | From 2028, holidays count as business days: wrong expiries and SD bands | Inference refuses a bulletin the list doesn't cover |
| Macro list ends June 2027 | Later pairs count as "no release" and skew the comparison | Uncovered windows are NULL, not 0 |
| Parser changes skip old bulletins | Old and new parses mix with nothing to show it | `parser_version` on every bronze row; correct re-parse steps |
| Parser quality only warned | A dropped or misread row flows into walls and max pain, and no email is sent | A job task fails when rows don't add up to the bulletin's totals |
| Pandas code untested | Schema drift found only by a failed run on Databricks | Code moved into the package, with tests |
| CI used `setup-cli@main` | Unpinned code ran next to the deploy token | Pinned to a release tag |
| Personal address in the bundle | Visible in a public repo | Resolved from the deploying user |

## Hand-kept lists that expire quietly

Two inputs can't be derived from the bulletin and are typed in by hand: CME holidays
and US macro release dates. Both are correct today and both have an end date. The
problem was what the code did after that date: it carried on as if the list were
complete.

### The holiday list ran out at the end of 2027

`is_business_day` treats every weekday not in `CME_HOLIDAYS` as a business day, and
that list ends in 2027. From 2028 a holiday would count as a trading day. That moves
the candidate expiries the weekly inference scores against. It also moves the monthly
expiry rule (fourth-last business day), and changes the business-day count behind
every SD band (`days / 252`). Every refresh would still succeed.

The guard looks at the near term of each bulletin, not at every date it handles. The
bulletin also lists monthly contracts years ahead. Failing on those would break the pipeline today, and a missed
holiday there moves an expiry years out by a day. What must be exact are the near-term
weekly and monthly expiries: the weekly blocks reach about five weeks ahead and the
next monthly expiry about two months, hence 70 days. `infer()` now refuses a bulletin
whose next 70 days run past the list. The end of the list is derived from it (31
December of its last year), so extending the list moves the guard too:

```python
def require_covered(trade_date: date) -> None:
    horizon = trade_date + timedelta(days=NEAR_TERM_DAYS)  # 70
    if horizon > HOLIDAYS_COVERED_THROUGH:
        raise CalendarNotCovered(f"... add next year's CME holidays ...")
```

A failed silver refresh fails the job, and the job sends an email. The email says only
that the run failed (serverless failure emails carry no error text); the
`CalendarNotCovered` message naming the list to extend is in the pipeline update's
event log. That email arrives around late October 2027, two months before the first wrong number would. The raise fails the whole silver view, so gold doesn't refresh
either. This is a deliberate hard stop: nothing refreshes until the list is extended, because a
stale day is better than a wrong one. A CI test fails a quarter before the list ends,
as an earlier reminder.

### Missing macro data counted as "no release"

The backtest tags each (bulletin, expiry) pair with the macro releases priced into the
expiry settlement. It then compares move sizes with and without a release. The list
has a `COVERED_UNTIL` date, but `events_in_window` didn't use it: a window after June
2027 returned an empty list, and that pair counted as "no release". Over time the "no
release" side would fill with pairs whose real status is unknown.

Missing is not zero. A window that ends past the list, even if it starts inside it,
now returns `None`, the pair's
macro columns are NULL, both summary buckets leave it out, and `backtest_summary`
counts such pairs in `n_macro_unknown`.

## A parser you couldn't see failing

The pipeline trusts one component more than any other: the PDF parser. Every level
downstream depends on it reading each strike line. Two gaps meant its mistakes, and
its changes, would go unnoticed.

### Parser changes never reached old bulletins

Parsing happens in bronze streaming tables, which process each file once, when it
arrives. A parser fix therefore applies only to bulletins uploaded after it. The
README's "after changing parser or inference code" command fully refreshed silver and
gold, which re-ran inference on the same old parse. Nothing showed which code had
parsed which bulletin.

Every bronze row now carries `parser_version`: the first 12 hex characters of the
SHA-256 of `section64.py`. A package version would have been the obvious choice. The
local editable install, though, reported 0.1.0 while `pyproject.toml` said 0.5.0, and a
version changes only when someone remembers to bump it. A content hash changes whenever the
parser file does. A comment-only edit triggers an unneeded re-parse, which is harmless.
It doesn't cover the PDF library, which is pinned to an exact version in
`pyproject.toml` instead. Stale rows are then easy to find:

```sql
SELECT parser_version, count(DISTINCT source_file) FROM bronze.option_rows GROUP BY 1;
```

Writing the new re-parse steps turned up one more surprise. A run that names tables
with `--full-refresh` updates only those tables, so silver and gold did not recompute
in the same run. The README now gives two commands: fully refresh the three parsed
tables (`bronze.option_rows`, `bronze.block_totals`, `bronze.parse_rejects`), which
re-reads the stored PDFs, then run a normal update. This relies on the PDFs staying in the landing volume:
nothing deletes them, and CME can't supply them again.

### Parser quality was checked, but only as a warning

The parser already measured its own accuracy. `bronze.block_totals` compares each
bulletin TOTAL line with the sum of the rows parsed under it, and
`bronze.parse_rejects` collects lines it could not read. But the expectation on the
totals only warned, and the rejects table had no check at all. The job emails only on
failure, so a misread strike would have flowed into the walls and max pain unnoticed.

A second job task, `check_parse_quality`, now runs after every refresh. It fails, and
the failure emails, in any of three cases:

- **A TOTAL disagrees with its rows.**
- **A line was rejected.**
- **A PDF produced no rows at all.** This catches a new bulletin layout, which would
  pass the other two checks with nothing to compare.

The email itself says only that the run failed. The counts and the next step, which
`raise_error` formats, are in the task's run output, one click from the email.

The totals cover open interest, so the check catches dropped rows, duplicated rows and
misread OI. A strike, premium or delta read wrongly would still add up, so it is not
caught here; the synthetic-bulletin tests are the guard for those fields.

The check covers all history, so a bad bulletin keeps failing the job until the parser
is fixed and the bulletins are re-parsed. A separate task, rather than `expect_or_fail`
in the pipeline, keeps the data flowing: the bad bulletin stays visible in bronze for
debugging, and the failed run is the alert. The cost is that its levels do reach gold
and the dashboard before anyone acts on the email. For a dashboard read once a day,
that was preferred to a pipeline that stops on the first bad line.

## Making it testable and safer to deploy

### The pandas code ran only on Databricks

Silver and gold do their work in three `applyInPandas` functions, each paired with a
schema string. They lived in `src/pipeline/`, which reads `spark.conf` at import time,
so no test could load them. Spark compares a function's output with its schema only at
run time, so adding a column to one and not the other would only show up as a failed
update in the workspace.

The functions moved unchanged into `gold_options.frames`, which ships in the wheel. Six
tests run them on pandas frames shaped like Spark's. They check that the output columns
match each schema string and that NaN reaches the pure-Python code as `None`. They also
check that the weekly side and expiry come back from a shuffled bulletin, and that
uncovered macro windows stay NULL.

### Deploy hygiene

The CI deploy job, which holds the Databricks token, installed `databricks/setup-cli@main`.
That ran whatever was on that branch at deploy time. It now uses the `v1.30.0` release
tag, as `setup-uv` already used its own release tag. A commit SHA would be stricter
still. The bundle also named the author's email address as the
failure-email recipient and in the prod `root_path`. Both now use
`${workspace.current_user.userName}`, which resolves to whoever deploys. `bundle
validate` showed the same account as before for both targets, and the jobs CI deployed
run as that account, so CI's token resolves the same way. Prod has never been deployed.

## How the fixes were verified

Every new test was run against the old code first and failed there, where the old code
could run it. For the pipeline changes, a baseline came first: the dev pipeline ran on
the code in `main`. Row counts and order-independent fingerprints of `option_series`,
`expiry_levels` and `backtest_outcomes` were saved. A fingerprint is the sum of `xxhash64` over each row's key
and rounded result columns. Then the branch was deployed and re-parsed from the stored
PDFs. The counts and fingerprints came out identical. For the four bulletins loaded,
the refactor and the new bronze column therefore changed no results, to the rounding
the fingerprint uses. This shows the change was safe, not that the numbers are right;
that is what the tests and the bulletin totals are for. The NULL macro
path can't occur in this data yet; unit tests cover it.

The new quality check was run against the real data, where it passed: 0 mismatched
totals, 0 rejects and 0 empty files across 4 bulletins. It was then run with one
injected mismatch, where it failed with its message. The deployed job ran both tasks
green.

## Future work

- **Missed uploads** (done since). The check catches a bad bulletin, not a missing
  one, and the CME page keeps only the latest bulletin, so each missed day is lost for
  good. A scheduled job, `gold_options_freshness`, now records each morning whether the
  expected bulletin is loaded, and a SQL alert emails the message while that bulletin
  can still be downloaded. The first version failed the job instead, but on serverless
  a failed task's email reads only "Workload failed, see run output", so the useful
  part never reached the inbox. Its first run reported the gap since 20 November: 11
  trade dates, 10 already gone.
- **Prod.** The `prod` target is defined but has never been deployed. Promoting to it
  from a tagged release would separate the environment the bulletins go to from the one
  CI deploys on every merge.
