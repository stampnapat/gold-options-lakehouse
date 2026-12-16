"""Spark rules the pipeline applies, kept importable so they can run in tests.

The pipeline modules read `spark.conf` at import time and can't be imported by a
test; a rule that lives there is only checked by a run on Databricks.
"""

from __future__ import annotations


def best_bulletin_files(rows):
    """One bulletin per trade date, as `source_file`: FINAL beats PRELIMINARY, then the
    higher bulletin number, then the later file name so the pick is deterministic.

    Spark sorts NULL last in a descending order, so a NULL status ranks behind both
    FINAL and PRELIMINARY and a NULL bulletin number behind any number.
    """
    from pyspark.sql import Window
    from pyspark.sql import functions as F

    order = Window.partitionBy("trade_date").orderBy(
        (F.col("status") == "FINAL").desc(),
        F.col("bulletin_number").desc(),
        F.col("source_file").desc(),
    )
    return (
        rows.select("trade_date", "status", "bulletin_number", "source_file")
        .distinct()
        .withColumn("rank", F.row_number().over(order))
        .where("rank = 1")
        .select("source_file")
    )
