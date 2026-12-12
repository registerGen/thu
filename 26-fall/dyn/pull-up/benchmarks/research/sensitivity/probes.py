"""Perturb one input at a time while holding the saved torque law fixed."""

from dataclasses import replace
from functools import partial
from pathlib import Path

from pullup.model import MomentCurve
from pullup.model.protocol import GRIDS, settings
from pullup.verification import actuator_extrema, forward_replay

from ..coverage.candidates import Candidate
from ..records import Row
from ..replay import map_laws

PROBES = {
    "nominal": "Nominal",
    "height_plus_1mm": "Height\n+1 mm",
    "torque_x0.999": "Torque\n×0.999",
    "leg_inertia_x1.05": "Leg inertia\n+5%",
    "caps_x0.95": "Torque caps\n−5%",
}


def probes(curve: MomentCurve, reps: int, step: float) -> list[Row]:
    """Test the first deadline and analytically check the entire saved law against reduced caps."""
    protocol, bounds = settings(1)
    p = bounds.problem
    body = replace(p.body, leg_inertia_kgm2=1.05 * p.body.leg_centroidal_inertia)
    modified = replace(bounds, problem=replace(p, body=body))
    scaled = MomentCurve(curve.times, 0.999 * curve.nodes)
    nominal = forward_replay(curve, step, bounds)
    cases = [
        ("nominal", nominal, p.task),
        ("height_plus_1mm", nominal, replace(p.task, height=p.task.height + 0.001)),
        ("torque_x0.999", forward_replay(scaled, step, bounds), p.task),
        ("leg_inertia_x1.05", forward_replay(curve, step, modified), p.task),
    ]
    rows: list[Row] = []
    for name, run, task in cases:
        event = protocol.measured_events(
            run,
            height=task.height,
            bottom=task.bottom,
        )
        rows.append(
            dict(
                probe=name,
                check="first hold only",
                step_s=step,
                passed=not event.reason and "first_top" in event.windows,
                reason=event.reason,
                first_hold_s=event.windows.get("first_top"),
                peak_m=run.max_shoulder_height,
                height_m=task.height,
                leg_inertia_kgm2=run.parameters.leg_centroidal_inertia,
            )
        )
    _, full = settings(reps)
    caps = tuple(0.95 * c for c in full.problem.caps)
    lower = replace(full, problem=replace(full.problem, caps=caps))
    limits = actuator_extrema(curve, full.problem.horizon, lower)
    margins = {
        k: min(e["lower_margin"], e["upper_margin"]) for k, e in limits.items() if k.endswith("_torque")
    }
    violated = [k for k, v in margins.items() if v < -1e-7]
    rows.append(
        dict(
            probe="caps_x0.95",
            check="all torque knots over full horizon",
            passed=not violated,
            reason=", ".join(violated),
            caps_Nm=caps,
            margins_Nm=margins,
        )
    )
    return rows


def probe_case(source: Path, law: Candidate) -> list[Row]:
    results = probes(law.curve(source), law.reps, GRIDS[1])
    return [dict(case=law.key, reps=law.reps, **r) for r in results]


def sensitivity(source: Path, laws: list[Candidate], jobs: int) -> list[Row]:
    results = map_laws(partial(probe_case, source), laws, jobs)
    return [row for rows in results for row in rows]
