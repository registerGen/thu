"""Bilateral joint scores from launch through measured final hold completion.

For each aggregate joint, P = torque * (distal rate - proximal rate).
Integrate max(P,0) and min(P,0) separately before summing over joints.
Their sum is net work and their difference absolute work (J). I2 integrates
the squared aggregate torques ((N m)^2 s), without per-side normalization.
"""

import numpy as np
from scipy.interpolate import CubicHermiteSpline

from .control import MomentCurve
from .mechanics import PullUpModel, dissipated_power
from .simulation import Trajectory


def work_spline(run: Trajectory) -> CubicHermiteSpline:
    if run.cumulative_work is None:
        raise ValueError("phase costs require signed work integrated with the dynamics")
    p = run.joint_power
    return CubicHermiteSpline(
        run.times, run.cumulative_work, np.stack((np.maximum(p, 0), np.minimum(p, 0)), axis=1)
    )


def dissipation_spline(run: Trajectory) -> CubicHermiteSpline:
    """Use the same measured endpoints as the signed work integrals."""
    if run.cumulative_dissipation is None:
        raise ValueError("Motion requires integrated dissipation")
    return CubicHermiteSpline(
        run.times, run.cumulative_dissipation, dissipated_power(run.omega, run.parameters)
    )


def phase_rows(
    run: Trajectory, curve: MomentCurve, intervals: list[tuple[str, float, float]]
) -> list[dict[str, float | str]]:
    cumulative = work_spline(run)
    loss = dissipation_spline(run)
    pose = CubicHermiteSpline(run.times, run.q, run.omega)
    model = PullUpModel(run.parameters)
    rows: list[dict[str, float | str]] = []
    for label, lo, hi in intervals:
        if not (run.times[0] <= lo <= hi <= run.times[-1]):
            raise ValueError("phase interval must lie within the measured trajectory")
        pos, neg = cumulative(hi) - cumulative(lo)
        dissipated = loss(hi) - loss(lo)
        i2 = curve.squared_torque(lo, hi)
        delta_energy = model.mechanical_energy(pose(hi), pose(hi, 1)) - model.mechanical_energy(
            pose(lo), pose(lo, 1)
        )
        excess = float(pos.sum() + neg.sum() - delta_energy)
        row: dict[str, float | str] = dict(
            phase=label,
            begin_s=lo,
            end_s=hi,
            duration_s=hi - lo,
            energy_change_J=delta_energy,
            work_minus_energy_J=excess,
            dissipated_J=float(dissipated.sum()),
            energy_residual_J=excess - float(dissipated.sum()),
            positive_J=float(pos.sum()),
            negative_J=float(neg.sum()),
            net_J=float(pos.sum() + neg.sum()),
            absolute_J=float(pos.sum() - neg.sum()),
            squared_Nm2s=float(i2.sum()),
        )
        for i, joint in enumerate(("elbow", "shoulder", "hip")):
            row.update(
                {
                    f"{joint}_positive_J": pos[i],
                    f"{joint}_dissipated_J": dissipated[i],
                    f"{joint}_negative_J": neg[i],
                    f"{joint}_squared_Nm2s": i2[i],
                }
            )
        rows.append(row)
    return rows
