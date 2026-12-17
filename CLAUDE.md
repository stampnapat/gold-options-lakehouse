# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A Databricks lakehouse for COMEX gold daily-expiry options. The only input is CME Daily Bulletin Section 64, downloaded **by hand** once per trade date and uploaded to a Unity Catalog volume. A file-arrival job then refreshes a Lakeflow Declarative Pipeline that runs bronze → silver → gold: strike rows, inferred put/call side and expiry, then SD bands, OI walls, max pain, GEX and a point-in-time backtest. Deployment uses Databricks Asset Bundles on Free Edition (serverless). README.md has the full method, data model and limits.

## Commands

```bash
uv venv --python 3.12 && uv pip install -e ".[dev]"
.venv/bin/pytest                                   # synthetic bulletins only, no workspace needed
.venv/bin/pytest tests/test_infer.py::test_name    # single test
.venv/bin/ruff check . && .venv/bin/ruff format --check .   # CI runs both; line length 100

databricks auth login --host https://dbc-abd11c35-2b32.cloud.databricks.com --profile DEFAULT
databricks bundle validate -t dev
databricks bundle deploy -t dev                    # builds the wheel with uv, deploys pipeline/job/dashboard
databricks bundle run gold_options -t dev          # refresh (Auto Loader only takes new files)
.venv/bin/python scripts/upload_bulletin.py ~/Downloads/Section64_*.pdf
```

CI (`.github/workflows/ci.yml`) runs ruff and pytest on every push and PR. A push to `main` then validates the bundle and **deploys it to dev** with the `DATABRICKS_HOST` and `DATABRICKS_TOKEN` secrets, so merging to main changes the live workspace.

## Architecture

- **`src/cme_bulletin/`** is pure Python and shipped as a wheel.
  - `section64.py` parses the PDF with pdfplumber.
  - `calendar.py` holds the CME expiry rules and a hand-kept holiday list.
  - `infer.py` uses Black-76 to recover side and expiry for the Monday–Thursday weeklies, which the bulletin prints without either.
  - `macro_events.py` holds hand-kept FOMC, CPI, NFP and PCE dates.
- **`src/options_math/`** is pure Python: `black76`, `levels` (bands, walls, max pain, GEX, gamma flip) and `backtest.evaluate`.
- **`src/gold_options/frames.py`** holds the pandas functions that the pipeline runs with `applyInPandas`, each next to its output schema string. They live in the package so they can be tested without Spark.
- **`src/pipeline/`** holds the Lakeflow source files (`bronze.py`, `silver.py`, `gold.py`). They read `spark.conf` at import time, so tests cannot import them. Keep logic out of them.
  - Bronze is streaming: Auto Loader `binaryFile` reads the PDFs, then `mapInPandas` parses them.
  - Silver and gold are materialized views.
  - Silver keeps one bulletin per trade date: FINAL beats PRELIMINARY, then the higher bulletin number. The rule is `gold_options.rules.best_bulletin_files`, tested on local Spark by CI's `spark` job (`pip install -e ".[dev,spark]"`, Java 17+).
- The bundle (`databricks.yml`, `resources/*.yml`) builds the wheel (`artifacts`) and installs it in the serverless pipeline environment. Every target has its own catalog (`gold_options_dev`, `gold_options_prod`). The catalog must be created by hand; bundles only manage schemas and the volume. Dashboard queries name `schema.table` only, and `dataset_catalog` supplies the catalog.

## Rules that are easy to break

- **Never commit CME data.** That means no PDF and nothing parsed from one (`*.pdf` and `data/` are gitignored). Never fetch bulletins with a script, because CME's terms forbid scraping. Tests use synthetic bulletins generated from Black-76.
- **Parsing happens in bronze streaming tables.** Each file is parsed once, so a parser change does not reach old bulletins until the three bronze parsed tables are fully refreshed and a normal update follows (a run that names tables updates only those). `parser_version` on bronze rows shows which code parsed them. The README has the commands.
- **Point in time.** Backtest levels come only from bulletins dated before the expiry. The outcome is the futures settlement read from the bulletin of the expiry date itself.
- **Hand-kept lists fail loudly instead of guessing.**
  - `calendar.require_covered` makes inference refuse a bulletin whose next 70 days run past `CME_HOLIDAYS`.
  - A window past `macro_events.COVERED_UNTIL` gives NULL macro columns, never 0.
  - Extend both lists yearly. A CI test fails a quarter ahead as a reminder.
- **Freshness.** `gold_options.freshness` (unit tested) decides which bulletin should be loaded. The scheduled job `gold_options_freshness` runs `src/checks/freshness.py` on serverless with the wheel and appends a status row to `ops.bulletin_freshness`. The SQL alert in `resources/alerts.yml` reads it and sends the email. A failed serverless task's email only says "Workload failed, see run output" (true for Python, SQL and notebook tasks alike), so a message meant for a person must go through an alert. The task keeps serverless auto optimization (one retry on failure): it fails only on a real error, and a retry can get past a transient one before the alert reads the row.
- **Bump `version` in `pyproject.toml` on every `src/` change.** Serverless installs the wheel by file name; an unchanged name can keep the old code.
- **A change to inference or levels needs a full refresh** of `silver.option_series` and the gold views on dev (pipelines API `full_refresh_selection`); a normal update may not recompute existing rows with the new code.
- **Merging to main deploys, and deploy deletes what main doesn't define.** A resource deployed to dev from a branch and not yet on main (an alert, a schema) is removed by the next main deploy. Run `databricks bundle plan -t dev` before merging when a branch was deployed.
- **Local Databricks CLI must be at least CI's version** (`databricks/setup-cli` in `ci.yml`). An older CLI can't read the bundle state CI wrote, and `bundle plan` / `run` / `deploy` fail.
- **The CI token needs the `alerts` scope** (and the bundle's other APIs). Keep it when rotating `DATABRICKS_TOKEN`, or the deploy fails with 403.
- **Conventions.** Vol is annualized on business days / 252. SD bands are lognormal around the forward. GEX assumes dealers are long calls and short puts. Expectations in the pipeline are warn-level; the job task `check_parse_quality` (`src/checks/parse_quality.sql`) is the hard gate on parser quality. It also fails on a recently ingested PDF with no printed delta (inference needs delta) and on duplicate series in silver.

## Working style

- Explain in Thai to the user; technical terms may stay in English. Code, commits and repo docs are in English.
- When reviewing, ground findings in the user's coursework through the `de-course-principles` skill, and cite the principle. This repo is public: name principles only, never courses or universities.
- Never merge PRs unless the user asks.
