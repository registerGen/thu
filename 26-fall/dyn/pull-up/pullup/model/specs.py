"""Immutable physical inputs. All angles are in radians unless named otherwise."""

from dataclasses import dataclass

import numpy as np

from .mechanics import Array, BodyParameters, vector


@dataclass(frozen=True)
class MovingBottom:
    max_rise_above_hang: float
    elbow_tolerance: float
    hold: float = 0.0


@dataclass(frozen=True)
class TaskSpec:
    repetitions: int
    hold: float
    bottom: MovingBottom
    height: float = 0.0

    def __post_init__(self) -> None:
        if not np.isfinite(self.height):
            raise ValueError("expected a finite top height")


@dataclass(frozen=True)
class ModelSpec:
    body: BodyParameters
    task: TaskSpec
    caps: tuple[float, float, float]
    horizon: float
    low: tuple[float, ...]
    high: tuple[float, ...]
    trunk_lean_min: float
    trunk_lean_max: float
    q0: tuple[float, ...] = (-np.pi / 2,) * 4
    omega0: tuple[float, ...] = (0.0,) * 4

    def __post_init__(self) -> None:
        for key, size in (("caps", 3), ("q0", 4), ("omega0", 4), ("low", 3), ("high", 3)):
            value = vector(getattr(self, key), size, key)
            object.__setattr__(self, key, tuple(map(float, value)))
        if (
            not np.isfinite(self.horizon)
            or self.horizon < self.task.hold
            or min(self.caps) <= 0
            or np.any(np.array(self.low) > self.high)
            or self.trunk_lean_min > self.trunk_lean_max
        ):
            raise ValueError("Invalid motion limits")

    @property
    def initial(self) -> Array:
        return np.array(self.q0 + self.omega0)


@dataclass(frozen=True)
class MotionBounds:
    problem: ModelSpec
    slew: tuple[float, float, float]  # N m/s, elbow, shoulder, hip
    speed: tuple[float, float, float]  # deg/s, forearm, upper arm, relative elbow
    acceleration: tuple[float, float, float]  # deg/s², same coordinates
    forearm: float  # absolute tilt from downward vertical, deg
    initial_tau_act: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def __post_init__(self) -> None:
        p = self.problem
        for name in ("slew", "speed", "acceleration", "initial_tau_act"):
            values = vector(getattr(self, name), 3, name)
            if name != "initial_tau_act" and np.any(values <= 0):
                raise ValueError(f"{name} must be positive")
            object.__setattr__(self, name, tuple(values))
        if not np.isfinite(self.forearm) or self.forearm <= 0:
            raise ValueError("forearm tilt bound must be positive and finite")
        if np.any(np.abs(self.initial_tau_act) > p.caps):
            raise ValueError("initial moments exceed the problem's torque limits")

    @property
    def angles_deg(self) -> Array:
        p = self.problem
        low, high = np.rad2deg(p.low), np.rad2deg(p.high)
        lean_min = -np.inf if p.trunk_lean_min is None else p.trunk_lean_min
        lean_max = np.inf if p.trunk_lean_max is None else p.trunk_lean_max
        return np.array(
            [
                (low[0], high[0]),
                (180 + low[1], 180 + high[1]),
                (-high[2], -low[2]),
                np.rad2deg((lean_min, lean_max)),
            ]
        )
