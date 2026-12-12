"""Mechanical energy and joint loads from a measured trajectory."""

import numpy as np
from scipy.interpolate import CubicHermiteSpline

from pullup.model import Array, BodyParameters, PullUpModel, Trajectory, coefficients, derivative
from pullup.model.protocol import CAPS, bottom_name, top_name

from ..records import Row


def event_states(run: Trajectory, reps: int, events: dict[str, tuple[float, float]]) -> list[Row]:
    t, q, omega = run.times, run.q, run.omega
    model = PullUpModel(run.parameters)
    pose = CubicHermiteSpline(t, q, omega)
    _, gravity = coefficients(run.parameters)
    weight = sum(run.parameters.masses) * run.parameters.g
    states = []
    for i in range(1, reps + 1):
        entry = 0.0 if i == 1 else events[bottom_name(i - 1)][0]
        first, end = events[top_name(i)]
        for name, time in (("entry", entry), ("hold_start", first), ("hold_end", end)):
            q_event, omega_event = pose(time), pose(time, 1)
            potential = float(gravity @ np.sin(q_event))
            energy = model.mechanical_energy(q_event, omega_event)
            states.append(
                dict(
                    rep=i,
                    event=name,
                    t=time,
                    U_J=potential,
                    K_J=energy - potential,
                    E_J=energy,
                    com_y_m=potential / weight,
                    q=q_event,
                    omega=omega_event,
                )
            )

    return states


def motion_diagnostics(run: Trajectory, states: list[Row]) -> Row:
    t, q, omega, tau_act = run.times, run.q, run.omega, run.tau_act
    if run.cumulative_work is None or run.curve is None:
        raise ValueError("expected a measured motion with work and a control law")
    _, gravity = coefficients(run.parameters)
    weight = sum(run.parameters.masses) * run.parameters.g
    # gravity/g gives the mass-weighted lever arms of the four rods.
    # Twice differentiate sum(m_i r_i), then remove the force of gravity.
    omega_dot = derivative(np.c_[q, omega], tau_act, run.parameters)[:, 4:8]
    rx = (-np.cos(q) * omega**2 - np.sin(q) * omega_dot) @ (gravity / run.parameters.g)
    ry = (-np.sin(q) * omega**2 + np.cos(q) * omega_dot) @ (gravity / run.parameters.g) + weight
    pos, neg = run.cumulative_work[-1].sum(axis=1)
    burden = run.curve.squared_torque(0.0, float(t[-1]))
    p = run.joint_power
    surplus = {
        str(eps): np.trapezoid((np.hypot(p, eps) - abs(p)).sum(axis=1) / 2, t) for eps in (4.0, 0.8)
    }
    return dict(
        states=states,
        positive_J=pos,
        negative_J=neg,
        net_J=pos + neg,
        delta_U_J=states[-1]["U_J"] - states[0]["U_J"],
        delta_K_J=states[-1]["K_J"] - states[0]["K_J"],
        per_joint_burden=burden,
        rms_Nm=np.sqrt(burden.sum() / t[-1]),
        cap_normalized_s=float((burden / np.square(CAPS)).sum()),
        smooth_work_surplus_J=surplus,
        sampled=dict(
            peak_reaction_N=np.hypot(rx, ry).max(),
            min_vertical_N=ry.min(),
            relative_speed_deg_s=np.rad2deg(abs(run.omega_rel).max(axis=0)),
            relative_accel_deg_s2=np.rad2deg(abs(np.diff(omega_dot, axis=1)).max(axis=0)),
        ),
    )


def centre_of_mass(q: Array, body: BodyParameters) -> Array:
    """Whole-body COM in metres from the grip, for one pose or a sequence."""
    _, gravity = coefficients(body)
    lengths = gravity / (body.g * sum(body.masses))
    return np.stack((np.cos(q) @ lengths, np.sin(q) @ lengths), axis=-1)
