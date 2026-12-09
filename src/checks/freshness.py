"""Daily job task: fail (and email) when the expected bulletin hasn't been uploaded.

Runs on serverless with the project wheel; the date logic is in
gold_options.freshness, which is unit tested. "Today" is New York time, where CME
publishes the bulletin.
"""

import argparse
from datetime import datetime
from zoneinfo import ZoneInfo

from pyspark.sql import SparkSession

from gold_options.freshness import freshness_message


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", required=True)
    args = parser.parse_args()

    spark = SparkSession.builder.getOrCreate()
    latest = spark.sql(f"SELECT max(trade_date) FROM {args.catalog}.bronze.option_rows").first()[0]
    today = datetime.now(ZoneInfo("America/New_York")).date()
    message = freshness_message(latest, today)
    if message:
        raise RuntimeError(message)
    print(f"ok: latest bulletin {latest} is the expected one for {today}")


if __name__ == "__main__":
    main()
