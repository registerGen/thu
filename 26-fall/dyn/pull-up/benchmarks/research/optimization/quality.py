"""Assess stationarity, matched search endpoints and dependence on individual winners."""

from itertools import combinations

from ..objectives.ranking import representatives, winners
from ..records import (
    ELIGIBLE_OUTCOMES,
    MEASURES,
    METRICS,
    MODES,
    Row,
    case_id,
    differences,
    has_complete_guess,
    relative,
    verified_pool,
    verified_scores,
)

MATCH_FIELDS = ("run", "reps", "mode", "origin", "seed", "continuation", "polish", "reversal")


def endpoints(groups: list[Row], scores: list[Row], attempts: list[Row]) -> list[Row]:
    """Keep each eligible stage's own diagnostics, even when its law has aliases."""
    verified = verified_scores(scores)
    pools = {g["reps"]: g for g in groups if g["count"]}
    rows = []
    for stage in attempts:
        if stage["outcome"] not in ELIGIBLE_OUTCOMES:
            continue
        case = case_id(stage["reps"], stage["sha256"])
        if case not in verified:
            continue
        g = pools[stage["reps"]]
        score = verified[case]
        row = dict(
            case=case,
            run=stage["run"],
            stage=stage["stage"],
            reps=g["reps"],
            mode=stage["mode"],
            status=stage["status"],
            **{k: stage.get(k) for k in ("iterations", "budget", "primal_residual", "dual_residual")},
            **{k: score[k] for k in MEASURES},
        )
        for mode, metric in zip(MODES, METRICS, strict=True):
            best = verified[g[mode]][metric]
            row["selected_" + mode] = case == g[mode]
            row["above_best_pct_" + mode] = relative(score[metric] - best, best)
        rows.append(row)
    return rows


def has_search_inputs(stage: Row) -> bool:
    return (
        stage["outcome"] == "candidate"
        and stage["mode"] in MODES
        and all(stage.get(k) is not None for k in (*MATCH_FIELDS, "budget", "spacing"))
        and bool(stage.get("mesh"))
        and has_complete_guess(stage)
    )


def changed_factor(a: Row, b: Row) -> str | None:
    """Vary one recorded dimension. Mesh schedules can also change guard margins."""
    if any(a[k] != b[k] for k in MATCH_FIELDS):
        return None
    changes = []
    if a["guess_sha256"] != b["guess_sha256"]:
        changes.append("start")
    if a["budget"] != b["budget"]:
        changes.append("budget")
    if a["mesh"] != b["mesh"] or a["spacing"] != b["spacing"]:
        changes.append("mesh")
    return changes[0] if len(changes) == 1 else None


def endpoint_pairs(scores: list[Row], attempts: list[Row]) -> list[Row]:
    """Compare observed endpoints within a run. Count repeated law pairs once."""
    verified = verified_scores(scores)
    stages = [
        s for s in attempts if has_search_inputs(s) and case_id(s["reps"], s["sha256"]) in verified
    ]
    # Increasing budget or interval count, then stage name for different starts.
    stages.sort(key=lambda s: (s["budget"], sum(s["mesh"]), -s["spacing"], s["stage"]))
    rows = {}
    for a, b in combinations(stages, 2):
        kind = changed_factor(a, b)
        if not kind or a["sha256"] == b["sha256"]:
            continue
        x, y = (verified[case_id(s["reps"], s["sha256"])] for s in (a, b))
        key = (kind, a["mode"], *sorted((x["case"], y["case"])))
        if key in rows:
            continue
        row: Row = dict(kind=kind, reps=a["reps"], run=a["run"], mode=a["mode"], origin=a["origin"])
        for prefix, stage, score in (("a_", a, x), ("b_", b, y)):
            row[prefix + "case"] = score["case"]
            row[prefix + "intervals"] = sum(stage["mesh"])
            for field in (
                "stage",
                "iterations",
                "budget",
                "primal_residual",
                "dual_residual",
                "intervention_ok",
            ):
                row[prefix + field] = stage.get(field)
        row.update(differences(x, y, MEASURES, percentages=True))
        rows[key] = row
    return sorted(rows.values(), key=lambda r: (r["kind"], r["reps"]))


def omit_winners(groups: list[Row], scores: list[Row]) -> list[Row]:
    """Remove each selected law with all its aliases and reselect both objectives."""
    rows = []
    for g in groups:
        verified = verified_pool(scores, g["reps"])
        for excluded in representatives([g]):
            pool = [s for s in verified if s["case"] != excluded]
            row = dict(reps=g["reps"], excluded=excluded, remaining=len(pool))
            if pool:
                work, torque = winners(pool)
                row.update(work=work["case"], torque=torque["case"])
                row.update(differences(work, torque, MEASURES))
            rows.append(row)
    return rows
