"""SILVER: one clean row per option series and trade date.

- Picks one bulletin per trade date: FINAL beats PRELIMINARY, then the latest.
- Fills side, expiry and underlying with cme_bulletin.infer (printed for monthly and
  Friday options, modeled with Black-76 for the Monday-Thursday weeklies).

A materialized view rather than a streaming table: inference needs a whole
bulletin at once (it reads the forward curve and smile from the monthly options),
and a full recompute keeps every row consistent when the inference improves.
At ~1 second per bulletin, a year of history recomputes in a few minutes.
"""

from pyspark import pipelines as dp
from pyspark.sql import Window
from pyspark.sql import functions as F

from gold_options.frames import OUT_SCHEMA, infer_bulletin

CATALOG = spark.conf.get("catalog")  # noqa: F821


@dp.materialized_view(
    name=f"{CATALOG}.silver.option_series",
    comment="One row per gold option series (side, expiry, strike) per trade date",
    cluster_by=["trade_date", "expiry"],
)
@dp.expect_all(
    {
        # Expired series (zero open interest) legitimately have no side, and
        # far-wing minimum-tick series no expiry; anything else is a miss.
        "side_known": "side IS NOT NULL OR inference_method = 'expired'",
        "expiry_known": "expiry IS NOT NULL OR inference_method = 'moneyness'",
        "expiry_not_before_trade_date": "expiry IS NULL OR expiry >= trade_date",
        "forward_known": "forward IS NOT NULL",
    }
)
def option_series():
    rows = spark.read.table(f"{CATALOG}.bronze.option_rows")  # noqa: F821
    best_file = (
        rows.select("trade_date", "status", "bulletin_number", "source_file")
        .distinct()
        .withColumn(
            "rank",
            F.row_number().over(
                Window.partitionBy("trade_date").orderBy(
                    (F.col("status") == "FINAL").desc(),
                    F.col("bulletin_number").desc(),
                    F.col("source_file").desc(),
                )
            ),
        )
        .where("rank = 1")
        .select("source_file")
    )
    return (
        rows.join(best_file, "source_file")
        .groupBy("source_file")
        .applyInPandas(infer_bulletin, OUT_SCHEMA)
    )
