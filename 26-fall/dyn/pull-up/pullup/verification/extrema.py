"""Continuous extrema, including one-sided accelerations at actuator bends."""

import numpy as np
from scipy.interpolate import CubicHermiteSpline, PPoly

from pullup.model import (
    ANATOMICAL_NAMES,
    Array,
    BodyParameters,
    MomentCurve,
    MotionBounds,
    Trajectory,
    anatomical_angles,
    arm_components,
    coefficients,
    derivative,
    generalized_forces,
    net_moments,
)
from pullup.model.events import finite_roots
from pullup.records import Extrema, Extremum


def jerk(q: Array, omega: Array, omega_dot: Array, tau_act_dot: Array, body: BodyParameters) -> Array:
    """Differentiate M(q) omega_dot = Q - C(q,omega) - G(q) with one-sided control slopes."""
    coeff, gravity = coefficients(body)
    delta = q[:, :, None] - q[:, None, :]
    delta_omega = omega[:, :, None] - omega[:, None, :]
    mass = coeff * np.cos(delta)
    coupling = coeff * np.sin(delta)
    # For constant viscous coefficients, the torque derivative is tau_act_dot - B D omega_dot.
    forces = generalized_forces(net_moments(tau_act_dot, omega_dot, body))
    rhs = forces + gravity * np.sin(q) * omega
    rhs -= (
        mass * delta_omega * omega[:, None, :] ** 2 + coupling * (2 * omega * omega_dot)[:, None, :]
    ).sum(axis=2)
    rhs += (coupling * delta_omega * omega_dot[:, None, :]).sum(axis=2)
    return np.linalg.solve(mass, rhs[:, :, None])[:, :, 0]


def sided_spline(t: Array, values: Array, left: Array, right: Array) -> PPoly:
    """Cubic with separate left and right derivatives for every smooth interval."""
    dt = np.diff(t)
    secant = np.diff(values) / dt
    return PPoly(
        np.array(
            [
                (left + right - 2 * secant) / dt**2,
                (3 * secant - 2 * left - right) / dt,
                left,
                values[:-1],
            ]
        ),
        t,
    )


def extremum(t: Array, y: Array, lower: float, upper: float, unit: str) -> Extremum:
    i, j = np.argmin(y), np.argmax(y)
    return Extremum(
        unit=unit,
        minimum=float(y[i]),
        maximum=float(y[j]),
        minimum_time_s=float(t[i]),
        maximum_time_s=float(t[j]),
        lower_margin=float(y[i] - lower),
        upper_margin=float(upper - y[j]),
    )


def spline_extrema(f: PPoly, end: float, lower: float, upper: float, unit: str) -> Extremum:
    times = np.r_[f.x[f.x < end], finite_roots(f.derivative(), end), end]
    return extremum(times, np.asarray(f(times), dtype=float), lower, upper, unit)


def actuator_extrema(
    curve: MomentCurve, end: float, bounds: MotionBounds, *, start: float = 0.0
) -> Extrema:
    caps, slew = bounds.problem.caps, bounds.slew
    knots = np.unique(np.r_[start, curve.times[(curve.times > start) & (curve.times < end)], end])
    nodes = curve.at(knots)
    slopes = np.diff(nodes, axis=0) / np.diff(knots)[:, None] if len(knots) > 1 else np.zeros((1, 3))
    rows: Extrema = {}
    for i, name in enumerate(("elbow", "shoulder", "hip")):
        rows[name + "_torque"] = extremum(knots, nodes[:, i], -caps[i], caps[i], "N m")
        rows[name + "_slew"] = extremum(knots[: len(slopes)], slopes[:, i], -slew[i], slew[i], "N m/s")
    return rows


def kinematic_extrema(run: Trajectory, curve: MomentCurve, end: float, limits: MotionBounds) -> Extrema:
    q, omega, t = run.q, run.omega, run.times
    angles = np.column_stack((anatomical_angles(q), q[:, 0] + np.pi / 2))
    omega_rel = run.omega_rel
    # Hip flexion has the opposite sign to the distal relative angle.
    rates = np.c_[omega_rel[:, :2], -omega_rel[:, 2], omega[:, 2], omega[:, 0]]
    rows: Extrema = {}
    bounds = [*limits.angles_deg, (-limits.forearm, limits.forearm)]
    for i, name in enumerate((*ANATOMICAL_NAMES, "forearm_tilt")):
        f = CubicHermiteSpline(t, np.rad2deg(angles[:, i]), np.rad2deg(rates[:, i]))
        rows[name] = spline_extrema(f, end, bounds[i][0], bounds[i][1], "deg")
    omega_dot = derivative(np.c_[q, omega], curve.at(t), run.parameters)[:, 4:]
    indices = np.searchsorted(curve.times, t[:-1], side="right") - 1
    slopes = np.diff(curve.nodes, axis=0) / np.diff(curve.times)[:, None]
    tau_act_dot = np.zeros((len(t) - 1, 3))
    inside = (indices >= 0) & (indices < len(slopes))
    tau_act_dot[inside] = slopes[indices[inside]]
    j0 = arm_components(jerk(q[:-1], omega[:-1], omega_dot[:-1], tau_act_dot, run.parameters))
    j1 = arm_components(jerk(q[1:], omega[1:], omega_dot[1:], tau_act_dot, run.parameters))
    speed, acc = np.rad2deg(arm_components(omega)), np.rad2deg(arm_components(omega_dot))
    for i, name in enumerate(("forearm", "upper_arm", "elbow_relative")):
        f = CubicHermiteSpline(t, speed[:, i], acc[:, i])
        rows[name + "_speed"] = spline_extrema(f, end, -limits.speed[i], limits.speed[i], "deg/s")
        f = sided_spline(t, acc[:, i], np.rad2deg(j0[:, i]), np.rad2deg(j1[:, i]))
        rows[name + "_acceleration"] = spline_extrema(
            f, end, -limits.acceleration[i], limits.acceleration[i], "deg/s²"
        )
    return rows
