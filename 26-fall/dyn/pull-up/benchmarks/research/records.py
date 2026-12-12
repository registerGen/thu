"""Shared table conventions for the frozen-control study."""

from collections.abc import Iterable
from typing import Any

type Row = dict[str, Any]
type Tables = dict[str, list[Row]]
type Intervals = list[tuple[str, float, float]]

ELIGIBLE_OUTCOMES = ("candidate", "reconstructed")

MODES = ("work", "torque")
METRICS = ("positive_J", "squared_Nm2s")
SWING_METRICS = ("peak_swing_deg_s", "rms_swing_deg_s")
MEASURES = (*METRICS, *SWING_METRICS, "finish_s")
JOINTS = ("elbow", "shoulder", "hip")


def case_id(reps: int, sha: str) -> str:
    return f"{reps}-{sha}"


def verified_scores(scores: list[Row]) -> dict[str, Row]:
    return {row["case"]: row for row in scores if row["verified"]}


def verified_pool(scores: Iterable[Row], reps: int) -> list[Row]:
    return [s for s in scores if s["verified"] and s["reps"] == reps]


def has_complete_guess(stage: Row) -> bool:
    guess = stage.get("guess_sha256")
    return isinstance(guess, dict) and all(guess.get(k) for k in ("t", "x", "u", "durations"))


def by_case(rows: list[Row]) -> dict[str, list[Row]]:
    """Keep replay grids, phases and ascents in measurement order."""
    groups: dict[str, list[Row]] = {}
    for row in rows:
        groups.setdefault(row["case"], []).append(row)
    return groups


def ranges(rows: list[Row], fields: Iterable[str]) -> Row:
    bounds: Row = {}
    for field in fields:
        values = [r[field] for r in rows]
        bounds["min_" + field] = min(values)
        bounds["max_" + field] = max(values)
    return bounds


def relative(delta: float, baseline: float) -> float | None:
    return 100 * delta / baseline if baseline else None


def overlap(a: Row, b: Row, field: str) -> bool:
    return max(a["min_" + field], b["min_" + field]) <= min(a["max_" + field], b["max_" + field])


def differences(a: Row, b: Row, fields: Iterable[str], *, percentages: bool = False) -> Row:
    """Compare finest-grid values and flag touching or overlapping replay ranges."""
    result: Row = {}
    for field in fields:
        delta = b[field] - a[field]
        result["delta_" + field] = delta
        result["overlap_" + field] = overlap(a, b, field)
        if percentages and field in METRICS:
            result["percent_" + field] = relative(delta, a[field])
    return result
