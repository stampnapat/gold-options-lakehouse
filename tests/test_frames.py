"""The applyInPandas functions, run on pandas frames shaped like Spark hands them over.

Spark checks a function's output against its schema string only at run time, on
Databricks. These tests catch a column added to one but not the other, and the
NULL handling between pandas and the pure-Python code, without a workspace.
"""

from dataclasses import asdict
from datetime import date, timedelta

import pandas as pd
import pytest
from test_infer import TRADE_DATE, bulletin  # noqa: F401 (pytest fixture)

from cme_bulletin import calendar as cal
from gold_options.frames import (
    LEVELS_SCHEMA,
    OUT_SCHEMA,
    OUTCOME_SCHEMA,
    PREREGISTERED_SCHEMA,
    ZONES_SCHEMA,
    infer_bulletin,
    levels_frame,
    outcomes_frame,
    preregistered_frame,
    zones_frame,
)


def names(schema: str) -> list[str]:
    return [c.split()[0] for c in schema.split(", ")]


def bronze_frame(rows) -> pd.DataFrame:
    """Bronze option_rows for one bulletin, as Spark passes them to applyInPandas."""
    keys = {
        "source_file": "2026-11-09_FINAL.pdf",
        "trade_date": TRADE_DATE,
        "status": "FINAL",
        "bulletin_number": 216,
    }
    records = [keys | asdict(r) | {"page": 1, "line_no": i} for i, r in enumerate(rows)]
    return pd.DataFrame(records)


def test_infer_bulletin_matches_its_schema_and_recovers_weeklies(bulletin):  # noqa: F811
    rows, truth, n_monthly = bulletin
    pdf = bronze_frame(rows)
    pdf.loc[0, "settle_chg"] = None  # a new strike: NaN in a float column
    pdf.loc[1, ["outcry_vol", "globex_vol", "pnt_vol"]] = [2, 3, 4]

    out = infer_bulletin(pdf.sample(frac=1, random_state=3))  # Spark gives no row order

    assert list(out.columns) == names(OUT_SCHEMA)
    assert len(out) == len(rows)
    assert out.loc[1, "volume"] == 9  # outcry + Globex + PNT
    weekly = out.iloc[n_monthly:]
    assert list(zip(weekly["side"], weekly["expiry"], strict=True)) == truth


def strike_profile_frame(forward: float | None = 4000.0) -> pd.DataFrame:
    expiry = date(2026, 11, 11)
    strikes = range(3800, 4225, 25)
    return pd.DataFrame(
        {
            "trade_date": TRADE_DATE,
            "expiry": expiry,
            "strike": [float(k) for k in strikes],
            "product_code": "GWW",
            "underlying": "DEC26",
            "forward": forward,
            "call_oi": [10 + (k >= 4100) * 50 for k in strikes],
            "put_oi": [10 + (k <= 3900) * 40 for k in strikes],
            "call_iv": 0.25,
            "put_iv": 0.26,
            "expiry_rank": 1,
        }
    )


def test_levels_frame_matches_its_schema():
    out = levels_frame(strike_profile_frame())

    assert list(out.columns) == names(LEVELS_SCHEMA)
    row = out.iloc[0]
    assert row["business_days_to_expiry"] == 2
    assert row["sd1_low"] < row["forward"] < row["sd1_high"]
    assert row["put_wall"] <= row["forward"] <= row["call_wall"]


def test_levels_frame_without_a_forward_returns_the_row_with_empty_levels():
    out = levels_frame(strike_profile_frame(forward=None))

    assert list(out.columns) == names(LEVELS_SCHEMA)
    assert out.iloc[0]["business_days_to_expiry"] == 2
    assert out.iloc[0][["sd1_low", "max_pain", "gex"]].isna().all()


def zones_input(forward: float | None = 4000.0) -> pd.DataFrame:
    """strike_profile joined to the forward, as the oi_zones view hands it over."""
    pdf = strike_profile_frame(forward)
    return pdf.assign(
        call_oi_chg=[5 if k % 100 == 0 else None for k in pdf["strike"]],
        put_oi_chg=[3 if k % 50 == 0 else None for k in pdf["strike"]],
    )


def test_zones_frame_matches_its_schema():
    out = zones_frame(zones_input())

    assert list(out.columns) == names(ZONES_SCHEMA)
    assert out["share_of_expiry_oi"].sum() == pytest.approx(1.0)
    assert sorted(out["rank_by_oi"]) == list(range(1, len(out) + 1))
    assert (out["zone_center"].diff().dropna() == 25.0).all()  # ordered, one per strike


def test_zones_frame_keeps_an_all_null_change_null():
    """A NaN column from Spark must not become a zone-wide change of 0."""
    out = zones_frame(zones_input().assign(call_oi_chg=None, put_oi_chg=None))

    assert out["total_oi_chg"].isna().all()
    assert out["pct_chg"].isna().all()


def test_zones_frame_without_a_forward_still_returns_the_zones():
    out = zones_frame(zones_input(forward=None))

    assert list(out.columns) == names(ZONES_SCHEMA)
    assert out["distance_to_forward"].isna().all()
    assert out["total_oi"].sum() > 0


@pytest.fixture
def levels_with_settle() -> pd.DataFrame:
    levels = levels_frame(strike_profile_frame())
    return levels.assign(settle=4010.0)


def test_outcomes_frame_matches_its_schema(levels_with_settle):
    out = outcomes_frame(levels_with_settle)

    assert list(out.columns) == names(OUTCOME_SCHEMA)
    row = out.iloc[0]
    assert row["move"] == pytest.approx(10.0)
    assert bool(row["in_1sd"]) and bool(row["in_3sd"])
    assert row["macro_event_count"] == 1  # CPI on 10 Nov is priced in (9 Nov, 11 Nov]
    assert row["macro_events"] == "CPI (Oct 2026)"


def test_outcomes_frame_leaves_macro_columns_null_past_the_list(levels_with_settle):
    from cme_bulletin.macro_events import COVERED_UNTIL

    late = levels_with_settle.assign(
        trade_date=COVERED_UNTIL - timedelta(days=1), expiry=COVERED_UNTIL + timedelta(days=1)
    )
    out = outcomes_frame(late)

    assert pd.isna(out.iloc[0]["macro_event_count"])
    assert pd.isna(out.iloc[0]["macro_events"])


def test_trade_date_fixture_is_inside_the_calendar():
    cal.require_covered(TRADE_DATE)


def _schema_names(schema):
    return [c.strip().split()[0] for c in schema.split(",")]


def test_bronze_schemas_name_every_parser_field_in_order():
    from dataclasses import fields

    from cme_bulletin.section64 import BlockTotal, OptionRow
    from gold_options.frames import FILE_KEYS, REJECT_SCHEMA, ROW_SCHEMA, TOTAL_SCHEMA

    keys = _schema_names(FILE_KEYS)
    assert _schema_names(ROW_SCHEMA) == keys + [f.name for f in fields(OptionRow)]
    assert _schema_names(TOTAL_SCHEMA) == keys + [f.name for f in fields(BlockTotal)]
    assert _schema_names(REJECT_SCHEMA) == keys + ["page", "line_no", "text"]


def test_happy_path_fills_every_schema_column():
    """reindex(columns=schema) fills a column the code never produces with NULL, so
    matching names alone can't catch a schema entry that nothing computes."""
    levels = levels_frame(strike_profile_frame())
    assert [c for c in levels.columns if levels[c].isna().all()] == []
    outcomes = outcomes_frame(levels.assign(settle=4010.0))
    assert [c for c in outcomes.columns if outcomes[c].isna().all()] == []
    zones = zones_frame(zones_input())
    assert [c for c in zones.columns if zones[c].isna().all()] == []


def scored_pairs() -> pd.DataFrame:
    """gold.backtest_outcomes rows covering both periods and both gamma regimes."""
    one = outcomes_frame(levels_frame(strike_profile_frame()).assign(settle=4010.0))
    return pd.concat(
        [
            one,
            one.assign(expiry=date(2027, 1, 5)),  # holdout
            one.assign(expiry_rank=2, positive_gamma=False, move_sd=2.0),
            one.assign(expiry=date(2027, 1, 5), positive_gamma=False, move_sd=2.0),
        ],
        ignore_index=True,
    )


def test_preregistered_frame_matches_its_schema():
    out = preregistered_frame(scored_pairs())

    assert list(out.columns) == names(PREREGISTERED_SCHEMA)
    # Every column carries a value somewhere: hits only on the rate rows, mean_value
    # only on the H3 rows, so an empty one would mean a cell nothing computes.
    assert [c for c in out.columns if out[c].isna().all()] == []
    assert len(out) == 28  # 7 metrics x 2 periods x 2 subsets


def test_preregistered_frame_splits_the_periods_it_is_given():
    out = preregistered_frame(scored_pairs())
    rank_1 = out[(out["metric"] == "in_1sd") & (out["subset"] == "rank_1")]

    assert dict(zip(rank_1["period"], rank_1["n"], strict=True)) == {
        "development": 1,
        "holdout": 2,
    }
