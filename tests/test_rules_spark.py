"""The silver bulletin choice, run on a local Spark session.

Skipped without pyspark and Java; CI's `spark` job installs both.
"""

from datetime import date

import pytest

pytest.importorskip("pyspark")
from pyspark.sql import SparkSession  # noqa: E402

from gold_options.rules import best_bulletin_files  # noqa: E402

D1, D2 = date(2026, 11, 9), date(2026, 11, 10)


@pytest.fixture(scope="module")
def spark():
    session = (
        SparkSession.builder.master("local[1]")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "1")
        .getOrCreate()
    )
    yield session
    session.stop()


def pick(spark, files):
    rows = spark.createDataFrame(
        files, "trade_date DATE, status STRING, bulletin_number INT, source_file STRING"
    )
    return sorted(r.source_file for r in best_bulletin_files(rows).collect())


def test_final_beats_a_later_preliminary(spark):
    assert pick(spark, [(D1, "PRELIMINARY", 300, "p"), (D1, "FINAL", 217, "f")]) == ["f"]


def test_higher_bulletin_number_wins_between_two_finals(spark):
    assert pick(spark, [(D1, "FINAL", 217, "a"), (D1, "FINAL", 218, "b")]) == ["b"]


def test_one_file_per_trade_date(spark):
    files = [(D1, "FINAL", 217, "a"), (D1, "PRELIMINARY", 217, "b"), (D2, "PRELIMINARY", 218, "c")]
    assert pick(spark, files) == ["a", "c"]


def test_null_status_and_number_rank_last(spark):
    assert pick(spark, [(D1, None, 999, "n"), (D1, "PRELIMINARY", 1, "p")]) == ["p"]
    assert pick(spark, [(D1, "FINAL", None, "n"), (D1, "FINAL", 1, "f")]) == ["f"]


def test_ties_are_broken_by_file_name(spark):
    assert pick(spark, [(D1, "FINAL", 217, "a"), (D1, "FINAL", 217, "b")]) == ["b"]


def test_rows_of_one_file_count_once(spark):
    # bronze has one row per strike line: many identical keys per file.
    files = [(D1, "FINAL", 217, "a")] * 50 + [(D1, "PRELIMINARY", 300, "b")] * 50
    assert pick(spark, files) == ["a"]
