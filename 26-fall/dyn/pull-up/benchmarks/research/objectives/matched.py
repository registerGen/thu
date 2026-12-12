"""Audit the declared trial cells independently of selection and solver imports."""

from collections import defaultdict
from pathlib import Path

from pullup.analysis import STUDIES

from ..archive import history
from ..records import MODES, Row, Tables, case_id, has_complete_guess, verified_scores

SIGNALS = {
    "delta_positive_J": "Work (J)",
    "delta_squared_Nm2s": "Squared torque (N² m² s)",
    "delta_finish_s": "Finish time (s)",
    "duration_Nm2s": "Duration contribution (N² m² s)",
    "intensity_Nm2s": "Intensity contribution (N² m² s)",
    "delta_peak_swing_deg_s": "Peak swing (°/s)",
    "delta_rms_swing_deg_s": "RMS swing (°/s)",
    "absorption_J": "Absorbed (J)",
    "loss_J": "Damping (J)",
    "mean_bottom_K_J": "Mean bottom kinetic energy (J)",
    "mean_bottom_U_J": "Mean bottom potential above hang (J)",
    "mean_later_work_J": "Mean later ascent work (J)",
    "shoulder_descent_absorption_J": "Shoulder absorption on descent (J)",
    "hip_descent_absorption_J": "Hip absorption on descent (J)",
    "elbow_descent_absorption_J": "Elbow absorption on descent (J)",
}


CELLS = (("baseline", "work"), ("baseline", "torque"), ("budget", "work"), ("mesh", "work"))
SHARED = (
    "seed",
    "origin",
    "reversal",
    "polish",
    "guard_mesh",
    "guard_spacing",
    "angle_guard_deg",
    "clearance_m",
    "next_clock_reserve_s",
    "accel_factor",
    "slew_factor",
    "smoothing_W",
    "limited_memory",
    "expand_graph",
    "recover_last",
    "continuation",
)
START = (
    "start",
    "source_mode",
    "parent",
    "parent_control_sha256",
    "parent_projected_sha256",
    "guess_sha256",
)


def discrepancy(a: Row, b: Row, kind: str) -> str:
    """Keep a comparison only when the recorded difference is the intended change."""
    common = (*SHARED, "reps", "run")
    for field in (*common, *(START if kind != "start" else ())):
        if a.get(field) is None or a[field] != b.get(field):
            return f"unmatched {field}"
    for r in (a, b):
        if not has_complete_guess(r):
            return "missing guess"
        if r["mode"] == "work" and r.get("work_smoothing_W") != r["smoothing_W"]:
            return "unmatched work smoothing"
        if not r.get("mesh") or not r.get("spacing") or not r.get("budget"):
            return "missing mesh or budget"
    if any(r.get("origin") != "free" or r.get("reversal") or not r.get("guard_mesh") for r in (a, b)):
        return "unexpected constraints"
    if kind == "start" and a["guess_sha256"] == b["guess_sha256"]:
        return "same initialization"
    if (a["mode"] != b["mode"]) != (kind == "objective"):
        return "wrong objective"
    factor = 2 if kind == "mesh" else 1
    if [factor * n for n in a["mesh"]] != b["mesh"] or a["spacing"] != factor * b["spacing"]:
        return "unmatched mesh"
    if a["budget"] * (2 if kind == "budget" else 1) != b["budget"]:
        return "unmatched budget"
    left, right = (dict(r.get("ipopt_options") or {}) for r in (a, b))
    if (
        left.pop("max_iter", None) != a["budget"]
        or right.pop("max_iter", None) != b["budget"]
        or left != right
    ):
        return "unmatched solver settings"
    return ""


def trial_record(
    source: Path, key: Row, stage: Row | None, verified: set[str], traces: list[Row]
) -> Row:
    if stage is None:
        return dict(**key, outcome="missing", reason="missing stage", case=None)
    row = {**key, **stage}
    row["case"] = case_id(row["reps"], row["sha256"]) if row.get("sha256") else None
    if row["outcome"] == "candidate" and row["case"] not in verified:
        row.update(outcome="failed replay", reason="independent replay failed")
    if row.get("history_sha256"):
        trace = history(source, row)
        for i, (cost, primal, dual) in enumerate(
            zip(trace["obj"], trace["inf_pr"], trace["inf_du"], strict=True)
        ):
            traces.append(
                dict(
                    **key,
                    stage=row["stage"],
                    iteration=i,
                    transcription_cost=cost,
                    primal_residual=primal,
                    dual_residual=dual,
                )
            )
    return row


def matched_pair(kind: str, label: str, a: Row, b: Row) -> Row:
    """Keep incomplete arms visible, even when no contrast can be measured."""
    if a["outcome"] == b["outcome"] == "candidate":
        reason = discrepancy(a, b, kind)
    else:
        reason = f"{a['outcome']} / {b['outcome']}"
    return dict(
        run=a["run"],
        reps=a["reps"],
        pair=f"{a['run']}/{a['reps']}/{kind}/{label}",
        kind=kind,
        label=label,
        a_case=a["case"],
        b_case=b["case"],
        a_stage=a.get("stage"),
        b_stage=b.get("stage"),
        reason=reason,
        complete=not reason,
    )


def trial_pairs(cells: dict[tuple[str, str, str], Row]) -> list[Row]:
    """Vary objective within a setting, then one setting within each objective."""
    pairs = [
        matched_pair(
            "objective",
            f"{variant}-{start}",
            cells[variant, start, "work"],
            cells[variant, start, "torque"],
        )
        for variant, start in CELLS
    ]
    for mode in MODES:
        baseline = cells["baseline", "work", mode]
        for variant, start in CELLS[1:]:
            kind = "start" if variant == "baseline" else variant
            pairs.append(matched_pair(kind, f"{kind}-{mode}", baseline, cells[variant, start, mode]))
    return pairs


def planned_trials(source: Path, manifest: Row, scores: list[Row]) -> Tables:
    """List every planned solve and both arms even if no result survived."""
    verified = set(verified_scores(scores))
    trials, comparisons, traces = [], [], []
    for run in manifest["runs"]:
        config = run["config"]
        if config.get("experiment", {}).get("profile") != "matched":
            continue
        stages = {}
        for s in run["stages"]:
            identifier = (s["reps"], s["trial"], s["start"], s["mode"])
            if identifier in stages:
                raise ValueError(f"Duplicate matched trial {identifier}")
            stages[identifier] = s
        for study in config["studies"]:
            reps = STUDIES[study]
            base = dict(run=run["name"], reps=reps)
            cells = {}
            for variant, start in CELLS:
                for mode in MODES:
                    key = dict(**base, trial=variant, start=start, mode=mode)
                    row = trial_record(
                        source, key, stages.pop((reps, variant, start, mode), None), verified, traces
                    )
                    cells[variant, start, mode] = row
                    trials.append(row)

            comparisons.extend(trial_pairs(cells))
        if stages:
            raise ValueError(f"Unexpected matched trial {next(iter(stages))}")
    return dict(trials=trials, matched_pairs=comparisons, iterations=traces)


def stability(balances: list[Row], pairs: list[Row] | None = None) -> list[Row]:
    """Check the sign of the objective contrast across starts and refinements."""
    pools: dict[tuple[str, int], dict[str, Row]] = defaultdict(dict)
    for row in balances:
        if row["kind"] == "objective":
            pools[row["run"], row["reps"]][row["label"]] = row
    for pair in pairs or []:
        pools.setdefault((pair["run"], pair["reps"]), {})
    blocked = {(r["run"], r["reps"], r["kind"]) for r in pairs or [] if not r["complete"]}
    results = []
    for (run, reps), rows in pools.items():
        for metric in SIGNALS:
            if not rows and reps == 1 and (metric.startswith("mean_") or "descent" in metric):
                continue
            if rows and metric not in next(iter(rows.values())):
                continue
            evidence: Row = dict(run=run, reps=reps, metric=metric)
            signs = {}
            spans = []
            for label, row in rows.items():
                kind = "start" if label == "baseline-torque" else label.split("-")[0]
                if (run, reps, kind) in blocked:
                    continue
                lo, hi = row["min_" + metric], row["max_" + metric]
                spans.append(hi - lo)
                signs[label] = 1 if lo > 0 else -1 if hi < 0 else 0
                evidence[label] = row[metric]
            reference = signs.get("baseline-work")
            changes = [k for k, v in signs.items() if v and reference and v != reference]
            if changes:
                verdict = "reversal with " + ", ".join(changes)
            elif len(signs) != len(CELLS) or 0 in signs.values():
                verdict = "unresolved"
            else:
                verdict = "consistently higher" if reference == 1 else "consistently lower"
            results.append(
                dict(**evidence, verdict=verdict, observed=len(signs), max_span=max(spans, default=None))
            )
    return results
