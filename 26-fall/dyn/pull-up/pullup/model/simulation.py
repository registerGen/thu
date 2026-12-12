"""Forward simulation and sampled experiment results."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, TypeAlias

import numpy as np
from numpy.typing import ArrayLike
from scipy.integrate import solve_ivp

from .control import MomentCurve
from .mechanics import (
    Array,
    BodyParameters,
    PullUpModel,
    dissipated_power,
    joint_power,
    passive_moments,
    relative_rates,
    vector,
)

MomentLaw: TypeAlias = Callable[[float, Array, Array], ArrayLike]


@dataclass
class Trajectory:
    """Rows follow times. Columns follow rod order or elbow, shoulder, hip."""

    parameters: BodyParameters
    times: Array
    q: Array
    omega: Array
    tau_act: Array
    curve: MomentCurve | None = None
    # Integrals in joules since the start, positive then signed negative per joint.
    cumulative_work: Array | None = None  # (time, 2, 3)
    cumulative_dissipation: Array | None = None  # (time, 3) for damped motion

    if TYPE_CHECKING:

        def __init__(
            self,
            parameters: BodyParameters,
            times: ArrayLike,
            q: ArrayLike,
            omega: ArrayLike,
            tau_act: ArrayLike,
            curve: MomentCurve | None = None,
            cumulative_work: ArrayLike | None = None,
            cumulative_dissipation: ArrayLike | None = None,
        ) -> None: ...

    def __post_init__(self) -> None:
        self.times = np.asarray(self.times, dtype=float)
        if (
            self.times.ndim != 1
            or not self.times.size
            or not np.isfinite(self.times).all()
            or np.any(np.diff(self.times) <= 0)
        ):
            raise ValueError("result times must be a nonempty, increasing finite vector")
        for name, width in (("q", 4), ("omega", 4), ("tau_act", 3)):
            values = np.asarray(getattr(self, name), dtype=float)
            if values.shape != (self.times.size, width) or not np.isfinite(values).all():
                raise ValueError(f"{name} must be finite with shape ({self.times.size}, {width})")
            setattr(self, name, values)
        if self.cumulative_work is not None:
            work = np.asarray(self.cumulative_work, dtype=float)
            if work.shape != (self.times.size, 2, 3) or not np.isfinite(work).all():
                raise ValueError("cumulative_work must have two finite three-joint totals per sample")
            self.cumulative_work = work
        if self.cumulative_dissipation is not None:
            loss = np.asarray(self.cumulative_dissipation, dtype=float)
            if loss.shape != (self.times.size, 3) or not np.isfinite(loss).all():
                raise ValueError("expected three integrated dissipation values per sample")
            self.cumulative_dissipation = loss

    @property
    def omega_rel(self) -> Array:
        return relative_rates(self.omega)

    @property
    def tau_damp(self) -> Array:
        return passive_moments(self.omega, self.parameters)

    @property
    def tau_net(self) -> Array:
        return self.tau_act + self.tau_damp

    @property
    def shoulder_height(self) -> Array:
        return np.sin(self.q[:, :2]) @ self.parameters.lengths[:2]

    @property
    def shoulder_vertical_velocity(self) -> Array:
        """Vertical component of r_dot_joint at the shoulder (point B)."""
        return (np.cos(self.q[:, :2]) * self.omega[:, :2]) @ self.parameters.lengths[:2]

    @property
    def max_shoulder_height(self) -> float:
        return float(self.shoulder_height.max())

    @property
    def mechanical_energy(self) -> Array:
        model = PullUpModel(self.parameters)
        return np.array([model.mechanical_energy(q, omega) for q, omega in zip(self.q, self.omega)])

    @property
    def joint_power(self) -> Array:
        return joint_power(self.tau_act, self.omega)

    def moment_profile(self, start: int, end: int) -> tuple[Array, Array]:
        """Return the control vertices on an inclusive sample interval, or the sampled law."""
        if not 0 <= start <= end < len(self.times):
            raise IndexError("effort interval must be ordered and inside the sampled trajectory")
        if self.curve is None:
            return self.times[start : end + 1], self.tau_act[start : end + 1]
        a, b = self.times[[start, end]]
        knots = self.curve.times
        interior = knots[knots.searchsorted(a, side="right") : knots.searchsorted(b)]
        times = np.r_[a, interior, b] if a < b else np.array([a])
        return times, self.curve.at(times)

    @property
    def peak_abs_moments(self) -> Array:
        _, values = self.moment_profile(0, len(self.times) - 1)
        return np.max(np.abs(values), axis=0)


def simulate(
    model: PullUpModel,
    q0: ArrayLike,
    omega0: ArrayLike,
    times: ArrayLike,
    tau_act: ArrayLike | MomentLaw,
    *,
    rtol: float = 1e-8,
    atol: float = 1e-10,
    max_step: float | None = None,
    method: Literal["RK45", "DOP853"] = "RK45",
    stop_at_knots: bool = False,
) -> Trajectory:
    """Integrate from times[0] with a deterministic, non-mutating moment law.

    By default, cap solver steps at the largest output interval. Short MomentCurve segments
    are integrated up to each bounding knot, including off-grid pulses.
    """
    return _integrate(
        model,
        q0,
        omega0,
        times,
        tau_act,
        rtol=rtol,
        atol=atol,
        max_step=max_step,
        method=method,
        stop_at_knots=stop_at_knots,
    )


def _integrate(
    model: PullUpModel,
    q0: ArrayLike,
    omega0: ArrayLike,
    times: ArrayLike,
    tau_act: ArrayLike | MomentLaw,
    *,
    rtol: float,
    atol: float,
    max_step: float | None,
    method: Literal["RK45", "DOP853"],
    stop_at_knots: bool,
    initial_work: Array | None = None,
    initial_dissipation: Array | None = None,
) -> Trajectory:
    t = np.array(times, dtype=float, copy=True)
    if t.ndim != 1 or t.size < 2 or not np.isfinite(t).all() or np.any(np.diff(t) <= 0):
        raise ValueError("times must be a strictly increasing finite vector of length >= 2")
    if not all(np.isfinite(x) and x > 0 for x in (rtol, atol)):
        raise ValueError("solver tolerances must be positive and finite")
    if max_step is None:
        max_step = float(np.max(np.diff(t)))
    if not max_step > 0:
        raise ValueError("max_step must be positive")
    initial = np.concatenate((vector(q0, 4, "q0"), vector(omega0, 4, "omega0"), np.zeros(9)))
    if initial_work is not None:
        initial[8:14] = initial_work.reshape(6)
    if initial_dissipation is not None:
        initial[14:] = initial_dissipation
    control: Callable[[float, Array, Array], Array]
    if callable(tau_act):
        law = tau_act

        def evaluate_feedback(time: float, q: Array, omega: Array) -> Array:
            return vector(law(time, q, omega), 3, "controller output")

        control = evaluate_feedback
    else:
        fixed = vector(tau_act, 3, "tau_act").copy()

        def constant_moments(time: float, q: Array, omega: Array) -> Array:
            return fixed

        control = constant_moments

    def rhs(time: float, state: Array) -> Array:
        q, omega = state[:4], state[4:8]
        tau_act_at_t = control(time, q, omega)
        power = joint_power(tau_act_at_t, omega)
        rates = (
            omega,
            model._acceleration(q, omega, tau_act_at_t),
            np.maximum(power, 0.0),
            np.minimum(power, 0.0),
        )
        return np.concatenate((*rates, dissipated_power(omega, model.parameters)))

    curve = tau_act if isinstance(tau_act, MomentCurve) else None
    stops = np.array([t[-1]])
    if curve is not None:
        short = np.diff(curve.times) < max_step
        boundaries = (
            curve.times if stop_at_knots else curve.times[np.r_[short, False] | np.r_[False, short]]
        )
        stops = np.r_[boundaries[(boundaries > t[0]) & (boundaries < t[-1])], t[-1]]

    states = np.empty((len(t), initial.size))
    first = 0
    left = t[0]
    for right in stops:
        if stop_at_knots and curve is not None and type(curve) is MomentCurve:
            control = curve.segment(left, right)
        end = t.searchsorted(right, side="right")
        sample_times = t[first:end]
        # Include the segment endpoint to initialize the next solve, even off-grid.
        evaluation = (
            sample_times
            if sample_times.size and sample_times[-1] == right
            else np.r_[sample_times, right]
        )
        sol = solve_ivp(
            rhs,
            (left, right),
            initial,
            t_eval=evaluation,
            rtol=rtol,
            atol=atol,
            max_step=max_step,
            method=method,
        )
        if not sol.success:
            raise RuntimeError(f"Pull-up integration failed: {sol.message}")
        states[first:end] = sol.y[:, : end - first].T
        initial = sol.y[:, -1]
        left, first = right, end
    q, omega = states[:, :4], states[:, 4:8]
    sampled_tau_act = (
        curve.at(t)
        if type(tau_act) is MomentCurve and curve is not None
        else np.stack([control(time, qi, omega_i).copy() for time, qi, omega_i in zip(t, q, omega)])
    )
    return Trajectory(
        model.parameters,
        t,
        q,
        omega,
        sampled_tau_act,
        curve,
        states[:, 8:14].reshape(-1, 2, 3),
        states[:, 14:],
    )


def simulate_pair(
    model: PullUpModel,
    q0: ArrayLike,
    omega0: ArrayLike,
    curve: MomentCurve,
    first: Array,
    second: Array,
    *,
    rtol: float,
    atol: float,
    max_step: float,
) -> tuple[Trajectory, Trajectory]:
    """Share DOP853 segments across two sampling grids with the same initial state.

    Each torque knot restarts the integrator. A different final time can change
    the last step, so fork at the last common knot, including accumulated work
    in the restarted state. Each clock retains its own interpolation samples.
    """
    for t in (first, second):
        if len(t) < 2 or not np.all(np.diff(t) > 0):
            raise ValueError("expected increasing output grids")
    if first[0] != second[0] or first[-1] > second[-1]:
        raise ValueError("expected a common start and the shorter grid first")
    joint = np.union1d(first, second)
    full = simulate(
        model,
        q0,
        omega0,
        joint,
        curve,
        rtol=rtol,
        atol=atol,
        max_step=max_step,
        method="DOP853",
        stop_at_knots=True,
    )
    loss = full.cumulative_dissipation
    work = full.cumulative_work
    assert work is not None and loss is not None

    def samples(t: Array) -> Trajectory:
        ix = np.searchsorted(joint, t)
        return Trajectory(
            model.parameters,
            t,
            full.q[ix],
            full.omega[ix],
            full.tau_act[ix],
            curve,
            work[ix],
            loss[ix],
        )

    short = samples(first)
    if first[-1] != second[-1] and first[-1] not in curve.times:
        last = np.max(curve.times[curve.times < first[-1]], initial=first[0])
        if last not in first:
            raise ValueError("the shorter grid must include the final common torque knot")
        i = int(first.searchsorted(last))
        assert short.cumulative_work is not None and short.cumulative_dissipation is not None
        tail = _integrate(
            model,
            short.q[i],
            short.omega[i],
            first[i:],
            curve,
            rtol=rtol,
            atol=atol,
            max_step=max_step,
            method="DOP853",
            stop_at_knots=True,
            initial_work=short.cumulative_work[i],
            initial_dissipation=short.cumulative_dissipation[i],
        )
        assert tail.cumulative_work is not None
        short.q[i:], short.omega[i:] = tail.q, tail.omega
        short.cumulative_work[i:] = tail.cumulative_work
        assert tail.cumulative_dissipation is not None
        short.cumulative_dissipation[i:] = tail.cumulative_dissipation
    return short, samples(second)
