"""Physical acceptance on multiple grids for all nominal studies."""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from typing import TypedDict

import numpy as np
from scipy.interpolate import CubicHermiteSpline

from pullup.model import MomentCurve, MotionBounds, PullUpModel, Trajectory, simulate_pair
from pullup.model.events import OrderedEvents
from pullup.model.metrics import dissipation_spline, work_spline
from pullup.model.protocol import GRIDS, RepProtocol, settings, top_name
from pullup.records import Replay

from .extrema import actuator_extrema, kinematic_extrema
from .intervals import replay_grids, replay_interval, replay_times, score_interval


@dataclass
class Grid:
    events: OrderedEvents
    measured: Replay
    detected_top_count: int
    physical_prefix_reps: int
    reason: str
    measured_through_s: float
    complete_in_time: bool


class EventSequence(TypedDict):
    windows: dict[str, tuple[float, float]]
    reason: str


class GridRecord(TypedDict):
    measured: Replay
    events: EventSequence
    detected_top_count: int
    physical_prefix_reps: int
    reason: str
    measured_through_s: float
    complete_in_time: bool


def grid_record(grid: Grid) -> GridRecord:
    return GridRecord(
        events=EventSequence(windows=grid.events.windows, reason=grid.events.reason),
        measured=grid.measured,
        detected_top_count=grid.detected_top_count,
        physical_prefix_reps=grid.physical_prefix_reps,
        reason=grid.reason,
        measured_through_s=grid.measured_through_s,
        complete_in_time=grid.complete_in_time,
    )


@dataclass
class Audit:
    verified: bool
    reason: str
    grids: list[Grid]


def physical_prefix(
    protocol: RepProtocol,
    events: OrderedEvents,
    reached: int,
    run: Trajectory | None,
    measured: Replay,
    bounds: MotionBounds,
    curve: MomentCurve,
    actuator_error: bool,
) -> int:
    if not reached or run is None or actuator_error or "prefix_extrema" not in measured:
        return 0
    if np.any(curve.at(0.0) != bounds.initial_tau_act):
        return 0
    failed_bound = any(
        min(row["lower_margin"], row["upper_margin"]) < -1e-7
        for row in measured["prefix_extrema"].values()
    )
    pose = CubicHermiteSpline(run.times, run.q, run.omega)
    work = work_spline(run)
    loss = dissipation_spline(run)
    model = PullUpModel(bounds.problem.body)
    initial_energy = model.mechanical_energy(run.q[0], run.omega[0])
    previous = 0.0
    for rep in range(1, reached + 1):
        end = events.windows[top_name(rep)][1]
        if protocol.late(rep, previous, end):
            return rep - 1
        if failed_bound:
            extrema = kinematic_extrema(run, curve, end, bounds)
            if any(min(row["lower_margin"], row["upper_margin"]) < -1e-7 for row in extrema.values()):
                return rep - 1
        energy = model.mechanical_energy(pose(end), pose(end, 1)) - initial_energy
        dissipated = float(loss(end).sum())
        if abs(float(work(end).sum()) - energy - dissipated) > 1e-4:
            return rep - 1
        previous = end
    return reached


def measure(
    curve: MomentCurve,
    reps: int,
    dt: float,
    planned_end: float,
    *,
    motion_bounds: MotionBounds | None = None,
    run: Trajectory | None = None,
) -> tuple[Grid, Trajectory | None]:
    """Reuse a full forward_replay result only on its original clock and control."""
    protocol, bounds = settings(reps)
    if motion_bounds is not None:
        bounds = motion_bounds
    p = bounds.problem
    if curve.times[0] != 0.0 or curve.times[-1] != p.horizon:
        raise ValueError("saved control must cover exactly the full protocol horizon")
    runs = {}
    if run is not None:
        if (
            run.parameters != p.body
            or run.curve is None
            or run.curve.identity != curve.identity
            or not np.array_equal(run.times, replay_times(curve, dt, 0.0, p.horizon))
            or not np.array_equal(run.q[0], p.q0)
            or not np.array_equal(run.omega[0], p.omega0)
            or not np.array_equal(run.tau_act, curve.at(run.times))
            or run.cumulative_work is None
            or np.any(run.cumulative_work[0] != 0.0)
            or run.cumulative_dissipation is None
            or np.any(run.cumulative_dissipation[0] != 0.0)
        ):
            raise ValueError("cached replay does not match model, control, initial state or grid")
        runs[p.horizon] = run
    return _measure(curve, dt, planned_end, protocol, bounds, runs)


def paired_measure(
    curve: MomentCurve,
    reps: int,
    dt: float,
    planned: float,
    *,
    motion_bounds: MotionBounds | None = None,
) -> tuple[Grid, Grid, Trajectory | None, Trajectory | None]:
    """Score both clocks without changing either clock's grid or fallback."""
    protocol, bounds = settings(reps)
    if motion_bounds is not None:
        bounds = motion_bounds
    p = bounds.problem
    end = min(p.horizon, planned + 0.05)
    if end == p.horizon:
        grid, motion = measure(curve, reps, dt, planned, motion_bounds=bounds)
        return grid, grid, motion, motion
    if curve.times[0] != 0.0 or curve.times[-1] != p.horizon:
        raise ValueError("saved control must cover exactly the full protocol horizon")
    short, full = simulate_pair(
        PullUpModel(p.body),
        p.q0,
        p.omega0,
        curve,
        replay_times(curve, dt, 0.0, end),
        replay_times(curve, dt, 0.0, p.horizon),
        max_step=dt,
        rtol=2e-11,
        atol=2e-13,
    )
    runs = {end: short, p.horizon: full}
    nominal, motion = _measure(curve, dt, p.horizon, protocol, bounds, runs)
    window, prefix = _measure(curve, dt, planned, protocol, bounds, runs)
    return nominal, window, motion, prefix


def _measure(
    curve: MomentCurve,
    dt: float,
    planned_end: float,
    protocol: RepProtocol,
    bounds: MotionBounds,
    runs: dict[float, Trajectory],
) -> tuple[Grid, Trajectory | None]:
    p = bounds.problem
    reps = protocol.repetitions
    if p.task.repetitions != reps or p.task.hold != protocol.hold:
        raise ValueError("inconsistent task and replay protocol")
    horizon = p.horizon
    saved = actuator_extrema(curve, horizon, bounds)
    illegal = [
        key for key, val in saved.items() if min(val["lower_margin"], val["upper_margin"]) < -1e-7
    ]
    if np.any(curve.at(0.0) != bounds.initial_tau_act):
        illegal.append("initial torque")
    events = OrderedEvents({})

    def completion(run: Trajectory) -> tuple[float | None, float]:
        nonlocal events
        events = protocol.measured_events(run, bottom=p.task.bottom, height=p.task.height)
        return events.windows.get(top_name(reps), (None, float(run.times[-1])))

    # Score as soon as a complete measured sequence is available. An unresolved
    # prefix which could still finish receives the entire physical horizon.
    # Each integration propagates from launch without any resets at rep joins.
    for end in dict.fromkeys((min(horizon, planned_end + 0.05), horizon)):
        if end in runs:
            measured, motion = score_interval(runs[end], dt, bounds, completion)
        else:
            measured, motion = replay_interval(
                curve,
                dt,
                bounds,
                interval=(0.0, end),
                q0=p.q0,
                omega0=p.omega0,
                completion=completion,
            )
        reached = sum(top_name(i) in events.windows for i in range(1, reps + 1))
        reason = ", ".join(illegal) or measured["reason"] or events.reason
        if "saved_control_extrema" in measured:
            measured["saved_control_extrema"] = saved
        prefix = physical_prefix(
            protocol, events, reached, motion, measured, bounds, curve, bool(illegal)
        )
        if not reason and prefix != reps:
            reason = "intermediate prefix check"
        measured_end = float(measured["completion_s"]) if "completion_s" in measured else end
        grid = Grid(
            events,
            measured,
            reached,
            prefix,
            reason,
            measured_end,
            reached == reps and not events.reason,
        )
        previous = events.windows[top_name(reached)][1] if reached else 0.0
        if (
            not reason
            or end == horizon
            or reached == reps
            or measured["reason"] not in ("", "energy residual")
            or illegal
            or end >= previous + protocol.limit(reached + 1)
        ):
            return grid, motion
    raise AssertionError("empty replay interval")


def convergence_reason(grids: Sequence[Grid]) -> str:
    if not grids:
        return "no replay grids"
    reason = next((g.reason for g in grids if g.reason), "")
    if not reason:
        for i, g in enumerate(grids):
            for other in grids[i + 1 :]:
                if g.events.windows.keys() != other.events.windows.keys() or any(
                    np.max(np.abs(np.subtract(pair, other.events.windows[key]))) > 0.002
                    for key, pair in g.events.windows.items()
                ):
                    reason = "event convergence"
                a, b = g.measured, other.measured
                if (
                    "work_J" not in a
                    or "work_J" not in b
                    or any(
                        abs(a[k] - b[k]) > max(1e-6, 0.005 * min(a[k], b[k]))
                        for k in ("work_J", "torque2")
                    )
                ):
                    reason = "cost convergence"
    return reason


def verify(
    curve: MomentCurve,
    reps: int,
    planned_end: float | None = None,
    steps: tuple[float, ...] = GRIDS,
    *,
    motion_bounds: MotionBounds | None = None,
) -> tuple[Audit, Trajectory | None]:
    """Physical checks use the complete saved actuator law and measured motion.

    Supplying planned_end permits a short integration for diagnostics. If a
    prefix can still complete, measure reevaluates the full horizon.
    """
    if planned_end is None:
        planned_end = (motion_bounds or settings(reps)[1]).problem.horizon
    if len(steps) == 0 or not np.isfinite(steps).all() or steps[-1] <= 0 or np.any(np.diff(steps) >= 0):
        raise ValueError("replay steps must be positive and strictly decreasing")
    fn = partial(
        measure,
        curve,
        reps,
        planned_end=planned_end,
        motion_bounds=motion_bounds,
    )
    grids, motion = replay_grids(steps, fn)
    reason = convergence_reason(grids)
    return Audit(not reason, reason, grids), motion
