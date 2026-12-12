"""Optional diagnostics on the first 300 ms of each ten-repetition ascent."""

from functools import partial
from typing import Literal, TypedDict

import numpy as np
from scipy.interpolate import CubicHermiteSpline, PPoly

from pullup.model import Array, MomentCurve, MotionBounds, Trajectory
from pullup.model.protocol import DEPTH_ALLOWANCE_M, GRIDS, WINDOW, bottom_name, top_name

from .intervals import replay_grids
from .replay import Audit, Grid, GridRecord, convergence_reason, grid_record, measure, paired_measure

TARGET_DEG = 2.0


type Origin = Literal["minimum", "entry"]
type Row = dict[str, float]


class HipGrid(GridRecord):
    step_s: float
    windows: list[Row]
    minima: list[Row]


class HipAudit(TypedDict):
    physical: bool
    reason: str
    grids: list[HipGrid]
    peaks: dict[str, float | None]


def measured_peak(audit: HipAudit, origin: str) -> float | None:
    """A window peak used for continuation requires every physical repetition on all grids."""
    if (
        not isinstance(audit, dict)
        or audit.get("physical") is not True
        or not isinstance(audit.get("grids"), list)
        or not all(isinstance(g, dict) for g in audit["grids"])
        or tuple(g.get("step_s") for g in audit["grids"]) != GRIDS
    ):
        return None
    peaks = []
    for grid in audit["grids"]:
        rows = grid.get("windows")
        if (
            grid.get("reason") != ""
            or grid.get("physical_prefix_reps") != 10
            or not isinstance(rows, list)
            or not all(isinstance(r, dict) for r in rows)
            or [r.get("rep") for r in rows] != list(range(1, 11))
        ):
            return None
        for row in rows:
            peak = row.get(origin + "_peak_deg")
            if not isinstance(peak, (float, int)) or not np.isfinite(peak) or peak < 0:
                return None
            peaks.append(peak)
    return max(peaks)


def extrema(spline: PPoly, lo: float, hi: float) -> tuple[Array, Array]:
    if not spline.x[0] <= lo <= hi <= spline.x[-1]:
        raise ValueError("window outside the reconstructed trajectory")
    # Including knots handles constant pieces, for which scipy emits NaN roots.
    a = max(0, int(np.searchsorted(spline.x, lo)) - 1)
    b = min(len(spline.x) - 1, int(np.searchsorted(spline.x, hi, side="right")))
    piece = PPoly(spline.c[:, a:b], spline.x[a : b + 1], extrapolate=False)
    roots = piece.derivative().roots(extrapolate=False)
    ticks = np.unique(
        np.r_[lo, roots[(roots > lo) & (roots < hi)], piece.x[(piece.x > lo) & (piece.x < hi)], hi]
    )
    return ticks, np.asarray(spline(ticks), dtype=float)


def splines(run: Trajectory) -> tuple[CubicHermiteSpline, CubicHermiteSpline]:
    return (
        CubicHermiteSpline(run.times, run.shoulder_height, run.shoulder_vertical_velocity),
        CubicHermiteSpline(
            run.times,
            np.rad2deg(run.q[:, 2] - run.q[:, 3]),
            np.rad2deg(-run.omega_rel[:, 2]),
        ),
    )


def windows(run: Trajectory, events: dict[str, tuple[float, float]]) -> list[Row]:
    height, hip = splines(run)
    return measure_windows(height, hip, events)


def measure_windows(height: PPoly, hip: PPoly, events: dict[str, tuple[float, float]]) -> list[Row]:
    result = []
    for rep in range(1, 11):
        if top_name(rep) not in events:
            break
        first, end = events[top_name(rep)]
        if rep > 1 and bottom_name(rep - 1) not in events:
            break
        prev = 0.0 if rep == 1 else events[top_name(rep - 1)][1]
        entry = 0.0 if rep == 1 else events[bottom_name(rep - 1)][0]
        times, values = extrema(height, prev, first)
        minimum = 0.0 if rep == 1 else float(times[np.argmin(values)])
        row: Row = dict(
            rep=rep,
            previous_top_s=prev,
            hold_start_s=first,
            hold_end_s=end,
            entry_height_m=float(height(entry)),
            minimum_height_m=float(height(minimum)),
            entry_speed_m_s=float(height(entry, 1)),
            minimum_speed_m_s=float(height(minimum, 1)),
        )
        for key, start in (("minimum", minimum), ("entry", entry)):
            finish = min(end, start + WINDOW)
            ticks, angles = extrema(hip, start, finish)
            changes = angles - hip(start)
            i = int(np.argmax(np.abs(changes)))
            row.update(
                {
                    key + "_start_s": start,
                    key + "_end_s": finish,
                    key + "_hip_deg": float(hip(start)),
                    key + "_peak_deg": float(abs(changes[i])),
                    key + "_peak_s": float(ticks[i]),
                    key + "_signed_change_deg": float(changes[i]),
                }
            )
        post_times, post_values = extrema(height, entry, first)
        post = 0.0 if rep == 1 else float(post_times[np.argmin(post_values)])
        finish = min(end, post + WINDOW)
        _, angles = extrema(hip, post, finish)
        row.update(
            post_entry_height_m=float(height(post)),
            post_entry_minimum_s=post,
            post_entry_end_s=finish,
            post_entry_peak_deg=float(np.max(np.abs(angles - hip(post)))),
        )
        result.append(row)
    return result


def competing_minima(height: PPoly, hip: PPoly, rows: list[Row]) -> list[Row]:
    """Report alternative stationary valleys without moving the official origin."""
    result = []
    roots = height.derivative().roots(extrapolate=False)
    roots = roots[np.isfinite(roots)]
    for row in rows:
        start = row["minimum_start_s"]
        lo, hi = row["previous_top_s"], row["hold_start_s"]
        candidates = roots[(roots > lo) & (roots < hi)]
        valleys = candidates[height(candidates, 2) > 0]
        for time in np.unique(np.r_[start, valleys]) if row["rep"] > 1 else [start]:
            end = min(row["hold_end_s"], time + WINDOW)
            _, angles = extrema(hip, time, end)
            peak = float(max(abs(angles - hip(time))))
            gap = float(height(time) - height(start))
            result.append(
                dict(
                    rep=row["rep"],
                    time_s=float(time),
                    end_s=float(end),
                    height_m=float(height(time)),
                    above_minimum_um=gap * 1e6,
                    peak_deg=peak,
                    official=bool(time == start),
                    within_allowance=gap <= DEPTH_ALLOWANCE_M,
                    changes_verdict=(peak <= TARGET_DEG) != (row["minimum_peak_deg"] <= TARGET_DEG),
                )
            )
    return result


def _grid(
    curve: MomentCurve, planned: float, bounds: MotionBounds | None, dt: float
) -> tuple[tuple[Grid, HipGrid], Trajectory | None]:
    grid, run = measure(curve, 10, dt, planned, motion_bounds=bounds)
    return (grid, _window_grid(grid, run, dt)), run


def _window_grid(grid: Grid, run: Trajectory | None, dt: float) -> HipGrid:
    rows, minima = [], []
    if run is not None:
        h, hip = splines(run)
        rows = measure_windows(h, hip, grid.events.windows)
        minima = competing_minima(h, hip, rows)
    return HipGrid(step_s=dt, windows=rows, minima=minima, **grid_record(grid))


def assess(
    curve: MomentCurve, planned: float, bounds: MotionBounds | None = None
) -> tuple[HipAudit, Trajectory | None]:
    results, run = replay_grids(GRIDS, partial(_grid, curve, planned, bounds))
    return _report(results), run


def assess_both(
    curve: MomentCurve, planned: float, bounds: MotionBounds | None = None
) -> tuple[Audit, HipAudit, Trajectory | None, Trajectory | None]:
    """Nominal costs use the full clock. Hip windows retain the planned clock."""

    def sample(
        dt: float,
    ) -> tuple[tuple[Grid, Grid, HipGrid], tuple[Trajectory | None, Trajectory | None]]:
        nominal, window, motion, prefix = paired_measure(curve, 10, dt, planned, motion_bounds=bounds)
        return (nominal, window, _window_grid(window, prefix, dt)), (motion, prefix)

    results, (motion, prefix) = replay_grids(GRIDS, sample)
    nominal = [g for g, _, _ in results]
    reason = convergence_reason(nominal)
    hip = _report([(w, row) for _, w, row in results])
    return Audit(not reason, reason, nominal), hip, motion, prefix


def _report(results: list[tuple[Grid, HipGrid]]) -> HipAudit:
    grids = [item[1] for item in results]
    reason = convergence_reason([item[0] for item in results])
    return HipAudit(
        physical=not reason and all(len(g["windows"]) == 10 for g in grids),
        reason=reason,
        grids=grids,
        peaks={
            key: max((w[key + "_peak_deg"] for g in grids for w in g["windows"]), default=None)
            for key in ("minimum", "entry")
        },
    )
