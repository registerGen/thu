"""Hip displacement from a moving reference in the retimed Radau solution."""

from collections.abc import Callable, Mapping, Sequence

import casadi as ca
import numpy as np
from scipy.interpolate import CubicHermiteSpline

from pullup.model.protocol import DEPTH_ALLOWANCE_M, WINDOW, bottom_name, settings
from pullup.records import PhaseGuess

from .radau import STAGES


def entry_time(t: ca.MX, margins: Sequence[ca.MX], fallback: ca.MX) -> ca.MX:
    """Earliest intersection of all closed bottom bands on linear subedges."""
    left, right = t[:, :-1], t[:, 1:]
    lower = ca.MX.zeros(1, left.numel())
    upper = ca.MX.ones(1, left.numel())
    valid = ca.MX.ones(1, left.numel())
    for margin in margins:
        a, b = margin[:, :-1], margin[:, 1:]
        delta = b - a
        fraction = -a / ca.if_else(ca.fabs(delta) > 1e-14, delta, 1.0)
        valid = ca.logic_and(valid, ca.fmax(a, b) >= 0)
        lower = ca.fmax(lower, ca.if_else(a < 0, fraction, 0.0))
        upper = ca.fmin(upper, ca.if_else(b < 0, fraction, 1.0))
    hit = ca.logic_and(valid, lower <= upper)
    first = ca.mmin(ca.if_else(hit, left + lower * (right - left), 1e3))
    return ca.if_else(first < 1e3, first, fallback)


def interpolate(t: ca.MX, x: ca.MX, when: ca.MX) -> ca.MX:
    dt = t[:, 1:] - t[:, :-1]
    weight = ca.fmin(1.0, ca.fmax(0.0, (when - t[:, :-1]) / dt))
    return x[0] + ca.sum2(weight * (x[:, 1:] - x[:, :-1]))


def restriction(
    guess: PhaseGuess, events: Mapping[str, Sequence[float]], limit_deg: float
) -> Callable[[ca.Opti, list[ca.MX], list[ca.MX], list[int]], None]:
    _, bounds = settings(10)
    l1, l2 = bounds.problem.body.lengths[:2]
    pose = CubicHermiteSpline(guess.t, guess.x[:, :4], guess.x[:, 4:])
    # A small inner allowance for piecewise-linear event interpolation in the
    # NLP; the replay checks the stated angle, including between-sample peaks.
    bound = float(np.deg2rad(limit_deg))

    def add(opt: ca.Opti, stages: list[ca.MX], durations: list[ca.MX], counts: list[int]) -> None:
        ends = np.r_[0, np.cumsum(counts)]
        for rep in range(1, 11):
            start = 0 if rep == 1 else 3 * rep - 4
            stop = 3 * rep - 1
            first, last = int(ends[start]), int(ends[stop])
            q0 = ca.DM(bounds.problem.initial[:4]) if first == 0 else stages[-1][:4, first - 1]

            def coordinate(j: int) -> ca.MX:
                values = ca.vertcat(*(s[j, first:last] for s in stages))
                return ca.horzcat(q0[j], ca.reshape(values, 1, -1))

            nodes: list[ca.MX] = [ca.MX(0.0)]
            offset = ca.MX(0.0)
            for k in range(start, stop):
                fractions = (np.arange(counts[k])[:, None] + np.array(STAGES)[None, :]).ravel() / counts[
                    k
                ]
                nodes.append(offset + durations[k] * ca.DM(fractions).T)
                offset += durations[k]
            t = ca.horzcat(*nodes)
            hip = coordinate(2) - coordinate(3)
            origin = ca.MX(0.0)
            reference = hip[0]
            if rep > 1:
                # One scalar equality per physical reference. This keeps the
                # displacement rows sparse as the active crossing changes.
                origin = opt.variable()
                ref = opt.variable()
                q1, q2 = coordinate(0), coordinate(1)
                bottom = bounds.problem.task.bottom
                height = bottom.max_rise_above_hang - l1 * (1 + ca.sin(q1)) - l2 * (1 + ca.sin(q2))
                margins = [height, bottom.elbow_tolerance - (q2 - q1)]
                root = entry_time(t, margins, durations[start])
                opt.subject_to(origin == root)
                opt.subject_to(ref == interpolate(t, hip, origin))
                t0 = float(sum(guess.durations[:start]))
                b = events.get(bottom_name(rep - 1), [t0 + guess.durations[start]])[0]
                opt.set_initial(origin, b - t0)
                q = pose(b)
                opt.set_initial(ref, q[2] - q[3])
                reference = ref
            end = ca.fmin(t[-1], origin + WINDOW)
            active = ca.logic_and(t[:, 1:] >= origin, t[:, 1:] <= end)
            delta = ca.if_else(active, hip[:, 1:] - reference, 0.0)
            opt.subject_to(opt.bounded(-bound, delta, bound))
            opt.subject_to(opt.bounded(-bound, interpolate(t, hip, end) - reference, bound))

    return add


def earliest_lowest(values: ca.MX, times: ca.MX) -> ca.MX:
    """Stable pairwise argmin for chronologically ordered candidates."""
    while values.numel() > 1:
        n = values.numel()
        pairs = n // 2
        left, right = values[:, 0 : 2 * pairs : 2], values[:, 1 : 2 * pairs : 2]
        best_time = ca.if_else(left <= right, times[:, 0 : 2 * pairs : 2], times[:, 1 : 2 * pairs : 2])
        best_value = ca.fmin(left, right)
        if n % 2:
            best_value = ca.horzcat(best_value, values[:, -1])
            best_time = ca.horzcat(best_time, times[:, -1])
        times, values = best_time, best_value
    return times


def minimum_time(t: ca.MX, y_b: ca.MX, y_dot_b: ca.MX, *, pairwise: bool = False) -> ca.MX:
    """Choose the earliest lowest crossing or endpoint of the sampled NLP path."""
    dt = t[:, 1:] - t[:, :-1]
    a, b = y_b[:, :-1], y_b[:, 1:]
    va, vb = y_dot_b[:, :-1], y_dot_b[:, 1:]
    crosses = ca.logic_and(va < 0.0, vb >= 0.0)
    s = ca.if_else(crosses, -va / ca.if_else(crosses, vb - va, 1.0), ca.if_else(a <= b, 0.0, 1.0))
    value = (1 - s) ** 2 * ((1 + 2 * s) * a + s * dt * va) + s**2 * ((3 - 2 * s) * b + (s - 1) * dt * vb)
    candidates = t[:, :-1] + dt * s
    if pairwise:
        return earliest_lowest(value, candidates)
    return ca.mmin(ca.if_else(value == ca.mmin(value), candidates, 1e3))


def edge_height(a: ca.MX, b: ca.MX, va: ca.MX, vb: ca.MX, dt: ca.MX, s: ca.MX) -> ca.MX:
    return a + (b - a) * s**2 * (3 - 2 * s) + dt * s * (1 - s) * ((1 - s) * va - s * vb)


def hermite_minima(t: ca.MX, y_b: ca.MX, y_dot_b: ca.MX) -> ca.MX:
    """One global-comparison row per edge, including both endpoints and its minimum."""
    dt = t[:, 1:] - t[:, :-1]
    a, b = y_b[:, :-1], y_b[:, 1:]
    va, vb = y_dot_b[:, :-1], y_dot_b[:, 1:]
    d = (b - a) / dt
    A = 3 * (va + vb - 2 * d)
    B = 6 * d - 4 * va - 2 * vb
    disc = B**2 - 4 * A * va
    sqrt = ca.sqrt(ca.fmax(disc, 1e-26))

    def divide(num: ca.MX, den: ca.MX) -> ca.MX:
        return num / ca.if_else(ca.fabs(den) > 1e-15, den, 1.0)

    # The root with positive derivative slope is the interior local minimum.
    s = ca.if_else(B >= 0, divide(-2 * va, B + sqrt), divide(-B + sqrt, 2 * A))
    s = ca.if_else(ca.fabs(A) < 1e-13, divide(-va, B), s)
    inside = ca.logic_and(ca.logic_and(s > 0, s < 1), ca.logic_and(disc > 0, 2 * A * s + B > 0))
    endpoint = ca.fmin(a, b)
    return ca.if_else(inside, ca.fmin(endpoint, edge_height(a, b, va, vb, dt, s)), endpoint)


def sparse_origin(
    opt: ca.Opti, t: ca.MX, y_b: ca.MX, y_dot_b: ca.MX, origin: ca.MX, initial_height: float
) -> ca.MX:
    # Summing completed Hermite edge increments telescopes to the value at
    # origin. Each edge contributes only local states and scalar phase clocks.
    dt = t[:, 1:] - t[:, :-1]
    a, b = y_b[:, :-1], y_b[:, 1:]
    va, vb = y_dot_b[:, :-1], y_dot_b[:, 1:]
    s = ca.fmax(0.0, ca.fmin(1.0, (origin - t[:, :-1]) / dt))
    depth = opt.variable()
    opt.set_initial(depth, initial_height)
    opt.subject_to(opt.bounded(t[0], origin, t[-1]))
    opt.subject_to(depth == y_b[0] + ca.sum2(edge_height(a, b, va, vb, dt, s) - a))
    speed = y_dot_b[0] + ca.sum2((vb - va) * s + s * (1 - s) * (6 * (b - a) / dt - 3 * (va + vb)))
    # Projected stationarity. At the left endpoint speed may be positive,
    # at the right endpoint it may be negative; interior points require zero.
    opt.subject_to(origin == ca.fmin(t[-1], ca.fmax(t[0], origin - speed)))
    # Allow 0.1 micrometre solely to separate a redundant active inequality
    # at the selected stationary point. Physical replay uses the global minimum.
    opt.subject_to(depth <= hermite_minima(t, y_b, y_dot_b) + DEPTH_ALLOWANCE_M)
    return depth


def constraint(
    guess: PhaseGuess,
    origins: list[float],
    limit: float,
    *,
    sparse: bool = False,
    observables: dict[str, ca.MX] | None = None,
) -> Callable[[ca.Opti, list[ca.MX], list[ca.MX], list[int]], None]:
    reps = (len(guess.durations) + 1) // 3
    _, bounds = settings(reps)
    l1, l2 = bounds.problem.body.lengths[:2]
    pose = CubicHermiteSpline(guess.t, guess.x[:, :4], guess.x[:, 4:])

    def add(opt: ca.Opti, stages: list[ca.MX], ds: list[ca.MX], counts: list[int]) -> None:
        ix = np.r_[0, np.cumsum(counts)]
        for i in range(reps):
            start = max(0, 3 * i - 1)
            stop = 3 * i + 2
            first, last = int(ix[start]), int(ix[stop])
            left = ca.DM(bounds.problem.initial) if i == 0 else stages[-1][:, first - 1]

            def coord(j: int) -> ca.MX:
                vals = ca.vertcat(*(s[j, first:last] for s in stages))
                return ca.horzcat(left[j], ca.reshape(vals, 1, -1))

            base = ca.MX(0.0)
            ticks = [base]
            for k in range(start, stop):
                xi = (np.arange(counts[k])[:, None] + np.array(STAGES)).ravel() / counts[k]
                ticks.append(base + ds[k] * ca.DM(xi).T)
                base += ds[k]
            t = ca.horzcat(*ticks)
            hip = coord(2) - coord(3)
            origin = ca.MX(0.0)
            ref = hip[0]
            if i:
                # Exclude the planned top hold itself. Independent replay searches
                # the interval between the two *measured* top-hold boundaries.
                n = (int(ix[stop - 1]) - first) * len(STAGES) + 1
                q1, q2 = coord(0)[:, :n], coord(1)[:, :n]
                y_b = l1 * ca.sin(q1) + l2 * ca.sin(q2)
                y_dot_b = l1 * ca.cos(q1) * coord(4)[:, :n] + l2 * ca.cos(q2) * coord(5)[:, :n]
                origin = opt.variable()
                ref = opt.variable()
                opt.subject_to(ref == interpolate(t, hip, origin))
                b = origins[i] if i < len(origins) else float(sum(guess.durations[: start + 1]))
                opt.set_initial(origin, b - sum(guess.durations[:start]))
                q = pose(b)
                if sparse:
                    depth = sparse_origin(
                        opt, t[:, :n], y_b, y_dot_b, origin, float(l1 * np.sin(q[0]) + l2 * np.sin(q[1]))
                    )
                    if observables is not None:
                        offset = sum(ds[:start], ca.MX(0.0))
                        for key, val in (
                            ("origin", offset + origin),
                            ("depth", depth),
                            ("time", offset + t[:, :n]),
                            ("height", y_b),
                            ("speed", y_dot_b),
                        ):
                            observables[f"rep{i + 1}_{key}"] = val
                else:
                    opt.subject_to(origin == minimum_time(t[:, :n], y_b, y_dot_b))
                opt.set_initial(ref, q[2] - q[3])
            end = ca.fmin(t[-1], origin + WINDOW)
            active = ca.logic_and(t[:, 1:] >= origin, t[:, 1:] <= end)
            bound = float(np.deg2rad(limit))
            opt.subject_to(opt.bounded(-bound, ca.if_else(active, hip[:, 1:] - ref, 0.0), bound))
            opt.subject_to(opt.bounded(-bound, interpolate(t, hip, end) - ref, bound))

    return add
