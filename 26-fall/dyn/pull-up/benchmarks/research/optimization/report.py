"""Findings and Markdown for optimization."""

from ..objectives.ranking import representatives
from ..presentation import changes, format_value, label, plot, pool_label, table, termination
from ..records import SWING_METRICS, Row, Tables
from .bounds import single_work_bound


def optimization_finding(g: Row, pairs: list[Row], omissions: list[Row]) -> Row:
    pool = [p for p in pairs if p["reps"] == g["reps"]]
    counts = {k: sum(p["kind"] == k for p in pool) for k in ("budget", "mesh", "start")}
    tests = [o for o in omissions if o["reps"] == g["reps"] and o["remaining"]]
    faster = sum(
        all(o["delta_" + k] > 0 and not o["overlap_" + k] for k in SWING_METRICS) for o in tests
    )
    return dict(
        topic="optimization",
        reps=g["reps"],
        cases=representatives([g]),
        evidence=["attempts", "endpoints", "optimization_pairs", "omissions", "scores"],
        pairs=counts,
        omissions=len(tests),
        faster_after_omission=faster,
        observation=(
            f"After omitting one winner, T had higher peak and RMS swing speeds with disjoint "
            f"replay ranges in {faster} of {len(tests)} repeat selections."
            if tests
            else "No alternative control remained after omitting the winner."
        ),
        limit="Related search endpoints and reselected controls cannot establish local or global optimality.",
    )


def trace_groups(tables: Tables) -> dict[tuple[str, int], list[Row]]:
    grouped = {}
    for row in tables["iterations"]:
        grouped.setdefault((row["run"], row["reps"]), []).append(row)
    return grouped


def search_setting_changes(tests: list[Row], observed: dict[str, Row]) -> list[str]:
    """Keep the objective fixed while changing the start, budget or mesh."""
    return [
        "### What changes within one objective?",
        "Each change is relative to the baseline from W. Start switches to T. The letter "
        "in this table identifies the objective held fixed. The [comparison ledger]"
        "(evidence/decomposition.json) includes the minimum and maximum differences across "
        "grids, with [joint and phase](evidence/joint_changes.json) and "
        "[bottom and ascent](evidence/ascent_changes.json) details.",
        table(
            "Run|Reps × objective · test|Δwork (J)|Δtorque² (N² m² s)|Δtime (s)|ΔRMS swing (°/s)|Δabsorption (J)|Δloss (J)|Coverage",
            (
                [
                    r["run"],
                    label(r),
                    *changes(
                        observed.get(r["pair"], {}),
                        "delta_positive_J",
                        "delta_squared_Nm2s",
                        "delta_finish_s",
                        "delta_rms_swing_deg_s",
                        "absorption_J",
                        "loss_J",
                    ),
                    r["reason"] or "verified",
                ]
                for r in tests
                if r["kind"] != "objective"
            ),
        ),
    ]


def trial_diagnostics(tables: Tables) -> list[str]:
    if not tables["trials"]:
        return []
    trials = tables["trials"]
    changes = [r for r in tables["trial_changes"] if r.get("primary_change_pct") is not None]
    higher = sum(r["primary_change_pct"] > 0 for r in changes)
    overlaps = sum(r["overlap_" + r["primary"]] for r in changes)
    result = [
        "### Matched study diagnostics",
        f"Among {len(changes)} of {len(trials)} trials with a comparable source, "
        f"{higher} returned a higher primary cost on the finest grid. "
        f"Primary cost ranges overlap in {overlaps} comparisons. "
        "The [source comparison](evidence/trial_changes.csv) scores the starting law "
        "and the result by physical replay. The reconstructed initial guess can violate "
        "the tighter collocation bounds. Within-pair ordering does not imply improvement "
        "over the source.",
        "IPOPT objective values depend on scaling and work smoothing. Compare their "
        "histories within each mode. Only the physical replay supplies the reported "
        "costs. Projection shows the largest moment correction in N m. A missing "
        "history is marked separately from the solver outcome.",
        table(
            "Run|Reps|Start|Setting|Solve|Outcome|IPOPT|Iterations / budget|Objective|Primal|Dual|Projection|Trace",
            (
                [
                    r["run"],
                    str(r["reps"]),
                    r["start"],
                    r["trial"],
                    r["mode"],
                    r["outcome"],
                    termination(r.get("status", "—")),
                    f"{r.get('iterations', '—')} / {r.get('budget', '—')}",
                    *[
                        format_value(r.get(k))
                        for k in (
                            "transcription_cost",
                            "primal_residual",
                            "dual_residual",
                            "projection_max_Nm",
                        )
                    ],
                    "saved" if r.get("history_sha256") else "missing",
                ]
                for r in trials
            ),
        ),
        "See [trials](evidence/trials.json) for ancestry and reasons for exclusion. "
        "The [iteration table](evidence/iterations.json) starts at IPOPT iteration zero. "
        "Residual axes use a logarithmic scale for positive values.",
    ]
    for i, ((run, reps), _) in enumerate(trace_groups(tables).items(), 1):
        result.extend(
            [f"#### {run} · {reps} rep(s)", plot(f"iterations-{i}", "Objectives and residual histories")]
        )
    return result


def iterations(row: Row, prefix: str = "") -> str:
    count, budget = row[prefix + "iterations"], row[prefix + "budget"]
    return f"{count if count is not None else '—'} / {budget or '—'}"


def change(row: Row, field: str, prefix: str = "delta_") -> str:
    value = row.get(prefix + field)
    if value is None:
        return "—"
    return f"{value:+.3f}" + (" ≈" if row["overlap_" + field] else "")


def endpoint_comparisons(pairs: list[Row]) -> list[str]:
    if not pairs:
        return ["No verified pair differed in just one recorded factor."]
    rows = []
    for i, p in enumerate(pairs, 1):
        missed = any(p[k] is False for k in ("a_intervention_ok", "b_intervention_ok"))
        rows.append(
            [
                str(i) + (" †" if missed else ""),
                pool_label(p),
                p["mode"],
                p["kind"],
                iterations(p, "a_") + " → " + iterations(p, "b_"),
                f"{p['a_intervals']} → {p['b_intervals']}",
                *[
                    format_value(p["a_" + k]) + " → " + format_value(p["b_" + k])
                    for k in ("primal_residual", "dual_residual")
                ],
            ]
        )
    modes = ", ".join(sorted({p["mode"] for p in pairs}))
    return [
        f"The {len(pairs)} pairs cover {modes} searches. "
        "A dagger marks a pair where at least one endpoint missed an additional hip target. "
        "The comparison applies to the nominal task.",
        table("Pair|Pool|Search|Change|Iterations / budget|Intervals|Primal|Dual", rows),
        "Changes are second minus first, with percentages relative to the first. "
        "≈ marks touching or overlapping replay ranges. The [paired measurements]"
        "(evidence/optimization_pairs.csv) identify each stage and control.",
        plot("optimization", "Changes in costs and swing by pair number"),
        table(
            "Pair|ΔW (%)|ΔT (%)|Δpeak (°/s)|ΔRMS (°/s)",
            (
                [
                    str(i),
                    change(p, "positive_J", "percent_"),
                    change(p, "squared_Nm2s", "percent_"),
                    *[change(p, k) for k in SWING_METRICS],
                ]
                for i, p in enumerate(pairs, 1)
            ),
        ),
    ]


def convergence(endpoints: list[Row]) -> str:
    solved = [r for r in endpoints if r["status"] != "reconstructed"]
    if not solved:
        return "No solver endpoints accompanied the verified laws."
    successes = [r for r in solved if r["status"] in ("Solve_Succeeded", "Solved_To_Acceptable_Level")]
    summary = (
        f"IPOPT reported success or acceptable convergence for {len(successes)} of {len(solved)} "
        "eligible solver stages with verified controls, counting aliases."
    )
    if len(successes) == 1:
        r = successes[0]
        gap = r.get("above_best_pct_" + r["mode"])
        if gap is not None:
            summary += (
                f" The replayed {r['mode']} score for {r['stage']} was "
                f"{gap:.2f}% above the lowest observed score in its pool."
            )
    return summary


def optimization(names: dict[str, str], tables: Tables) -> list[str]:
    selected = []
    winners = [r for r in tables["endpoints"] if r["case"] in names]
    for r in sorted(winners, key=lambda r: (r["reps"], not r["selected_work"])):
        solved = r["status"] != "reconstructed"
        selected.append(
            [
                names[r["case"]],
                r["mode"] if solved else "—",
                termination(r["status"]),
                iterations(r) if solved else "—",
                format_value(r["primal_residual"]),
                format_value(r["dual_residual"]),
            ]
        )
    tests = [f for f in tables["findings"] if f["topic"] == "optimization"]
    bound = single_work_bound()
    return [
        "## 8. How well optimized are the motions?",
        "Each row shows the actual search objective and the last IPOPT constraint violation "
        "(primal) and stationarity diagnostic (dual) for the discretized problem. These "
        "precede control projection and independent replay. Dashes mark missing data. "
        "A feasibility search gives no "
        "stationarity evidence for W or T. A reconstruction adds no solver evidence.",
        table("Law|Search|Status|Iterations / budget|Primal|Dual", selected),
        convergence(tables["endpoints"]),
        "The [stage endpoints](evidence/endpoints.json) give both replayed costs and their "
        "percentages above the best observed values. The original archive has only final "
        "diagnostics. These residuals cannot tell us how far a motion is from a local minimum.",
        "For a single repetition from rest, the shoulder crossing requires at least "
        f"about {bound.potential_J:.2f} J of potential energy gain. The time limit and "
        f"joint angles imply at least about {bound.dissipation_J:.2f} J of elbow and shoulder "
        f"damping loss. Together they give a positive work lower bound of approximately "
        f"{bound.total_J:.2f} J (course report, Appendix C). This bound cannot be multiplied "
        "by the repetition count because later ascents can start with mechanical energy "
        "carried through the bottom.",
        *trial_diagnostics(tables),
        "### Other archived search comparisons",
        "Pairs match run, task, search objective, origin, seed and stage flags. Exactly one "
        "recorded factor changes among budget, mesh schedule and initial guess. Mesh schedules "
        "can also change guard margins. Different starts are ordered by stage name. Rows "
        "can share endpoints. Missing comparisons leave the effect open.",
        *endpoint_comparisons(tables["optimization_pairs"]),
        "### Does the swing comparison depend on one control?",
        "Omit each winner with all its aliases, then select both minima again from the "
        "remaining pool. Differences are T minus W. The routes can share ancestors, so "
        "these checks measure dependence on the observed pool.",
        table(
            "Omitted|Remaining|New W (SHA)|New T (SHA)|Δpeak (°/s)|ΔRMS (°/s)",
            (
                [
                    names[o["excluded"]],
                    str(o["remaining"]),
                    *[o[k].split("-", 1)[1][:10] if o["remaining"] else "—" for k in ("work", "torque")],
                    *[change(o, k) for k in SWING_METRICS],
                ]
                for o in tables["omissions"]
            ),
        ),
        f"T retained higher peak and RMS speeds with disjoint replay ranges in "
        f"{sum(f['faster_after_omission'] for f in tests)} of "
        f"{sum(f['omissions'] for f in tests)} repeat selections."
        if any(f["omissions"] for f in tests)
        else "No alternative controls were available.",
    ]
