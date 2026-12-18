"""pandas functions the pipeline runs with applyInPandas, one group at a time.

They live in the package instead of src/pipeline so they can be unit tested
without Spark: the pipeline modules read `spark.conf` at import time. Each takes
and returns a pandas DataFrame matching the schema string next to it.
"""

from __future__ import annotations

from dataclasses import fields

from cme_bulletin.calendar import business_days_between
from cme_bulletin.infer import infer
from cme_bulletin.section64 import OptionRow
from options_math.levels import Strike, expiry_levels
from options_math.zones import ZoneStrike, oi_zones

# ------------------------------------------------------------------ bronze ----
# bronze.py builds its frames from these with pd.DataFrame(columns=...), which drops a
# dataclass field missing here and fills a name missing there with NULL, silently.
# They live here, not in bronze.py, so a test can hold them to the dataclasses.

FILE_KEYS = (
    "source_file STRING, trade_date DATE, status STRING, bulletin_number INT, parser_version STRING"
)

ROW_SCHEMA = (
    f"{FILE_KEYS}, product_code STRING, product_desc STRING, contract_month STRING, "
    "side STRING, strike DOUBLE, settle DOUBLE, settle_chg DOUBLE, is_new BOOLEAN, "
    "delta DOUBLE, exercises INT, outcry_vol INT, globex_vol INT, pnt_vol INT, "
    "open_interest INT, oi_chg INT, page INT, line_no INT"
)
TOTAL_SCHEMA = (
    f"{FILE_KEYS}, product_code STRING, contract_month STRING, "
    "open_interest INT, rows_open_interest INT"
)
REJECT_SCHEMA = f"{FILE_KEYS}, page INT, line_no INT, text STRING"

# ------------------------------------------------------------------ silver ----

ROW_FIELDS = [f.name for f in fields(OptionRow)]
OUT_SCHEMA = (
    "trade_date DATE, status STRING, bulletin_number INT, source_file STRING, "
    "product_code STRING, product_desc STRING, contract_month STRING, "
    "side STRING, expiry DATE, underlying STRING, forward DOUBLE, strike DOUBLE, "
    "settle DOUBLE, settle_chg DOUBLE, is_new BOOLEAN, delta DOUBLE, "
    "volume INT, open_interest INT, oi_chg INT, implied_vol DOUBLE, "
    "delta_error DOUBLE, score_margin DOUBLE, inference_method STRING"
)


def infer_bulletin(pdf):
    """applyInPandas over one bulletin's rows."""
    pdf = pdf.sort_values(["page", "line_no"]).reset_index(drop=True)
    clean = pdf.astype(object).where(pdf.notna(), None)
    rows = [OptionRow(**{f: rec[f] for f in ROW_FIELDS}) for rec in clean.to_dict("records")]
    result = infer(rows, pdf["trade_date"].iloc[0])

    out = pdf[["trade_date", "status", "bulletin_number", "source_file", "product_code",
               "product_desc", "contract_month", "strike", "settle", "settle_chg", "is_new",
               "delta", "open_interest", "oi_chg"]].copy()  # fmt: skip
    out["volume"] = pdf["outcry_vol"] + pdf["globex_vol"] + pdf["pnt_vol"]
    for col in ("side", "expiry", "underlying", "forward", "implied_vol", "delta_error",
                "score_margin"):  # fmt: skip
        out[col] = [getattr(x, col) for x in result]
    out["inference_method"] = [x.method for x in result]
    return out[[c.split()[0] for c in OUT_SCHEMA.split(", ")]]


# -------------------------------------------------------------------- gold ----

LEVELS_SCHEMA = (
    "trade_date DATE, expiry DATE, expiry_rank INT, product_code STRING, underlying STRING, "
    "forward DOUBLE, business_days_to_expiry INT, atm_vol DOUBLE, "
    "sd1_low DOUBLE, sd1_high DOUBLE, sd2_low DOUBLE, sd2_high DOUBLE, "
    "sd3_low DOUBLE, sd3_high DOUBLE, call_oi INT, put_oi INT, put_call_oi_ratio DOUBLE, "
    "max_pain DOUBLE, call_wall DOUBLE, call_wall_oi INT, put_wall DOUBLE, put_wall_oi INT, "
    "gex DOUBLE, gamma_flip DOUBLE"
)
LEVEL_COLUMNS = [c.split()[0] for c in LEVELS_SCHEMA.split(", ")]


def levels_frame(pdf):
    """applyInPandas over one (trade_date, expiry)."""
    import pandas as pd

    first = pdf.iloc[0]
    clean = pdf.astype(object).where(pdf.notna(), None)
    strikes = [
        Strike(r["strike"], int(r["call_oi"]), int(r["put_oi"]), r["call_iv"], r["put_iv"])
        for r in clean.to_dict("records")
    ]
    days = business_days_between(first["trade_date"], first["expiry"])
    out = {
        "trade_date": first["trade_date"],
        "expiry": first["expiry"],
        "expiry_rank": int(first["expiry_rank"]),
        "product_code": first["product_code"],
        "underlying": first["underlying"],
        "forward": first["forward"],
        "business_days_to_expiry": days,
    }
    if first["forward"] is not None and pd.notna(first["forward"]):
        out |= expiry_levels(strikes, float(first["forward"]), days / 252)
    return pd.DataFrame([out]).reindex(columns=LEVEL_COLUMNS)


ZONES_SCHEMA = (
    "trade_date DATE, expiry DATE, expiry_rank INT, product_code STRING, "
    "zone_center DOUBLE, zone_low DOUBLE, zone_high DOUBLE, "
    "call_oi INT, put_oi INT, total_oi INT, "
    "call_oi_chg INT, put_oi_chg INT, total_oi_chg INT, prior_oi INT, pct_chg DOUBLE, "
    "share_of_expiry_oi DOUBLE, rank_by_oi INT, rank_by_oi_chg INT, "
    "distance_to_forward DOUBLE"
)
ZONE_COLUMNS = [c.split()[0] for c in ZONES_SCHEMA.split(", ")]


def _opt_int(value):
    """pandas hands over numpy scalars; keep None as None instead of casting it."""
    return None if value is None else int(value)


def zones_frame(pdf):
    """applyInPandas over one (trade_date, expiry): OI bucketed into price zones."""
    import pandas as pd

    first = pdf.iloc[0]
    clean = pdf.astype(object).where(pdf.notna(), None)
    strikes = [
        ZoneStrike(
            float(r["strike"]),
            _opt_int(r["call_oi"]),
            _opt_int(r["put_oi"]),
            _opt_int(r["call_oi_chg"]),
            _opt_int(r["put_oi_chg"]),
        )
        for r in clean.to_dict("records")
    ]
    forward = first["forward"]
    forward = float(forward) if forward is not None and pd.notna(forward) else None
    keys = {
        "trade_date": first["trade_date"],
        "expiry": first["expiry"],
        "expiry_rank": int(first["expiry_rank"]),
        "product_code": first["product_code"],
    }
    return pd.DataFrame([keys | z for z in oi_zones(strikes, forward)], columns=ZONE_COLUMNS)


# ---------------------------------------------------------------- backtest ----

OUTCOME_SCHEMA = (
    "trade_date DATE, expiry DATE, expiry_rank INT, product_code STRING, underlying STRING, "
    "business_days_to_expiry INT, forward DOUBLE, atm_vol DOUBLE, max_pain DOUBLE, "
    "put_wall DOUBLE, call_wall DOUBLE, gamma_flip DOUBLE, settle DOUBLE, move DOUBLE, "
    "move_sd DOUBLE, in_1sd BOOLEAN, in_2sd BOOLEAN, in_3sd BOOLEAN, inside_walls BOOLEAN, "
    "forward_error DOUBLE, max_pain_error DOUBLE, max_pain_closer BOOLEAN, "
    "positive_gamma BOOLEAN, macro_event_count INT, macro_events STRING"
)
OUTCOME_COLUMNS = [c.split()[0] for c in OUTCOME_SCHEMA.split(", ")]
LEVEL_INPUTS = ["sd1_low", "sd1_high", "sd2_low", "sd2_high", "sd3_low", "sd3_high",
                "put_wall", "call_wall", "max_pain", "gex"]  # fmt: skip


def outcomes_frame(pdf):
    """applyInPandas: score each set of levels against its expiry settlement."""
    import pandas as pd

    from cme_bulletin.macro_events import events_in_window, macro_columns
    from options_math.backtest import evaluate

    clean = pdf.astype(object).where(pdf.notna(), None)
    rows = []
    for r in clean.to_dict("records"):
        scored = evaluate(
            forward=r["forward"],
            atm_vol=r["atm_vol"],
            years=r["business_days_to_expiry"] / 252,
            settle=r["settle"],
            **{k: r[k] for k in LEVEL_INPUTS},
        )
        # Releases priced into a settlement between the levels and the expiry
        # (NULL, not 0, when the hand-kept list doesn't reach the expiry yet).
        news = macro_columns(events_in_window(r["trade_date"], r["expiry"]))
        rows.append(r | scored | news)
    return pd.DataFrame(rows).reindex(columns=OUTCOME_COLUMNS)


# ------------------------------------------------------ pre-registered tests ----

PREREGISTERED_SCHEMA = (
    "hypothesis STRING, metric STRING, statistic STRING, baseline DOUBLE, "
    "period STRING, subset STRING, n INT, hits INT, rate DOUBLE, mean_value DOUBLE, "
    "n_excluded INT"
)
PREREGISTERED_COLUMNS = [c.split()[0] for c in PREREGISTERED_SCHEMA.split(", ")]


def preregistered_frame(pdf):
    """applyInPandas over every scored pair at once: the pre-registered counts.

    One group, not one per trade date: each cell counts pairs across the whole
    period, and there are only a few hundred of them.
    """
    import pandas as pd

    from options_math.preregistered import preregistered_rows

    clean = pdf.astype(object).where(pdf.notna(), None)
    rows = preregistered_rows(clean.to_dict("records"))
    return pd.DataFrame(rows).reindex(columns=PREREGISTERED_COLUMNS)
