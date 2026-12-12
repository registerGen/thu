"""Measure sustained elbow and hip onsets from replayed motion."""

from typing import TypedDict

import numpy as np
from scipy.interpolate import CubicHermiteSpline

from pullup.model import Trajectory
from pullup.model.events import finite_roots


class ReversalTiming(TypedDict):
    reversal: bool
    hip_5deg_s: float | None
    elbow_5deg_s: float | None
    elbow_15deg_s: float | None
    recovery_before_main_deg: float | None


def reversal_timing(run: Trajectory) -> ReversalTiming:
    t = run.times

    omega_rel = run.omega_rel
    # Hip flexion is q3 - q4, while the elbow angle is q2 - q1.
    hip = CubicHermiteSpline(t, np.rad2deg(run.q[:, 2] - run.q[:, 3]), np.rad2deg(-omega_rel[:, 2]))
    elbow = CubicHermiteSpline(t, np.rad2deg(run.q[:, 1] - run.q[:, 0]), np.rad2deg(omega_rel[:, 0]))

    def onset(f: CubicHermiteSpline, threshold: float, both_signs: bool) -> float | None:
        levels = (-threshold, threshold) if both_signs else (threshold,)
        roots = np.unique(np.concatenate((t, *[f.solve(y, extrapolate=False) for y in levels])))
        roots = roots[np.isfinite(roots)]
        start = None
        for a, b in zip(roots[:-1], roots[1:]):
            value = float(f((a + b) / 2))
            # A touch or a constant segment at equality does not interrupt
            # an inclusive run. Allow roundoff converting radians to degrees.
            if (abs(value) if both_signs else value) < threshold - 16 * np.spacing(threshold):
                start = None
            elif start is None:
                start = float(a)
            if start is not None and b - start >= 0.05 - 8 * np.spacing(t[-1]):
                return start
        return None

    hip_on, elbow_on, main = onset(hip, 5.0, True), onset(elbow, 5.0, True), onset(elbow, 15.0, False)
    recovery = None
    if main is not None:
        points = np.unique(np.r_[t[0], finite_roots(hip.derivative(), main), main])
        values = hip(points)
        minima = np.minimum.accumulate(values)
        if np.any(minima <= -8.0):
            recovery = float((values - minima)[minima <= -8.0].max())
    verified = (
        hip_on is not None
        and elbow_on is not None
        and elbow_on - hip_on >= 0.07
        and recovery is not None
        and recovery >= 4.0
    )
    return ReversalTiming(
        reversal=verified,
        hip_5deg_s=hip_on,
        elbow_5deg_s=elbow_on,
        elbow_15deg_s=main,
        recovery_before_main_deg=recovery,
    )
