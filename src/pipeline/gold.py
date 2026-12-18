"""GOLD: per-strike profile and per-expiry levels for every live expiry.

`expiry_rank = 1` is the next expiry after the bulletin's trade date: for a Monday
bulletin that is Tuesday's daily option, the contract traded "today" on Tuesday.
"""

from pyspark import pipelines as dp
from pyspark.sql import Window
from pyspark.sql import functions as F

from cme_bulletin.macro_events import EVENTS
from gold_options.frames import (
    LEVELS_SCHEMA,
    OUTCOME_SCHEMA,
    PREREGISTERED_SCHEMA,
    ZONES_SCHEMA,
    levels_frame,
    outcomes_frame,
    preregistered_frame,
    zones_frame,
)

CATALOG = spark.conf.get("catalog")  # noqa: F821


def _side(col: str, side: str):
    return F.max(F.when(F.col("side") == side, F.col(col)))


@dp.materialized_view(
    name=f"{CATALOG}.gold.strike_profile",
    comment="Calls and puts side by side per strike, for every live expiry",
    cluster_by=["trade_date", "expiry"],
)
def strike_profile():
    series = spark.read.table(f"{CATALOG}.silver.option_series").where(  # noqa: F821
        "expiry > trade_date AND side IS NOT NULL"
    )
    by_strike = series.groupBy("trade_date", "expiry", "strike").agg(
        # "OG3 PUT" / "OG3 CALL" -> "OG3": this row covers both sides.
        F.first(F.regexp_replace("product_code", " (PUT|CALL)$", "")).alias("product_code"),
        F.first("underlying", ignorenulls=True).alias("underlying"),
        F.first("forward", ignorenulls=True).alias("forward"),
        F.coalesce(_side("open_interest", "C"), F.lit(0)).alias("call_oi"),
        F.coalesce(_side("open_interest", "P"), F.lit(0)).alias("put_oi"),
        _side("oi_chg", "C").alias("call_oi_chg"),
        _side("oi_chg", "P").alias("put_oi_chg"),
        _side("volume", "C").alias("call_volume"),
        _side("volume", "P").alias("put_volume"),
        _side("settle", "C").alias("call_settle"),
        _side("settle", "P").alias("put_settle"),
        _side("implied_vol", "C").alias("call_iv"),
        _side("implied_vol", "P").alias("put_iv"),
    )
    rank = Window.partitionBy("trade_date").orderBy("expiry")
    return by_strike.withColumn("expiry_rank", F.dense_rank().over(rank))


@dp.materialized_view(
    name=f"{CATALOG}.gold.expiry_levels",
    comment="SD bands, OI walls, max pain and gamma levels per trade date and expiry",
    cluster_by=["trade_date"],
)
@dp.expect_all(
    {
        "forward_known": "forward IS NOT NULL",
        "bands_ordered": "sd1_low IS NULL OR (sd1_low < forward AND forward < sd1_high)",
    }
)
def expiry_levels_view():
    return (
        spark.read.table(f"{CATALOG}.gold.strike_profile")  # noqa: F821
        .groupBy("trade_date", "expiry")
        .applyInPandas(levels_frame, LEVELS_SCHEMA)
    )


@dp.materialized_view(
    name=f"{CATALOG}.gold.oi_zones",
    comment=(
        "Open interest and its daily change, bucketed into 25 USD/oz zones per expiry. "
        "Separates where OI sits (rank_by_oi) from where it grows (rank_by_oi_chg)."
    ),
    cluster_by=["trade_date", "expiry"],
)
def oi_zones_view():
    forwards = spark.read.table(f"{CATALOG}.gold.expiry_levels").select(  # noqa: F821
        "trade_date", "expiry", "forward"
    )
    return (
        spark.read.table(f"{CATALOG}.gold.strike_profile")  # noqa: F821
        .drop("forward")
        .join(forwards, ["trade_date", "expiry"], "left")
        .groupBy("trade_date", "expiry")
        .applyInPandas(zones_frame, ZONES_SCHEMA)
    )


@dp.materialized_view(
    name=f"{CATALOG}.gold.backtest_outcomes",
    comment=(
        "Levels from a bulletin before expiry vs. the futures settlement read from the "
        "expiry date's own bulletin (point in time). Only expiries with that bulletin."
    ),
    cluster_by=["expiry"],
)
def backtest_outcomes():
    levels = spark.read.table(f"{CATALOG}.gold.expiry_levels")  # noqa: F821
    # Settlement of each futures month on each bulletin date: the forward curve
    # read off that day's monthly options. From silver, not expiry_levels: levels
    # hold live expiries only, so on a monthly expiry day the expiring month has no
    # row there, while silver keeps the expiring options and their forward.
    # max, not first: the forward is one value per futures month and day, and first()
    # without an order may pick a NULL row.
    series = spark.read.table(f"{CATALOG}.silver.option_series")  # noqa: F821
    settles = (
        series.where("forward IS NOT NULL AND underlying IS NOT NULL")
        .groupBy("trade_date", "underlying")
        .agg(F.max("forward").alias("settle"))
    )
    joined = levels.alias("l").join(
        settles.alias("s"),
        (F.col("s.trade_date") == F.col("l.expiry"))
        & (F.col("s.underlying") == F.col("l.underlying")),
    )
    return (
        joined.select("l.*", "s.settle")
        .where("l.forward IS NOT NULL")
        .groupBy("trade_date")
        .applyInPandas(outcomes_frame, OUTCOME_SCHEMA)
    )


@dp.materialized_view(
    name=f"{CATALOG}.gold.backtest_summary",
    comment=(
        "Hit rates by days to expiry. A calibrated band holds ~68.3% (1 SD), ~95.4% (2 SD) "
        "and ~99.7% (3 SD)."
    ),
)
def backtest_summary():
    horizon = (
        F.when(F.col("business_days_to_expiry") == 1, "1 day")
        .when(F.col("business_days_to_expiry") <= 3, "2-3 days")
        .when(F.col("business_days_to_expiry") <= 5, "4-5 days")
        .otherwise("6+ days")
    )

    def pct(col):
        return F.round(100 * F.avg(F.col(col).cast("double")), 1)

    return (
        spark.read.table(f"{CATALOG}.gold.backtest_outcomes")  # noqa: F821
        .withColumn("horizon", horizon)
        .groupBy("horizon")
        .agg(
            F.count("*").alias("n"),
            pct("in_1sd").alias("pct_in_1sd"),
            pct("in_2sd").alias("pct_in_2sd"),
            pct("in_3sd").alias("pct_in_3sd"),
            pct("inside_walls").alias("pct_inside_walls"),
            pct("max_pain_closer").alias("pct_max_pain_closer_than_forward"),
            F.round(F.avg("forward_error"), 1).alias("avg_forward_error"),
            F.round(F.avg("max_pain_error"), 1).alias("avg_max_pain_error"),
            F.round(F.avg(F.when(F.col("positive_gamma"), F.abs("move_sd"))), 2).alias(
                "avg_abs_move_sd_positive_gamma"
            ),
            F.round(F.avg(F.when(~F.col("positive_gamma"), F.abs("move_sd"))), 2).alias(
                "avg_abs_move_sd_negative_gamma"
            ),
            F.sum((F.col("macro_event_count") > 0).cast("int")).alias("n_with_macro_event"),
            # Pairs past the macro list's coverage sit in neither bucket below.
            F.sum(F.col("macro_event_count").isNull().cast("int")).alias("n_macro_unknown"),
            F.round(F.avg(F.when(F.col("macro_event_count") > 0, F.abs("move_sd"))), 2).alias(
                "avg_abs_move_sd_with_macro_event"
            ),
            F.round(F.avg(F.when(F.col("macro_event_count") == 0, F.abs("move_sd"))), 2).alias(
                "avg_abs_move_sd_no_macro_event"
            ),
        )
    )


@dp.materialized_view(
    name=f"{CATALOG}.gold.backtest_preregistered",
    comment=(
        "The hypotheses pre-registered in docs/pre-registered-tests.md, scored per period "
        "(development: expiry <= 2026-12-31, holdout: expiry >= 2027-01-01) and subset "
        "(rank_1 primary, all_pairs secondary): n, hits or mean, rate, pairs excluded."
    ),
)
def backtest_preregistered():
    return (
        spark.read.table(f"{CATALOG}.gold.backtest_outcomes")  # noqa: F821
        # One group: every cell counts pairs across a whole period.
        .groupBy(F.lit(1).alias("all"))
        .applyInPandas(preregistered_frame, PREREGISTERED_SCHEMA)
    )


@dp.materialized_view(
    name=f"{CATALOG}.gold.macro_events",
    comment=(
        "US macro releases (FOMC, CPI, jobs report, PCE) and the first COMEX settlement "
        "each one reaches. Maintained by hand in cme_bulletin/macro_events.py."
    ),
)
def macro_events():
    rows = [
        (e.release_date, e.event, e.reference, e.release_time_et.strftime("%H:%M"), e.priced_on)
        for e in EVENTS
    ]
    return spark.createDataFrame(  # noqa: F821
        rows,
        "release_date DATE, event STRING, reference STRING, release_time_et STRING, priced_on DATE",
    )
