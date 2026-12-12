"""Analytic starts and phase-preserving continuations used by the study graph."""

from functools import partial
from typing import Any

import numpy as np
from scipy.interpolate import CubicHermiteSpline

from pullup.model import Array, MomentCurve, MotionBounds, PullUpModel, Trajectory, simulate
from pullup.model.protocol import BOUNDS, GRIDS, HOLD, PROTOCOL, settings
from pullup.ocp import initial_guess
from pullup.records import PhaseGuess
from pullup.verification import first_hold, forward_replay, score_interval


def single_start(name: str) -> PhaseGuess:
    """Construct a cold single-rep guess with a specified preparation."""
    duration = 2.8
    t = np.append(np.linspace(0.0, duration, 61), duration + HOLD)
    if name in ("perturbed_1", "perturbed_2"):
        x = initial_guess(int(name[-1]), duration, t / duration)
        return PhaseGuess(np.array([duration, HOLD]), t, x, np.zeros((len(t), 3)))
    swing_deg, arm_delay, hip_delay = {
        "original": (-13.0, 0.35, 0.35),
        "unrestricted_reversal": (-13.0, 0.35, 0.35),
        "opposite_reversal": (13.0, 0.35, 0.35),
        "direct": (0.0, 0.0, 0.0),
        "elbow_first": (0.0, 0.0, 0.35),
    }[name]
    phase = np.minimum(t / duration, 1.0)

    def ramp(delay: float) -> Array:
        z = np.clip((phase - delay) / (1.0 - delay), 0.0, 1.0)
        return z * z * (3 - 2 * z)

    arm = ramp(arm_delay)
    cycle = np.sin(np.pi * np.clip(phase / 0.4, 0.0, 1.0)) ** 2
    tilt, elbow, trunk = 30 * arm, 134 * arm, 5 * arm
    hip = swing_deg * cycle + 10 * ramp(hip_delay)
    q = np.deg2rad(np.column_stack((tilt, tilt + elbow, trunk, trunk - hip)) - 90.0)
    omega = np.gradient(q, t, axis=0)
    omega[[0, -1]] = 0.0
    return PhaseGuess(np.array([duration, HOLD]), t, np.c_[q, omega], np.zeros((len(t), 3)))


def _top_hold(run: Trajectory, *, bounds: MotionBounds = BOUNDS) -> tuple[float, float] | None:
    problem = bounds.problem
    return first_hold(
        run.times,
        run.shoulder_height - problem.task.height,
        run.shoulder_vertical_velocity,
        problem.task.hold,
        min(problem.horizon, PROTOCOL.first_deadline),
    )


def screen_single(
    curve: MomentCurve,
    bounds: MotionBounds = BOUNDS,
) -> tuple[dict[str, Any], Trajectory | None, list[Trajectory]]:
    """The original two-grid screen uses a different crossing and cost test."""
    if bounds.problem.task.repetitions != 1:
        raise ValueError("expected a single-repetition task")
    completion = partial(_top_hold, bounds=bounds)
    runs = [forward_replay(curve, step, bounds) for step in GRIDS[:2]]
    coarse, _ = score_interval(runs[0], GRIDS[0], bounds, completion)
    fine, motion = score_interval(runs[1], GRIDS[1], bounds, completion)
    valid = (
        "completion_s" in coarse
        and "completion_s" in fine
        and coarse["feasible"]
        and fine["feasible"]
        and abs(coarse["completion_s"] - fine["completion_s"]) <= 0.002
        and all(
            abs(coarse[k] - fine[k]) <= max(1e-6, 0.005 * abs(fine[k])) for k in ("work_J", "torque2")
        )
    )
    return dict(**fine, verified=valid), motion, runs


def controlled_descent() -> PhaseGuess:
    """Independent five-phase seed for the double torque route."""
    ds = [2.30, HOLD, 1.68, 1.11, HOLD]
    top = [29.0, 164.0, -2.0, -2.0]
    durations = np.asarray(ds)
    times = np.r_[
        0.0,
        np.concatenate(
            [sum(ds[:i]) + np.linspace(0.0, d, int(np.ceil(d / 0.01)) + 1)[1:] for i, d in enumerate(ds)]
        ),
    ]
    pose = np.zeros((len(times), 4))
    velocity = np.zeros_like(pose)
    edges = np.r_[0.0, np.cumsum(durations)]
    target = np.asarray(top)
    for i, d in enumerate(durations):
        active = (times >= edges[i]) & (times <= edges[i + 1])
        z = np.clip((times[active] - edges[i]) / d, 0.0, 1.0)
        progress = z * z * (3.0 - 2.0 * z)
        speed = 6.0 * z * (1.0 - z) / d
        if i in (1, 4):
            progress, speed = np.ones_like(z), np.zeros_like(z)
        elif i == 2:
            progress, speed = 1.0 - progress, -speed
        pose[active] = progress[:, None] * target
        velocity[active] = speed[:, None] * target
    return PhaseGuess(
        durations,
        times,
        np.c_[np.deg2rad(pose) - np.pi / 2, np.deg2rad(velocity)],
        np.zeros((len(times), 3)),
    )


def from_single(curve: MomentCurve) -> PhaseGuess:
    """Use measured single-rep motion for both rises and a time-reversed descent."""
    protocol, bounds = settings(2)
    measured, motion = score_interval(
        forward_replay(curve, GRIDS[0], BOUNDS), GRIDS[0], BOUNDS, _top_hold
    )
    if motion is None or not measured["feasible"]:
        raise ValueError("single-rep preparation failed replay")
    ascent = float(motion.times[-1] - HOLD)
    pose = CubicHermiteSpline(motion.times, motion.q, motion.omega)

    def template(t: Array) -> tuple[Array, Array, Array]:
        return np.asarray(pose(t), dtype=float), np.asarray(pose(t, 1), dtype=float), curve.at(t)

    durations = np.array([ascent, HOLD, 1.65, min(ascent, 2.7), HOLD])
    # Scale only the two free return phases. Leave both holds and the first rep intact.
    return_phases = [2, 3]
    durations[return_phases] *= min(
        1.0, (protocol.next_deadline - HOLD - 0.025) / sum(durations[return_phases])
    )
    source = [
        (0.0, ascent),
        (ascent, ascent + HOLD),
        (ascent, 0.0),
        (0.0, ascent),
        (ascent, ascent + HOLD),
    ]
    ts, xs, tau_act_parts = [], [], []
    previous_q, previous_omega, previous_tau_act = (
        np.asarray(bounds.problem.q0),
        np.asarray(bounds.problem.omega0),
        np.zeros(3),
    )
    for d, (lo, hi) in zip(durations, source, strict=True):
        local = np.linspace(0.0, d, 1 + int(np.ceil(d / 0.01)))
        z = local / d
        q, omega, tau_act = template(lo + (hi - lo) * z)
        omega = omega * ((hi - lo) / d)
        # Cubic Hermite correction matches the preceding endpoint in pose and speed,
        # decays smoothly to zero, and leaves the far endpoint of each template intact.
        delta_q, delta_omega, delta_tau_act = (
            previous_q - q[0],
            previous_omega - omega[0],
            previous_tau_act - tau_act[0],
        )
        q = (
            q
            + (1 - 3 * z * z + 2 * z**3)[:, None] * delta_q
            + (d * z * (1 - z) ** 2)[:, None] * delta_omega
        )
        omega = (
            omega
            + ((-6 * z + 6 * z * z) / d)[:, None] * delta_q
            + ((1 - z) * (1 - 3 * z))[:, None] * delta_omega
        )
        tau_act = tau_act + (1 - 3 * z * z + 2 * z**3)[:, None] * delta_tau_act
        previous_q, previous_omega, previous_tau_act = q[-1], omega[-1], tau_act[-1]
        skip = 1 if ts else 0
        ts.append(local[skip:] + (ts[-1][-1] if ts else 0.0))
        xs.append(np.c_[q, omega][skip:])
        tau_act_parts.append(tau_act[skip:])
    return PhaseGuess(durations, np.concatenate(ts), np.vstack(xs), np.vstack(tau_act_parts))


def expand(source: PhaseGuess, reps: int = 10) -> PhaseGuess:
    """Repeat only the last cycle in the initial guess. Every knot will be free."""
    ds, t, x, tau_act = source
    old, rest = divmod(len(ds) + 1, 3)
    if rest or old < 2 or reps < old:
        raise ValueError("expected a shorter complete consecutive-rep phase layout")
    if old == reps:
        return source
    # The last three phases go from the penultimate top to the final top.
    boundary = float(np.sum(ds[:-3]))
    first = int(np.argmin(np.abs(t - boundary)))
    if abs(t[first] - boundary) > 1e-9:
        raise ValueError("source phase boundary missing from its knots")
    local = t[first:] - t[first]
    d = ds[-3]
    z = np.clip(local / d, 0.0, 1.0)
    weight = (1 - z) ** 2 * (1 + 2 * z)
    delta_q, delta_omega = x[-1, :4] - x[first, :4], x[-1, 4:] - x[first, 4:]
    q = x[first:, :4] + weight[:, None] * delta_q + (d * z * (1 - z) ** 2)[:, None] * delta_omega
    omega = (
        x[first:, 4:]
        + ((6 * z * z - 6 * z) / d)[:, None] * delta_q
        + ((1 - z) * (1 - 3 * z))[:, None] * delta_omega
    )
    tail_tau_act = tau_act[first:] + weight[:, None] * (tau_act[-1] - tau_act[first])
    extra = reps - old
    states = np.vstack((x, np.tile(np.c_[q, omega][1:], (extra, 1))))
    return PhaseGuess(
        np.r_[ds, np.tile(ds[-3:], extra)],
        np.concatenate([t, *(t[-1] + k * local[-1] + local[1:] for k in range(extra))]),
        states,
        np.vstack((tau_act, np.tile(tail_tau_act[1:], (extra, 1)))),
    )


def reconstruct(
    durations: Array, curve: MomentCurve, mesh: list[int], *, bounds: MotionBounds
) -> PhaseGuess:
    """Recover a forward-simulated start at the planned control knots."""
    p = bounds.problem
    t = curve.times[: sum(mesh) + 1]
    if abs(t[-1] - sum(durations)) > 1e-10:
        raise ValueError("published mesh does not end on the expected control knot")
    run = simulate(
        PullUpModel(p.body),
        p.q0,
        p.omega0,
        t,
        curve,
        method="DOP853",
        stop_at_knots=True,
        max_step=0.001,
        rtol=2e-11,
        atol=2e-13,
    )
    return PhaseGuess(durations, t, np.c_[run.q, run.omega], curve.at(t))
