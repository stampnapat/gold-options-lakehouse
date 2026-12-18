"""Open-interest zones: one expiry's strikes bucketed into fixed price bands.

A single strike is noisy, and a trader reads two different questions off the
chain: where the open interest already sits, and where it is growing. Zones
answer both on the same grid, so "largest" and "fastest growing" are separate
columns instead of two eyeball passes over the strikes.

Conventions
- Zone `c` covers `c - w/2 <= K < c + w/2`, with `c` a multiple of the width `w`
  (25 USD/oz by default; near the money the daily options list a strike every 5,
  so a zone usually holds several strikes). The lower edge
  is included and the upper excluded, so a strike sitting on a boundary falls in
  the higher zone.
- Only zones holding at least one strike come back, ordered by `zone_center`.
- Missing open interest counts as 0. A missing change in OI does not: a zone whose
  every change value is missing gets `total_oi_chg = None` rather than an invented
  0. When part of a zone reports a change, the known values are summed and the
  missing ones count as 0. (The Section 64 parser already turns UNCH and "----"
  into 0, so from the pipeline a missing change only comes from upstream gaps.)
- Ranks are 1-based over the whole expiry, 1 = largest. Ties break on the lower
  `zone_center`, so the ranking does not depend on row order. Zones with an
  unknown change rank after every zone with a known one.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

DEFAULT_WIDTH = 25.0  # USD/oz


@dataclass(frozen=True)
class ZoneStrike:
    """One strike of one expiry. `None` OI means the bulletin printed none."""

    strike: float
    call_oi: int | None = 0
    put_oi: int | None = 0
    call_oi_chg: int | None = None
    put_oi_chg: int | None = None


def zone_center(strike: float, width: float = DEFAULT_WIDTH) -> float:
    """Centre of the zone holding `strike`. A strike on a boundary goes up."""
    return math.floor(strike / width + 0.5) * width


def _sum_known(values: Iterable[int | None]) -> int | None:
    """Sum of the values that are known, or None when none of them is."""
    known = [v for v in values if v is not None]
    return sum(known) if known else None


def _distance_to_forward(low: float, high: float, forward: float | None) -> float | None:
    """0 while the forward is inside [low, high), else the gap to the nearest edge."""
    if forward is None:
        return None
    return max(low - forward, forward - high, 0.0)


def _rank(zones: list[dict], key: str, out: str) -> None:
    """Write a 1-based rank by `key` descending; unknown last, ties on zone_center."""
    order = sorted(zones, key=lambda z: (z[key] is None, -(z[key] or 0), z["zone_center"]))
    for rank, zone in enumerate(order, start=1):
        zone[out] = rank


def oi_zones(
    strikes: list[ZoneStrike],
    forward: float | None,
    width: float = DEFAULT_WIDTH,
) -> list[dict]:
    """Bucket one expiry's strikes into zones of `width`, ordered by zone_center."""
    buckets: dict[float, list[ZoneStrike]] = {}
    for s in strikes:
        buckets.setdefault(zone_center(s.strike, width), []).append(s)
    expiry_oi = sum((s.call_oi or 0) + (s.put_oi or 0) for s in strikes)

    zones = []
    for center in sorted(buckets):
        rows = buckets[center]
        low, high = center - width / 2, center + width / 2
        call_oi = sum(r.call_oi or 0 for r in rows)
        put_oi = sum(r.put_oi or 0 for r in rows)
        total_oi = call_oi + put_oi
        call_chg = _sum_known(r.call_oi_chg for r in rows)
        put_chg = _sum_known(r.put_oi_chg for r in rows)
        total_chg = _sum_known([call_chg, put_chg])
        prior_oi = None if total_chg is None else total_oi - total_chg
        growing = prior_oi is not None and prior_oi > 0
        zones.append(
            {
                "zone_center": center,
                "zone_low": low,
                "zone_high": high,
                "call_oi": call_oi,
                "put_oi": put_oi,
                "total_oi": total_oi,
                "call_oi_chg": call_chg,
                "put_oi_chg": put_chg,
                "total_oi_chg": total_chg,
                "prior_oi": prior_oi,
                "pct_chg": 100 * total_chg / prior_oi if growing else None,
                "share_of_expiry_oi": total_oi / expiry_oi if expiry_oi else None,
                "distance_to_forward": _distance_to_forward(low, high, forward),
            }
        )
    _rank(zones, "total_oi", "rank_by_oi")
    _rank(zones, "total_oi_chg", "rank_by_oi_chg")
    return zones
