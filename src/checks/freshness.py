"""Daily job task: record whether the expected bulletin has been uploaded.

Appends one row to <catalog>.ops.bulletin_freshness. The SQL alert
`bulletin_freshness` (resources/alerts.yml) reads the latest row and emails its
message. The alert, not this task, sends the email: on serverless a failed task's
email only says "Workload failed, see run output", so the message would never reach
the inbox. This task fails only on a real error, and the alert also fires when no
row has been written for over a day.

The date logic is gold_options.freshness, which is unit tested. "Today" is New York
time, where CME publishes the bulletin.
"""

import argparse
from datetime import datetime
from zoneinfo import ZoneInfo

from pyspark.sql import SparkSession

from gold_options.freshness import freshness_status

SCHEMA = (
    "checked_at TIMESTAMP, today DATE, latest_trade_date DATE, expected_trade_date DATE, "
    "missing_days INT, lost_days INT, message STRING"
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", required=True)
    args = parser.parse_args()

    spark = SparkSession.builder.getOrCreate()
    latest = spark.sql(f"SELECT max(trade_date) FROM {args.catalog}.bronze.option_rows").first()[0]
    now = datetime.now(ZoneInfo("America/New_York"))
    row = {"checked_at": now, **freshness_status(latest, now.date())}

    table = f"{args.catalog}.ops.bulletin_freshness"
    spark.sql(f"CREATE TABLE IF NOT EXISTS {table} ({SCHEMA})")
    spark.createDataFrame([row], SCHEMA).write.mode("append").saveAsTable(table)
    print(row["message"] or f"ok: latest bulletin {latest} is the expected one")


if __name__ == "__main__":
    main()
