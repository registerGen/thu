"""Independent DOP853 replay, measured prefix and lightweight stage screens."""

from collections.abc import Callable, Sequence
from functools import partial

import numpy as np
from numpy.typing import ArrayLike
from scipy.interpolate import CubicHermiteSpline

from pullup.model import Array, MomentCurve, MotionBounds, PullUpModel, Trajectory, simulate
from pullup.model.events import finite_roots
from pullup.model.metrics import dissipation_spline, work_spline
from pullup.records import (
    CompletionRule,
    MeasuredReplay,
    MeasuredVerification,
    Replay,
    ReplayStatus,
    Verification,
    VerificationStatus,
)

from .extrema import actuator_extrema, kinematic_extrema


def replay_grids[T, M](steps: Sequence[float], fn: Callable[[float], tuple[T, M]]) -> tuple[list[T], M]:
    """Measure each grid in order, retaining only the last trajectory."""
    if len(steps) == 0:
        raise ValueError("at least one replay grid is required")
    rows = [fn(step)[0] for step in steps[:-1]]
    last, motion = fn(steps[-1])
    return [*rows, last], motion


def first_hold(
    times: Array, height: Array, rate: Array, duration: float, deadline: float
) -> tuple[float, float] | None:
    """First positive run on the cubic Hermite height reconstruction, including tangencies.

    The start time is the infimum of a positive interval. At completion the height
    must still be positive. A height tolerance detects stationary touches.
    Endpoint comparisons allow four floating-point spacings in time.
    """
    h = CubicHermiteSpline(times, height, rate)
    end = min(times[-1], deadline)
    if end < times[0]:
        return None
    critical = finite_roots(h.derivative(), end)
    root_roundoff = 8 * np.finfo(float).eps * max(1.0, np.max(np.abs(height)))
    touches = critical[np.abs(h(critical)) <= root_roundoff]
    zeros = np.unique(np.r_[finite_roots(h, end), touches, times[(height == 0.0) & (times <= end)]])
    bounds = np.unique(np.r_[times[0], zeros, end])
    for left, right in zip(bounds[:-1], bounds[1:]):
        finish = left + duration
        roundoff = 4 * np.spacing(abs(right))
        if h((left + right) / 2) <= 0 or finish > right + roundoff:
            continue
        if finish >= right - roundoff and (right != end or h(end) <= 0 or right in zeros):
            continue
        return float(left), float(min(finish, end))
    return None


def full_curve(t: Array, tau_act: Array, bounds: MotionBounds) -> MomentCurve:
    horizon = bounds.problem.horizon
    if t[-1] >= horizon:
        return MomentCurve(t, tau_act)
    # Release at or below the specified slew, continuing as far as the deadline allows.
    duration = np.max(np.abs(tau_act[-1]) / bounds.slew)
    release = min(t[-1] + duration, horizon)
    tail = np.unique([release, horizon])
    tail = tail[tail > t[-1]]
    fraction = np.maximum(0.0, 1.0 - (tail - t[-1]) / duration) if duration else np.zeros(len(tail))
    return MomentCurve(np.r_[t, tail], np.vstack((tau_act, fraction[:, None] * tau_act[-1])))


def horizon_curve(t: Array, tau_act: Array, bounds: MotionBounds) -> MomentCurve:
    horizon = bounds.problem.horizon
    curve = full_curve(t, tau_act, bounds)
    if t[-1] <= horizon:
        return curve
    # A failed transcription may extend beyond the physical deadline. Save
    # and diagnose its actual law on the protocol horizon; planned clocks are
    # still checked on the complete raw durations before admitting a parent.
    knots = t[t < horizon]
    return MomentCurve(np.r_[knots, horizon], np.vstack((tau_act[: len(knots)], curve.at(horizon))))


def replay_interval(
    curve: MomentCurve,
    step: float,
    bounds: MotionBounds,
    *,
    interval: tuple[float, float],
    q0: ArrayLike,
    omega0: ArrayLike,
    completion: CompletionRule | None = None,
) -> tuple[Replay, Trajectory | None]:
    """Replay on absolute times. completion(run) returns (event start, prefix end) or None.

    Without a completion rule the whole interval is measured. State bounds and costs
    apply to the measured prefix. Actuator bounds cover the supplied time interval.
    """
    run = _integrate_interval(curve, step, bounds, interval, q0, omega0)
    return score_interval(run, step, bounds, completion)


def forward_replay(curve: MomentCurve, step: float, bounds: MotionBounds) -> Trajectory:
    """Full trajectory shared between stage screens and nominal verification."""
    p = bounds.problem
    return _integrate_interval(curve, step, bounds, (0.0, p.horizon), p.q0, p.omega0)


def _integrate_interval(
    curve: MomentCurve,
    step: float,
    bounds: MotionBounds,
    interval: tuple[float, float],
    q0: ArrayLike,
    omega0: ArrayLike,
) -> Trajectory:
    grid = replay_times(curve, step, *interval)
    return simulate(
        PullUpModel(bounds.problem.body),
        q0,
        omega0,
        grid,
        curve,
        method="DOP853",
        stop_at_knots=True,
        max_step=step,
        rtol=2e-11,
        atol=2e-13,
    )


def replay_times(curve: MomentCurve, step: float, begin: float, horizon: float) -> Array:
    if not np.isfinite([begin, horizon, step]).all() or horizon <= begin or step <= 0:
        raise ValueError("expected a finite increasing interval and positive step")
    regular = np.linspace(begin, horizon, max(1, round((horizon - begin) / step)) + 1)
    # Retain exact knots in preference to regular samples that differ only by roundoff.
    k = np.searchsorted(curve.times, regular)
    distance = np.minimum(
        abs(regular - curve.times[np.maximum(k - 1, 0)]),
        abs(regular - curve.times[np.minimum(k, len(curve.times) - 1)]),
    )
    return np.unique(
        np.r_[
            begin,
            regular[distance > 1e-13],
            curve.times[(curve.times > begin) & (curve.times < horizon)],
            horizon,
        ]
    )


def score_interval(
    run: Trajectory, step: float, bounds: MotionBounds, completion: CompletionRule | None
) -> tuple[Replay, Trajectory | None]:
    """Apply event and physics checks to samples on this clock only."""
    curve = run.curve
    if curve is None:
        raise ValueError("expected a torque curve")
    problem = bounds.problem
    body = problem.body
    if body != run.parameters:
        raise ValueError("trajectory and scoring model differ")
    grid = run.times
    begin, horizon = float(grid[0]), float(grid[-1])
    event = (None, horizon) if completion is None else completion(run)
    if event is None:
        return ReplayStatus(step_s=step, feasible=False, reason="completion not reached"), None
    start, end = event
    if not begin <= end <= horizon or (start is not None and not begin <= start <= end):
        raise ValueError("completion rule returned times outside the replay interval")
    # Evaluate the exact event endpoint on the same numerical reconstruction as the grid.
    t = np.r_[grid[grid < end], end]
    q_spline = CubicHermiteSpline(grid, run.q, run.omega)
    q = np.asarray(q_spline(t), dtype=float)
    omega = np.asarray(q_spline.derivative()(t), dtype=float)
    work = np.asarray(work_spline(run)(t), dtype=float)
    loss = dissipation_spline(run)
    cumulative = np.asarray(loss(t), dtype=float)
    dissipated = cumulative[-1]
    prefix = Trajectory(body, t, q, omega, curve.at(t), curve, work, cumulative)
    measured = kinematic_extrema(run, curve, end, bounds)
    saved = actuator_extrema(curve, horizon, bounds, start=begin)
    extrema = {k: [r["minimum"], r["maximum"]] for k, r in measured.items() if r["unit"] == "deg"}
    margins = {
        k: [r["lower_margin"], r["upper_margin"]] for k, r in measured.items() if r["unit"] == "deg"
    }
    worst_angle = min(min(pair) for pair in margins.values())
    peak = prefix.peak_abs_moments
    torque_margin = np.asarray(problem.caps) - peak
    violations = [
        name
        for name, r in {**measured, **saved}.items()
        if min(r["lower_margin"], r["upper_margin"]) < -1e-7
    ]
    if np.any(curve.at(begin) != bounds.initial_tau_act):
        violations.append(
            "nonzero initial torque" if not any(bounds.initial_tau_act) else "initial torque mismatch"
        )
    model = PullUpModel(body)
    energy_change = model.mechanical_energy(q[-1], omega[-1]) - model.mechanical_energy(q[0], omega[0])
    residual = float(work[-1].sum() - energy_change - dissipated.sum())
    ok = not violations and abs(residual) <= 1e-4
    return MeasuredReplay(
        step_s=step,
        feasible=ok,
        reason="" if ok else ", ".join(violations or ["energy residual"]),
        prefix_extrema={**measured, **actuator_extrema(curve, end, bounds, start=begin)},
        saved_control_extrema=saved,
        hold_start_s=start,
        completion_s=end,
        work_J=float(work[-1, 0].sum()),
        torque2=float(curve.squared_torque(begin, end).sum()),
        per_joint_positive_J=work[-1, 0].tolist(),
        per_joint_negative_J=work[-1, 1].tolist(),
        energy_change_J=energy_change,
        dissipated_J=float(dissipated.sum()),
        per_joint_dissipated_J=dissipated.tolist(),
        energy_residual_J=residual,
        peak_Nm=peak.tolist(),
        torque_margin_Nm=torque_margin.tolist(),
        extrema_deg=extrema,
        margins_deg=margins,
        min_angle_margin_deg=worst_angle,
    ), prefix


def verify_interval(
    curve: MomentCurve,
    bounds: MotionBounds,
    *,
    interval: tuple[float, float],
    q0: ArrayLike,
    omega0: ArrayLike,
    completion: CompletionRule | None = None,
) -> tuple[Verification, Trajectory | None]:
    grids, motion = replay_grids(
        (0.002, 0.001),
        partial(
            replay_interval,
            curve,
            bounds=bounds,
            interval=interval,
            q0=q0,
            omega0=omega0,
            completion=completion,
        ),
    )
    coarse, fine = grids
    if "completion_s" not in fine:
        return VerificationStatus(**fine, verified=False, grids=grids), motion
    converged = (
        coarse["feasible"]
        and fine["feasible"]
        and "completion_s" in coarse
        and abs(coarse["completion_s"] - fine["completion_s"]) <= 0.002
        and all(
            abs(coarse[k] - fine[k]) <= max(1e-6, 0.005 * abs(fine[k])) for k in ("work_J", "torque2")
        )
    )
    return MeasuredVerification(**fine, verified=converged, grids=grids), motion
