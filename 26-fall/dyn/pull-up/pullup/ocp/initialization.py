"""Deterministic Radau initialization from a pose ramp or physical phase knots."""

from dataclasses import dataclass

import numpy as np
from scipy.interpolate import CubicHermiteSpline

from pullup.model import Array, BodyParameters, derivative
from pullup.records import PhaseGuess

from .radau import STAGES


def initial_guess(seed: int, ascent: float, fractions: Array) -> Array:
    rng = np.random.default_rng(seed)
    z = np.clip(fractions, 0.0, 1.0)
    smooth = z * z * (3 - 2 * z)
    target = np.deg2rad(np.array([35.0, 158.0, 2.0, -6.0]) + rng.uniform(-3.0, 3.0, 4))
    q = -np.pi / 2 + smooth[:, None] * target
    omega = ((6 * z * (1 - z)) / ascent)[:, None] * target
    return np.c_[q, omega]


def knot_times(durations: Array, counts: tuple[int, ...]) -> Array:
    """Include the left endpoint only once so both phases share each join."""
    return np.r_[
        0.0,
        np.concatenate(
            [
                np.sum(durations[:i]) + np.linspace(0.0, d, k + 1)[1:]
                for i, (d, k) in enumerate(zip(durations, counts, strict=True))
            ]
        ),
    ]


@dataclass
class StageGuess:
    durations: Array
    tau_act_scaled: Array
    states: list[Array]


def interpolate(
    guess: PhaseGuess | None,
    counts: tuple[int, ...],
    body: BodyParameters,
    caps: Array,
    hold: float,
    seed: int,
    tracking: bool,
) -> StageGuess:
    """Sample states at four collocation abscissae and normalized torques at knots."""
    single = len(counts) == 2
    if guess is None:
        if not single:
            raise ValueError("multiple repetitions require an initial trajectory")
        ds = np.array([1.8 + seed * 0.27, hold])
    else:
        ds = np.asarray(guess.durations)
        if (
            ds.shape != (len(counts),)
            or not np.isfinite(ds).all()
            or np.any(ds <= 0)
            or guess.t.ndim != 1
            or len(guess.t) < 2
            or np.any(np.diff(guess.t) <= 0)
            or guess.x.shape != (len(guess.t), 8)
            or guess.tau_act.shape != (len(guess.t), 3)
            or not all(np.isfinite(v).all() for v in (guess.t, guess.x, guess.tau_act))
        ):
            raise ValueError("invalid phase guess")
    t = knot_times(ds, counts)
    times = [t[:-1] + c * np.diff(t) for c in STAGES]
    states: list[Array]
    if guess is None:
        tau_act_scaled = np.zeros((3, len(t)))
        states = [initial_guess(seed, ds[0], tj / ds[0]) for tj in times]
    else:
        tau_act_scaled = (
            np.stack([np.interp(t, guess.t, col) for col in guess.tau_act.T]) / caps[:, None]
        )
        # The single protocol interpolates the full state, the continuous protocol
        # interpolates positions and differentiates the same pose polynomial.
        if not single:
            pose = CubicHermiteSpline(guess.t, guess.x[:, :4], guess.x[:, 4:])
            states = [np.c_[pose(tj), pose(tj, 1)] for tj in times]
        elif tracking:
            states = [
                np.column_stack([np.interp(tj, guess.t, col) for col in guess.x.T]) for tj in times
            ]
        else:
            state = CubicHermiteSpline(guess.t, guess.x, derivative(guess.x, guess.tau_act, body))
            states = [np.asarray(state(tj), dtype=float) for tj in times]
    return StageGuess(ds, tau_act_scaled, states)
