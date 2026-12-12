"""Measure within-law spread and check the saved costs and event times of every alias."""

import numpy as np

from ..records import (
    ELIGIBLE_OUTCOMES,
    MEASURES,
    METRICS,
    SWING_METRICS,
    Row,
    case_id,
    overlap,
    ranges,
    verified_scores,
)


def check_aliases(case: str, stages: list[Row], finest: Row) -> None:
    events = finest["events"]["windows"]
    measured = finest["measured"]
    # Compare with every alias. A disagreement is evidence of a changed replay.
    for stage in stages:
        for k in ("work_J", "torque2"):
            if not np.isclose(measured[k], stage[k], rtol=1e-7, atol=1e-7):
                raise ValueError(f"Changed {k} for {case}")
        saved = stage["events"]
        if events.keys() != saved.keys() or any(
            not np.allclose(events[k], saved[k], rtol=0, atol=1e-7) for k in events
        ):
            raise ValueError(f"Changed event time for {case}")


def replay_spread(grids: list[Row], measurements: list[Row]) -> Row:
    windows = [g["events"]["windows"] for g in grids]
    spread = max(float(np.ptp([w[event][i] for w in windows])) for event in windows[-1] for i in (0, 1))
    return {
        **ranges(measurements, (*METRICS, "finish_s", *SWING_METRICS)),
        **{k: measurements[-1][k] for k in ("finish_s", *SWING_METRICS)},
        "max_event_spread_s": spread,
    }


def refinements(scores: list[Row], attempts: list[Row]) -> list[Row]:
    """Trace distinct within-task parent–child comparisons across resumed runs."""
    verified = verified_scores(scores)
    edges = {}
    for stage in attempts:
        if stage["outcome"] not in ELIGIBLE_OUTCOMES:
            continue
        if not stage.get("parent_control_sha256"):
            continue
        child = case_id(stage["reps"], stage["sha256"])
        parent = case_id(stage["reps"], stage["parent_control_sha256"])
        if parent == child or parent not in verified or child not in verified:
            continue
        a, b = verified[parent], verified[child]
        edges[parent, child] = dict(
            reps=b["reps"],
            parent=parent,
            child=child,
            **{"delta_" + k: b[k] - a[k] for k in MEASURES},
            **{"overlap_" + k: overlap(a, b, k) for k in METRICS},
        )
    return list(edges.values())
