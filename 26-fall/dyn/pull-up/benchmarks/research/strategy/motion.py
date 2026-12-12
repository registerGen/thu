"""Measure relative leg speed, absolute tilt and joint timing through completion."""

import numpy as np
from scipy.interpolate import CubicHermiteSpline

from pullup.model import Trajectory
from pullup.model.events import finite_roots
from pullup.verification.timing import reversal_timing

from ..records import Row


def swing_metrics(run: Trajectory) -> dict[str, float]:
    """Measure the magnitude of leg angular velocity relative to the trunk."""
    t, q = run.times, run.q
    omega_rel_h = CubicHermiteSpline(t, q[:, 3] - q[:, 2], run.omega_rel[:, 2]).derivative()
    critical = finite_roots(omega_rel_h.derivative(), float(t[-1]))
    peak = np.max(np.abs(omega_rel_h(np.r_[t, critical])))

    # Squared rate is quartic on each interval. Three-point Gauss quadrature
    # integrates it exactly, including on short intervals at control knots.
    nodes, weights = np.polynomial.legendre.leggauss(3)
    half = np.diff(t) / 2
    samples = t[:-1, None] + half[:, None] * (1 + nodes)
    integral = np.sum(half * np.sum(omega_rel_h(samples) ** 2 * weights, axis=1))
    rms = np.sqrt(integral / (t[-1] - t[0]))
    return dict(peak_swing_deg_s=float(np.rad2deg(peak)), rms_swing_deg_s=float(np.rad2deg(rms)))


def posture_and_timing(run: Trajectory) -> Row:
    q, omega, t = run.q, run.omega, run.times
    tilt = CubicHermiteSpline(t, np.rad2deg(q[:, 3] + np.pi / 2), np.rad2deg(omega[:, 3]))
    values = tilt(np.r_[0.0, finite_roots(tilt.derivative(), float(t[-1])), t[-1]])
    lo, hi = float(values.min()), float(values.max())
    return dict(
        leg_min_deg=lo, leg_max_deg=hi, peak_tilt_deg=max(abs(lo), abs(hi)), **reversal_timing(run)
    )


def bottom_metrics(states: list[Row], events: list[Row]) -> list[Row]:
    """Every entry after launch is the bottom of the previous repetition."""
    rows = []
    for state, event in zip(states, events, strict=True):
        if event["event"] != "entry" or event["rep"] == 1:
            continue
        trunk, leg = np.rad2deg(state["q"][2:] + np.pi / 2)
        rows.append(
            dict(
                case=event["case"],
                after_rep=event["rep"] - 1,
                time_s=event["time_s"],
                shoulder_rise_m=event["shoulder_rise_m"],
                elbow_deg=event["elbow_deg"],
                trunk_deg=trunk,
                leg_deg=leg,
                swing_deg_s=event["swing_deg_s"],
            )
        )
    return rows
