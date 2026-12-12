"""Course manuscript data for optimization."""

from itertools import product

import numpy as np

from ..objectives.matched import CELLS
from ..pgfplots import trace
from ..records import MODES, Row, Tables
from ..tex import COUNTS, rows, scientific
from .bounds import single_work_bound


def single_work_comparison(winner: Row) -> dict[str, str]:
    """Compare the unsmoothed, verified score with the unrounded physical bound."""
    bound = single_work_bound()
    observed = winner["positive_J"]
    if winner["reps"] != 1 or not winner["verified"] or not observed >= bound.total_J:
        raise ValueError("Expected a verified single-repetition score consistent with the work bound")
    gap = observed - bound.total_J
    return dict(
        PotentialFloor=f"{bound.potential_J:.2f}",
        UpperArmFloor=f"{np.rad2deg(bound.upper_arm_min_rad):.2f}",
        LossFloor=f"{bound.dissipation_J:.2f}",
        WorkFloor=f"{bound.total_J:.2f}",
        SingleObserved=f"{observed:.2f}",
        SingleGap=f"{gap:.2f}",
        SingleRelativeGap=f"{100 * gap / bound.total_J:.2f}",
    )


def selected_residuals(tables: Tables, pools: list[Row]) -> str:
    endpoints = {s["case"]: s for s in tables["endpoints"] if s["selected_work"] or s["selected_torque"]}
    return rows(
        [
            str(g["reps"]),
            m[0].upper(),
            g[m].split("-", 1)[1][:8],
            str(s["iterations"]),
            scientific(s["primal_residual"]),
            scientific(s["dual_residual"]),
        ]
        for g in pools
        for m in MODES
        for s in [endpoints[g[m]]]
    )


def source_comparison(tables: Tables) -> dict[str, str]:
    changes = {(r["reps"], r["trial"], r["start"], r["mode"]): r for r in tables["trial_changes"]}
    if len(changes) != 24 or any(
        not r["source_verified"] or not r["result_verified"] or r["overlap_" + r["primary"]]
        for r in changes.values()
    ):
        raise ValueError("Expected 24 verified source comparisons with disjoint primary cost ranges")

    def change(n: int, trial: str, start: str, mode: str) -> str:
        return f"{changes[n, trial, start, mode]['primary_change_pct']:+.2f}"

    sample = changes[1, "baseline", "torque", "torque"]
    example = changes[10, "budget", "work", "work"]
    return dict(
        SourceChanges=rows(
            [str(n), *[change(n, test, start, mode) for test, start in CELLS for mode in MODES]]
            for n in COUNTS
        ),
        HigherCosts=str(sum(r["primary_change_pct"] > 0 for r in changes.values())),
        SourceTorque=f"{sample['source_squared_Nm2s']:.2f}",
        ResultTorque=f"{sample['result_squared_Nm2s']:.2f}",
        PlanEnd=f"{example['planned_s']:.6f}",
        MeasuredEnd=f"{example['result_finish_s']:.6f}",
        DiscreteWork=f"{example['discrete_cost']:.3f}",
        MeasuredWork=f"{example['replay_cost']:.3f}",
        WorkGap=f"{example['discrete_minus_replay']:.3f}",
        SmoothSurplus=f"{example['smooth_surplus_J']:.3f}",
        Projection=f"{example['projection_max_Nm']:.7f}",
    )


def settings_table(trials: list[Row]) -> str:
    """Extract common matched settings, including the fine mesh, from trial metadata."""
    result = []
    for single, label in ((True, "单次"), (False, "双次、十次")):
        subset = [r for r in trials if (r["reps"] == 1) == single]
        fields = (
            "clearance_m",
            "next_clock_reserve_s",
            "angle_guard_deg",
            "accel_factor",
            "slew_factor",
        )
        (settings,) = {tuple(r[k] for k in fields) for r in subset}
        clearance, reserve, guard, accel, slew = settings
        result.append(
            [
                label,
                f"{1000 * clearance:.2f}",
                f"{1000 * reserve:.0f}",
                f"{guard:.2f}",
                f"{accel:.3f}",
                f"{slew:.3f}",
            ]
        )
    return rows(result)


def solver_diagnostics(tables: Tables) -> dict[str, str]:
    trials = tables["trials"]
    if len(trials) != 24 or any(r["status"] != "Maximum_Iterations_Exceeded" for r in trials):
        raise ValueError("Solver outcomes disagree with the course manuscript")
    result = {**source_comparison(tables), "Guards": settings_table(trials)}
    changes = []
    for n, m in product(COUNTS, MODES):
        subset = {
            r["trial"]: r for r in trials if r["start"] == "work" and r["reps"] == n and r["mode"] == m
        }
        field = "work_J" if m == "work" else "torque2"
        factors = [100 * (subset[k][field] / subset["baseline"][field] - 1) for k in ("budget", "mesh")]
        changes.append(
            [
                str(n),
                m[0].upper(),
                *[f"{v:+.3f}" for v in factors],
                *[scientific(subset[k]["dual_residual"]) for k in ("baseline", "budget", "mesh")],
            ]
        )
    result["Factors"] = rows(changes)
    for name, key in (("Primal", "primal_residual"), ("Dual", "dual_residual")):
        series = []
        for j, mode in enumerate(MODES):
            data = sorted(
                (s["iteration"], s[key])
                for s in tables["iterations"]
                if s["reps"] == 10
                and s["trial"] == "budget"
                and s["start"] == "work"
                and s["mode"] == mode
            )
            if [i for i, _ in data] != list(range(801)):
                raise ValueError("Incomplete iteration trace")
            # Iteration plots use base-10 logs of positive samples, never fictitious floors.
            it, values = np.asarray([(x, np.log10(y)) for x, y in data if y > 0]).T
            series.append(trace(f"law{j}", it, values, np.array([400.0, 800.0]), bins=85))
        result[name] = "\n".join(series)
    return result
