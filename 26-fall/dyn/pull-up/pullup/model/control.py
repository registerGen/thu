"""Piecewise-linear joint moment inputs with endpoint holding."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
from numpy.typing import ArrayLike

from .mechanics import Array


@dataclass(frozen=True, eq=False)
class MomentCurve:
    times: Array
    nodes: Array

    if TYPE_CHECKING:
        # The generated initializer accepts array-like inputs normalized by __post_init__.
        def __init__(self, times: ArrayLike, nodes: ArrayLike) -> None: ...

    def __post_init__(self) -> None:
        t, tau_act = (np.array(a, dtype=float, copy=True) for a in (self.times, self.nodes))
        if (
            t.ndim != 1
            or not t.size
            or np.any(np.diff(t) <= 0)
            or tau_act.shape != (len(t), 3)
            or not np.isfinite(t).all()
            or not np.isfinite(tau_act).all()
        ):
            raise ValueError("Expected increasing knot times and three finite moments per knot")
        t.flags.writeable = tau_act.flags.writeable = False
        object.__setattr__(self, "times", t)
        object.__setattr__(self, "nodes", tau_act)

    @property
    def identity(self) -> str:
        return hashlib.sha256(self.times.tobytes() + self.nodes.tobytes()).hexdigest()

    def at(self, times: ArrayLike) -> Array:
        return np.stack(
            [np.interp(np.asarray(times, dtype=float), self.times, x) for x in self.nodes.T], axis=-1
        )

    def squared_torque(self, start: float, end: float) -> Array:
        """Exact integral of each squared linear moment (N² m² s), holding exterior endpoints."""
        if not np.isfinite([start, end]).all() or end < start:
            raise ValueError("expected a finite interval with start <= end")
        t = np.r_[start, self.times[(self.times > start) & (self.times < end)], end]
        a, b = self.at(t[:-1]), self.at(t[1:])
        return np.sum(np.diff(t)[:, None] * (a * a + a * b + b * b) / 3, axis=0)

    def __call__(self, time: float, q: Array, omega: Array) -> Array:
        return np.array([np.interp(time, self.times, column) for column in self.nodes.T])

    def segment(self, start: float, end: float) -> Callable[[float, Array, Array], Array]:
        """Bind a knot-free integration segment once, avoiding repeated binary searches.

        Use the same slope-first interpolation as numpy.interp. At exact knots use
        stored values to preserve rounding in the adaptive integrator.
        """
        index = int(self.times.searchsorted(start, side="right")) - 1
        if end <= self.times[0] or index >= len(self.times) - 1:
            return lambda time, q, omega: self.nodes[index if index >= 0 else 0]
        if index < 0 or end > self.times[index + 1]:
            raise ValueError("control segment contains an interior knot")
        a, b = self.times[index : index + 2]
        left, right = self.nodes[index : index + 2]
        slope = (right - left) / (b - a)

        def evaluate(time: float, q: Array, omega: Array) -> Array:
            if time == b:
                return right
            if time == a:
                return left
            return slope * (time - a) + left

        return evaluate
