# Gold Options Lakehouse

A Databricks lakehouse for **COMEX gold daily-expiry options** (the weekly
Monday–Thursday and Friday contracts). It turns the CME Daily Bulletin into
strike-level tables, then computes the levels an options-flow trader watches:
SD bands, open-interest walls, max pain and gamma exposure, and backtests how
often price actually respects them.

> Status: running on Databricks Free Edition (dev) since Nov 2026, with 16 bulletins
> loaded (9 Nov to 15 Dec 2026; 25 Nov has no levels, see step 4 of the daily routine). Bulletins
> are added by hand each trade day.

[docs/design-review.md](docs/design-review.md) walks through the failures a review found
that would have left every refresh green, and how each fix was verified.

## Data source and licensing

The only input is **CME Group Daily Bulletin, Section 64 (Metals Option Products)**,
downloaded by hand from <https://www.cmegroup.com/market-data/daily-bulletin.html>
once per trade date. CME's website terms forbid automated scraping, so this project
never fetches it with a script.

Bulletin data belongs to CME Group. **No bulletin PDF or parsed data set is committed
to this repository** (`*.pdf` and `data/` are git-ignored); it lives only in the
author's Databricks workspace. Tests use synthetic bulletins generated from Black-76.
The README quotes a few aggregate figures used to validate the pipeline.

## Stack

Databricks Free Edition (serverless), Unity Catalog, Lakeflow Declarative Pipelines,
Databricks Asset Bundles, Python with `pdfplumber`, pytest, GitHub Actions.

## Setup

1. Log in: `databricks auth login --host https://dbc-abd11c35-2b32.cloud.databricks.com`
2. Create the catalog `gold_options_dev` once in the UI (**Catalog → + → Create a
   catalog**, storage: *Default Storage*). Bundles manage schemas, not catalogs, and on
   Free Edition the API cannot create a catalog on Default Storage.
3. Create a local environment: `uv venv --python 3.12 && uv pip install -e ".[dev]"`
4. Deploy schemas, the landing volume and the pipeline: `databricks bundle deploy -t dev`
5. Run the freshness check once, so `ops.bulletin_freshness` exists before the alert's
   first evaluation (the job creates the table; until then the alert errors):
   `databricks bundle run gold_options_freshness -t dev`

## Daily routine

1. Download *Metals Option Products - PG 64* from the Daily Bulletin page (the page
   keeps only the previous trade date, so a missed day is lost).
2. Upload it; the file is renamed from its own header to
   `<trade_date>_<FINAL|PRELIMINARY>_<bulletin number>.pdf`, so a corrected FINAL gets
   its own file and silver keeps the higher number:
   `.venv/bin/python scripts/upload_bulletin.py ~/Downloads/Section64_*.pdf`
   (`--profile` picks the CLI profile, default `DEFAULT`; `--force` uploads a corrected
   bulletin next to a file named before numbers were added)
3. Nothing else: the job `gold_options_refresh_dev` has a **file-arrival trigger** on
   the landing folder and refreshes the pipeline within about a minute of the upload.
   Auto Loader ingests only files it has not seen before, so a manual
   `databricks bundle run gold_options -t dev` is always safe too.
4. The job then runs `src/checks/parse_quality.sql`, which fails the job (and sends
   the failure email) if a bulletin TOTAL differs from the rows parsed under it, a
   gold line was rejected, a PDF produced no rows at all, a PDF ingested in the last
   two days has no printed delta, or silver holds two rows for the same series.
   CME printed one bulletin without deltas (25 Nov 2026, PRELIMINARY): with no delta
   the weekly sides, expiries and the forward can't be read, so that date has no
   levels. The FINAL usually has them, and CME keeps only the latest bulletin online,
   so the window is two days: long enough to download the FINAL, short enough that a
   lost date doesn't fail every later run. The email only says the
   run failed; which check fired, with counts and what to do, is in the
   `check_parse_quality` task's run output. The pipeline's own
   expectations only warn, so this is what turns a dropped or misread row into an
   alert (a misread strike or premium still adds up, so the tests guard those).
5. A missed upload is caught too. The job `gold_options_freshness_dev` runs every day
   at 10:00 New York time and appends a row to `ops.bulletin_freshness`. At 10:30 the
   SQL alert `gold_options_bulletin_freshness_dev` emails you when the previous CME
   business day's bulletin isn't loaded. The email names the bulletin that can still be
   downloaded that day and how many earlier ones are already gone. It repeats daily
   until the upload, then sends one "OK". It also fires, with the last result, on a day
   the check did not run. Once `CME_HOLIDAYS` no longer covers yesterday, the email asks
   for next year's holidays instead of guessing which days had a bulletin.

## Dashboard

`dashboards/next_expiry.lvdash.json` is a Databricks AI/BI dashboard deployed by the
bundle (`resources/dashboard.yml`): headline levels for the next expiry, open
interest and volume by strike (calls blue, puts orange, within 3 SD), levels for
the next ten expiries, the ATM vol term structure, the next-expiry levels over
time, and the backtest: how often the expiry settlement landed inside the 1 / 2 / 3
SD band against the share a calibrated band would hold (68.3 / 95.4 / 99.7%), and
each scored pair's move in SD units. A table of the OI zones within 3 SD of the
forward ranks them by open interest and separately by change in open interest, because
the largest zone and the fastest growing one are different questions and a single strike
is too noisy to answer either. The hit-rate table shows *n*, the number of
pairs scored; pairs from bulletins a few days apart share most of their path to
expiry, so they are not independent, and a small *n* says little about calibration. Queries reference `schema.table` only; `dataset_catalog` points them at the
target's catalog.

The history chart joins bulletin dates with straight lines, so a missed download
(no bulletin for 10-12 Nov 2026) looks like a smooth move; read it with the
bulletin dates on the axis.

The Free Edition SQL warehouse stops after 10 idle minutes. Widgets that load while
it is still starting fail with *"The request could not be processed by the
warehouse"*, and that failure is cached; press refresh once the warehouse is up
(or re-publish with `databricks lakeview publish <id> --warehouse-id <id>`).

## CI/CD

`.github/workflows/ci.yml`: every push and pull request runs ruff and pytest; a push
to `main` then validates and deploys the bundle (`dev` target) with the
`DATABRICKS_HOST` and `DATABRICKS_TOKEN` repository secrets.

## Pipeline

```mermaid
flowchart LR
    U["Section 64 PDF<br/>downloaded by hand"] -->|upload_bulletin.py| V["UC volume<br/>bronze/landing"]
    V -->|file-arrival trigger| B

    subgraph PL["Lakeflow pipeline (serverless), run by job gold_options_refresh"]
        B["bronze<br/>Auto Loader + parser<br/>streaming, parser_version"] --> S["silver<br/>side and expiry<br/>inferred with Black-76"]
        S --> G["gold<br/>levels, backtest,<br/>macro events"]
    end

    B -.->|after each refresh| C["check_parse_quality<br/>fails the job and emails<br/>on a parser miss"]
    G --> D["AI/BI dashboard<br/>next expiry"]
```

| Table | What it holds |
|---|---|
| `bronze.bulletin_files` | one row per PDF (Auto Loader, `binaryFile`) |
| `bronze.option_rows` | gold option strike rows exactly as printed, with the `parser_version` that read them |
| `bronze.block_totals` | bulletin TOTAL lines vs. the sum of parsed rows (must be equal: the job's `check_parse_quality` fails otherwise) |
| `bronze.parse_rejects` | gold lines the parser could not read (must stay empty: same check) |
| `silver.option_series` | one row per series (side, expiry, strike) per trade date, FINAL bulletin preferred |
| `gold.strike_profile` | calls and puts side by side per strike for every live expiry |
| `gold.expiry_levels` | per trade date and expiry: forward, ATM vol, 1-3 SD bands, put/call walls inside 2 SD, max pain, GEX, gamma flip; `expiry_rank = 1` is the next day's daily option |
| `gold.oi_zones` | open interest and its daily change bucketed into 25 USD/oz zones per trade date and expiry, with each zone's share of the expiry's OI, its rank by OI and by change in OI, and its distance to the forward |
| `gold.backtest_outcomes` | levels from a bulletin before expiry vs. the futures settlement on the expiry date (point in time) |
| `gold.backtest_summary` | hit rates by days to expiry: inside 1/2/3 SD, inside the walls, max pain vs. forward, move size by gamma regime and with / without a macro release |
| `gold.backtest_preregistered` | the pre-registered hypotheses scored per period (development / holdout) and subset (`rank_1` / `all_pairs`): n, hits or mean, the rate and how many pairs were excluded |
| `gold.macro_events` | FOMC, CPI, jobs report and PCE release dates and the first settlement each one reaches |

### Backtest

Each set of levels is scored against the futures price on the expiry date, taken from
the bulletin **of the expiry date itself**; the levels only ever come from an earlier
bulletin, so nothing from the future leaks in. Section 64 prints option settlements,
not the futures settlement, so that price is the forward implied by the expiry date's
own monthly options (the same median used for the forward curve). It is a modeled
value from that day's option premiums, not a printed settlement. Results are split by
days to expiry. A simulation test checks that a correctly priced band scores 68.3% / 95.4% / 99.7%.

![Backtest widgets on the dev dashboard: band hit rates and each pair's move in SD units](docs/img/backtest.png)

As of the 15 Dec 2026 bulletin, 97 pairs were scored. Settlements landed inside the
1 SD band more often than a calibrated band would hold (73.2% vs 68.3%) and outside
the 2 and 3 SD bands more often (88.7% vs 95.4%, 95.9% vs 99.7%). The pairs cover one
month, and the bars show why that is thin evidence: pairs from nearby bulletins share
most of their path, so the November sell-off shows up as one run of negative moves.

**Pre-registered tests.** The four questions (band calibration, max pain vs. forward,
move size by gamma regime, containment between the OI walls) were frozen on 18 Dec
2026, before any 2027 data existed: the metric, the denominator, the tie rules and what
would count as support are written down in [docs/pre-registered-tests.md](docs/pre-registered-tests.md).
Pairs split by expiry date into development (`expiry <= 2026-12-31`, where the rules
were written) and holdout (`expiry >= 2027-01-01`, where they are read), and the
primary subset is `expiry_rank = 1` because pairs from nearby bulletins overlap.
`gold.backtest_preregistered` publishes the counts per hypothesis, period and subset,
with the denominator and the number of pairs excluded for a NULL metric beside every
rate. The numbers in the paragraph above are development-period and exploratory.

A pair is scored only when the expiry date's bulletin gives a forward for the
expiry's futures month. On the day a monthly option expires, that month's options
settle at intrinsic and Black-76 can't read a forward from them; the in-the-money
ones give the futures settlement exactly instead (strike + premium for a call,
strike - premium for a put), so pairs expiring that day are scored too, against
the median of those. The outcome comes from `silver.option_series`, which keeps the
expiring options, rather than from `expiry_levels`, which holds live expiries only.
A bulletin that doesn't list the expiring options leaves those pairs unscored. Check
coverage before reading a hit rate as covering every expiry:

    SELECT l.expiry, count(*) AS pairs, count(o.expiry) AS scored
    FROM gold.expiry_levels l
    JOIN (SELECT DISTINCT trade_date FROM gold.expiry_levels) d ON d.trade_date = l.expiry
    LEFT JOIN gold.backtest_outcomes o USING (trade_date, expiry)
    GROUP BY 1 ORDER BY 1;

**Macro releases.** Each pair also lists the US releases priced into a
settlement between the levels and the expiry (`macro_events`, `macro_event_count`),
so a big move can be checked against the news. COMEX gold settles at 13:30 ET:
CPI, the jobs report and PCE (08:30 ET) reach that day's settlement, the FOMC
statement (14:00 ET) reaches the next business day's. Dates are copied by hand
from the Fed, BLS and BEA schedules into `src/cme_bulletin/macro_events.py`
(covered through June 2027). A pair whose expiry is past that date gets NULL
macro columns, not 0, so it can't inflate the "no release" side; the summary counts
those pairs in `n_macro_unknown`. With a few weeks of data there are only a handful
of pairs with a release, so the with / without split is a structure to fill,
not a finding yet.

Limits: the bulletin has settlements only, so the questions are close-to-close.
The playbook's intraday setups (price outside 1 SD during the session, intraday
volume pillars) need intraday data and are out of scope. Results need at least a
month of uninterrupted bulletins before they mean anything.

Levels are computed by `src/options_math/levels.py` (pure Python, unit tested).
Vols are annualized on business days / 252; SD bands are lognormal around the
forward. Black-76 is used undiscounted (the bulletin gives no rate). That is well
under a tick for a weekly, but a forward read off a monthly option two to three
months out is biased by about r·T·F/2, a few points, in opposite directions for calls
and puts; the median over both sides mostly cancels it when they are balanced. GEX assumes dealers are long calls and short puts (the common public
convention), so it shows positioning, not a known dealer book.

**After changing the parser** (`section64.py`), re-parse every bulletin. The bronze
parsed tables are streaming tables: each PDF is parsed once, when it first arrives,
so new parser code only reaches new files. Every bronze row carries
`parser_version`, a fingerprint of `section64.py`; more than one value means some
bulletins are still parsed by old code:

    SELECT parser_version, count(DISTINCT source_file) FROM bronze.option_rows GROUP BY 1;

Fully refresh the three parsed tables, which re-reads the stored PDFs from
`bronze.bulletin_files` (that table needs no refresh), then run a normal update:
a run that names tables updates only those, so the views downstream recompute in
the second run.

    databricks bundle run gold_options -t dev --full-refresh \
      gold_options_dev.bronze.option_rows,gold_options_dev.bronze.block_totals,gold_options_dev.bronze.parse_rejects
    databricks bundle run gold_options -t dev

**After changing inference or level code only**, recompute the views; a
materialized view whose source tables did not change is otherwise left as it was:

    databricks bundle run gold_options -t dev --full-refresh \
      gold_options_dev.silver.option_series,gold_options_dev.gold.strike_profile,gold_options_dev.gold.expiry_levels,\
      gold_options_dev.gold.oi_zones,gold_options_dev.gold.backtest_outcomes,gold_options_dev.gold.backtest_summary,gold_options_dev.gold.backtest_preregistered

### Inferring side and expiry

The bulletin prints the Monday-Thursday weekly options under one header per
month with no put/call or expiry column: one strike can have six rows (three
expiries times two sides). `src/cme_bulletin/infer.py` recovers them with
Black-76:

1. The monthly options print their side, so each near-the-money row gives the
   futures price; the median per futures month is the forward curve.
2. The expiry calendar (`calendar.py`, checked against the bulletin's own expiry
   table) lists the block's candidate expiries and the futures each one is on.
3. Each row is scored under every (side, expiry): with the forward fixed, the
   premium gives a volatility, the model delta must match the printed delta, and
   the volatility must sit near the monthly smile. Each (side, expiry) is used once
   per strike, and the rows of a strike are assigned together: as many as possible,
   then the lowest total score (`infer.assign`), rather than best score first, which
   could leave a row without the one fit it had.

Check against an independent source: for the Wednesday 2026-11-11 expiry, open
interest summed over strikes 3900-4185 comes out at **653 calls / 1,157 puts**,
exactly what a third-party CME open-interest monitor showed for that contract. On
synthetic bulletins generated from Black-76 and shuffled, the tests recover every
row. Far-out-of-the-money rows quoted at the minimum tick with no delta get a side
(from the strike) but no expiry, and are flagged `inference_method = 'moneyness'`.

The parser (`src/cme_bulletin`) is built into a wheel by the bundle and installed in
the serverless pipeline environment, so Spark workers can import it.
