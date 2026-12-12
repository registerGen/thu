"""Segment energy and power in the bar-fixed inertial frame.

Joint order follows the chain from the bar. A positive reaction power enters
the distal body and leaves the proximal body at the same material point.
An actuator applies equal and opposite torques at different angular rates.
"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.interpolate import CubicHermiteSpline

from pullup.model import Array, BodyParameters, Trajectory, derivative, passive_moments, relative_rates
from pullup.storage import save_npz

from ..records import JOINTS, Intervals, Row

SEGMENTS = ("forearm", "upper_arm", "trunk", "legs")


def side_power(tau: Array, omega: Array) -> tuple[Array, Array]:
    return -tau * omega[:, :-1], tau * omega[:, 1:]


def distribute(proximal: Array, distal: Array) -> Array:
    """Assign the two sides of each joint to the four rigid bodies."""
    return np.pad(proximal, ((0, 0), (0, 1))) + np.pad(distal, ((0, 0), (1, 0)))


@dataclass(frozen=True)
class Balance:
    translational: Array
    rotational: Array
    potential: Array
    reactions: Array
    reaction_power: Array
    active_proximal: Array
    active_distal: Array
    passive_proximal: Array
    passive_distal: Array

    @property
    def energy(self) -> Array:
        return self.translational + self.rotational + self.potential

    @property
    def power(self) -> Array:
        transfer = self.reaction_power[:, 1:]
        return distribute(
            self.active_proximal + self.passive_proximal - transfer,
            self.active_distal + self.passive_distal + transfer,
        )


def balance(body: BodyParameters, q: Array, omega: Array, tau_act: Array) -> Balance:
    """Recover force on each distal subchain by summing m(a − g) from the legs up."""
    omega_dot = derivative(np.column_stack((q, omega)), tau_act, body)[:, 4:8]
    n = np.stack((np.cos(q), np.sin(q)), axis=-1)
    e = np.stack((-np.sin(q), np.cos(q)), axis=-1)
    n_dot = e * omega[:, :, None]
    n_ddot = e * omega_dot[:, :, None] - n * (omega**2)[:, :, None]
    l1, l2, l3, _ = body.lengths
    # The shoulder is d below the upper end of the trunk.
    offsets = np.array([l1, l2, l3 - body.d, 0.0])
    centers = np.array([l1 / 2, l2 / 2, l3 / 2 - body.d, body.leg_center_m])
    joint_offsets = np.tril(np.tile(offsets, (4, 1)), -1)
    h_com = joint_offsets + np.diag(centers)
    m = np.array(body.masses)
    inertia = m * np.square(body.lengths) / 12
    inertia[3] = body.leg_centroidal_inertia
    # Column order is O, A, B, D. The fixed grip contributes zero power.
    r_dot_joint = joint_offsets @ n_dot
    r_com = h_com @ n
    r_dot_com = h_com @ n_dot
    r_ddot_com = h_com @ n_ddot
    tau_damp = passive_moments(omega, body)
    force = m[None, :, None] * (r_ddot_com + np.array([0.0, body.g]))
    reactions = np.cumsum(force[:, ::-1], axis=1)[:, ::-1]
    return Balance(
        0.5 * m * np.sum(r_dot_com**2, axis=2),
        0.5 * inertia * omega**2,
        m * body.g * r_com[:, :, 1],
        reactions,
        np.sum(reactions * r_dot_joint, axis=2),
        *side_power(tau_act, omega),
        *side_power(tau_damp, omega),
    )


def integrate(
    run: Trajectory, intervals: Intervals, history: Path | None = None
) -> tuple[list[Row], Row]:
    """Composite Simpson quadrature, split at every knot and measured event."""
    if run.curve is None:
        raise ValueError("Segment analysis requires the original control")
    knots = run.curve.times
    edges = np.unique(
        np.r_[
            run.times,
            knots[(knots > run.times[0]) & (knots < run.times[-1])],
            [t for _, lo, hi in intervals for t in (lo, hi)],
        ]
    )
    if edges[0] != run.times[0] or edges[-1] != run.times[-1]:
        raise ValueError("Energy interval exceeds measured motion")
    pose = CubicHermiteSpline(run.times, run.q, run.omega)
    t = np.empty(2 * len(edges) - 1)
    t[::2] = edges
    t[1::2] = (edges[:-1] + edges[1:]) / 2
    omega = np.asarray(pose(t, 1), dtype=float)
    tau_act = run.curve.at(t)
    omega_rel = relative_rates(omega)
    state = balance(run.parameters, np.asarray(pose(t), dtype=float), omega, tau_act)

    def integral(power: Array) -> Array:
        area = np.diff(edges)[:, None] * (power[:-1:2] + 4 * power[1::2] + power[2::2]) / 6
        return np.vstack((np.zeros(area.shape[1]), np.cumsum(area, axis=0)))

    components = dict(
        reaction=state.reaction_power[:, 1:],
        active_proximal=state.active_proximal,
        active_distal=state.active_distal,
        passive_proximal=state.passive_proximal,
        passive_distal=state.passive_distal,
    )
    rate_squared = integral(omega_rel**2)
    work = {name: integral(power) for name, power in components.items()}
    energy = state.energy[::2]
    residual = energy - energy[0] - integral(state.power)
    if history is not None:
        save_npz(
            history,
            t=edges,
            torque_Nm=tau_act[::2],
            relative_rad_s=omega_rel[::2],
            power_W=(tau_act * omega_rel)[::2],
            translational_J=state.translational[::2],
            rotational_J=state.rotational[::2],
            potential_J=state.potential[::2],
            reaction_N=state.reactions[::2],
            segment_power_W=state.power[::2],
            residual_J=residual,
            **{k + "_W": v[::2] for k, v in components.items()},
        )
    rows: list[Row] = []
    for label, lo, hi in intervals:
        i, j = edges.searchsorted([lo, hi])
        row: Row = dict(phase=label)
        if hi > lo:
            rms = np.sqrt(np.maximum(0, rate_squared[j] - rate_squared[i]) / (hi - lo))
            for joint, value in zip(JOINTS, rms, strict=True):
                row[joint + "_rms_deg_s"] = float(np.rad2deg(value))
        for name, values in work.items():
            for joint, value in zip(JOINTS, values[j] - values[i], strict=True):
                row[f"{joint}_{name}_J"] = float(value)
        for segment, delta, error in zip(
            SEGMENTS, energy[j] - energy[i], residual[j] - residual[i], strict=True
        ):
            row[f"{segment}_delta_J"] = float(delta)
            row[f"{segment}_residual_J"] = float(error)
        rows.append(row)
    return rows, dict(
        max_segment_residual_J=float(np.max(np.abs(residual))),
        max_total_residual_J=float(np.max(np.abs(residual.sum(axis=1)))),
    )
