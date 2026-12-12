"""Check width-screened stages separately from official pool membership."""

from pathlib import Path

from pullup.verification import verify

from ..objectives.ranking import rank_counts, winners
from ..records import METRICS, Row, verified_pool
from ..sensitivity.margins import deadlines
from .candidates import distinct_laws


def mesh_exclusions(source: Path, attempts: list[Row], scores: list[Row]) -> list[Row]:
    """Replay width-screened controls once per task, outside the declared pool."""
    official = {s["case"] for s in scores}
    excluded = distinct_laws(
        s for s in attempts if s["outcome"] == "failed" and s.get("mesh_ok") is False and s.get("sha256")
    )
    results = []
    for law in excluded:
        if law.key in official:
            continue
        audit, _ = verify(law.curve(source), law.reps)
        row: Row = dict(
            case=law.key,
            reps=law.reps,
            routes=[s["run"] + "/" + s["stage"] for s in law.stages],
            verified=audit.verified,
            reason=audit.reason,
        )
        results.append(row)
        limits = deadlines(audit.grids[-1].events.windows, law.reps)
        if limits:
            row["min_deadline_margin_s"] = min(d["margin"] for d in limits)
        measured = [g.measured for g in audit.grids if "work_J" in g.measured]
        if len(measured) == len(audit.grids):
            for field, key in zip(METRICS, ("work_J", "torque2"), strict=True):
                values = [m[key] for m in measured]
                row[field] = values[-1]
                row["min_" + field] = min(values)
                row["max_" + field] = max(values)
    return results


def expanded_rankings(scores: list[Row], excluded: list[Row]) -> list[Row]:
    """Only use additional verified laws to test sensitivity to the pool definition."""
    results = []
    for reps in sorted({s["reps"] for s in excluded}):
        pool = verified_pool(scores + excluded, reps)
        if pool:
            work, torque = winners(pool)
            results.append(
                dict(
                    reps=reps,
                    count=len(pool),
                    work=work["case"],
                    torque=torque["case"],
                    **rank_counts(pool),
                )
            )
    return results
