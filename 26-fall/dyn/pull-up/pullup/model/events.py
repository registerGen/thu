"""Ordered events on scalar, continuously reconstructed threshold margins."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.interpolate import PPoly

from .mechanics import Array


def finite_roots(spline: PPoly, end: float) -> Array:
    """Exclude NaN roots from constant pieces and restrict to measured time."""
    roots = np.asarray(spline.roots(extrapolate=False), dtype=float)
    return roots[np.isfinite(roots) & (roots >= spline.x[0]) & (roots <= end)]


@dataclass(frozen=True)
class Threshold:
    """The margin must be positive (strict) or nonnegative (inclusive)."""

    margin: PPoly
    strict: bool = False

    def zeros(self, begin: float, end: float) -> Array:
        f = self.margin
        stationary = finite_roots(f.derivative(), end)
        at_knots = f(f.x)
        roundoff = 8 * np.finfo(float).eps * max(1.0, float(np.max(np.abs(at_knots))))
        touches = stationary[np.abs(f(stationary)) <= roundoff]
        roots = np.unique(np.r_[finite_roots(f, end), touches, f.x[at_knots == 0.0]])
        return roots[(roots >= begin) & (roots <= end)]


@dataclass(frozen=True)
class Window:
    name: str
    conditions: tuple[Threshold, ...]
    duration: float = 0.0

    def first(self, begin: float, end: float) -> tuple[float, float] | None:
        """Earliest simultaneous window, including isolated inclusive contacts.

        A strict window starts at the infimum of its positive interval and must
        finish inside that interval. A zero splits it even when the sign is unchanged.
        """
        if not self.conditions or self.duration < 0 or not np.isfinite(self.duration):
            raise ValueError("expected thresholds and a finite nonnegative hold")
        if self.duration == 0 and any(s.strict for s in self.conditions):
            raise ValueError("an instantaneous event needs closed thresholds")
        if (
            not np.isfinite([begin, end]).all()
            or end < begin
            or any(s.margin.x[0] > begin or s.margin.x[-1] < end for s in self.conditions)
        ):
            raise ValueError("interval must be covered by all threshold splines")
        roots = [s.zeros(begin, end) for s in self.conditions]
        cuts = np.unique(np.concatenate(([begin, end], *roots)))
        start: float | None = None
        for i, v in enumerate(cuts):
            # Treat only identified roots as zero. This keeps the threshold physical.
            at = all(
                (not s.strict if v in r else (s.margin(v) > 0 if s.strict else s.margin(v) >= 0))
                for s, r in zip(self.conditions, roots, strict=True)
            )
            if not at and self.duration == 0:
                # Two closed bands can touch at a single instant. Independently solved
                # roots can straddle that instant by a few representable time values.
                at = all(
                    s.margin(v) >= 0 or np.any(np.abs(r - v) <= 4 * np.spacing(abs(v)))
                    for s, r in zip(self.conditions, roots, strict=True)
                )
            if at:
                if self.duration == 0:
                    return float(v), float(v)
                if start is not None and start + self.duration <= v + 4 * np.spacing(abs(v)):
                    return start, float(min(v, start + self.duration))
            else:
                start = None
            if i + 1 == len(cuts):
                break
            right = cuts[i + 1]
            middle = (v + right) / 2
            if all(s.margin(middle) > 0 if s.strict else s.margin(middle) >= 0 for s in self.conditions):
                if start is None:
                    start = float(v)
                if start + self.duration < right - 4 * np.spacing(abs(right)):
                    return start, start + self.duration
            else:
                start = None
        return None


@dataclass(frozen=True)
class OrderedEvents:
    windows: dict[str, tuple[float, float]]
    reason: str = ""


def ordered_windows(events: Sequence[Window], begin: float, end: float) -> OrderedEvents:
    found: dict[str, tuple[float, float]] = {}
    for e in events:
        if e.name in found:
            raise ValueError("event names must be unique")
        window = e.first(begin, end)
        if window is None:
            return OrderedEvents(found, f"{e.name} not reached")
        found[e.name] = window
        begin = window[1]
    return OrderedEvents(found)
