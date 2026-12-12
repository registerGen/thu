"""Compare each planned solve with the independently verified source control."""

from pathlib import Path

from ..archive import load
from ..records import METRICS, Row, case_id, differences, relative, verified_scores


def trial_changes(trials: list[Row], scores: list[Row], replays: Path) -> list[Row]:
    """One row per planned solve, even if a source or returned law is unavailable."""
    verified = verified_scores(scores)
    changes = []
    for trial in trials:
        mode = trial["mode"]
        metric, scale = ("positive_J", 100) if mode == "work" else ("squared_Nm2s", 10000)
        parent = trial.get("parent_control_sha256")
        source = case_id(trial["reps"], parent) if parent else None
        a = verified.get(source) if source else None
        b = verified.get(trial["case"]) if trial["outcome"] == "candidate" else None
        row: Row = {k: trial[k] for k in ("run", "reps", "trial", "start", "mode", "case", "outcome")}
        row.update(
            source=source,
            source_verified=a is not None,
            result_verified=b is not None,
            primary=metric,
            projection_max_Nm=trial.get("projection_max_Nm"),
        )
        changes.append(row)
        if trial.get("durations_s"):
            row["planned_s"] = sum(trial["durations_s"])
        if trial.get("transcription_cost") is not None:
            row["discrete_cost"] = scale * trial["transcription_cost"]
        for prefix, score in (("source", a), ("result", b)):
            if score is not None:
                for field in (*METRICS, "finish_s"):
                    for stat in ("", "min_", "max_"):
                        row[f"{prefix}_{stat}{field}"] = score[stat + field]
        if b is None:
            continue
        row["replay_cost"] = b[metric]
        if "planned_s" in row:
            row["finish_minus_plan_s"] = b["finish_s"] - row["planned_s"]
        if "discrete_cost" in row:
            row["discrete_minus_replay"] = row["discrete_cost"] - b[metric]
        eps = trial.get("work_smoothing_W")
        if mode == "work" and eps is not None:
            details = load(replays / b["case"] / "mechanics.json")
            row["smoothing_W"] = eps
            row["smooth_surplus_J"] = details["smooth_work_surplus_J"].get(str(float(eps)))
        if a is not None:
            row.update(differences(a, b, (*METRICS, "finish_s")))
            row["primary_change_pct"] = relative(row["delta_" + metric], a[metric])
    return changes
