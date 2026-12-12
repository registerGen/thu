"""Separate trajectory agreement from the cost of another feasible search."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
from scipy.interpolate import CubicHermiteSpline

from pullup.model.protocol import GRIDS, bottom_name, settings, top_name
from pullup.records import Comparison, ComparisonReport, ControlGrid, GridCheck, Measurement
from pullup.storage import digest, fingerprint

from . import METRICS, STUDIES


def validate_tasks(config: dict[str, Any]) -> None:
    """Require the protocol's complete physical bounds for each recorded study."""
    for study in config["studies"]:
        _, bounds = settings(STUDIES[study])
        if fingerprint(config["tasks"][study]) != fingerprint(bounds):
            raise ValueError(f"Expected the current task and body for {study}")


def validate_run(root: Path) -> None:
    path = root / "config.json"
    if path.is_file():
        validate_tasks(json.loads(path.read_bytes()))


def read_measurement(folder: Path, reps: int) -> Measurement:
    """Bind the measured controls to the current physical task."""
    row: Measurement = json.loads((folder / "measurement.json").read_bytes())
    if row["repetitions"] != reps or row.get("task_sha256") != fingerprint(settings(reps)[1]):
        raise ValueError(f"Missing or inconsistent physical task in {folder}")
    if digest(folder / "controls.csv") != row["sha256"]:
        raise ValueError(f"Control changed after verification in {folder}")
    return row


def validate_grids(grids: Sequence[ControlGrid], reps: int) -> None:
    required = {top_name(i) for i in range(1, reps + 1)}
    required.update(bottom_name(i) for i in range(1, reps))
    if tuple(g["step_s"] for g in grids) != tuple(GRIDS):
        raise ValueError("Incomplete replay grid schedule")
    for grid in grids:
        if grid["physical"] is not True or set(grid["events"]) != required:
            raise ValueError("Missing physical event sequence")
        for key in METRICS.values():
            v = grid[key]
            if not isinstance(v, (int, float)) or not np.isfinite(v) or v < 0:
                raise ValueError(f"Invalid {key}")
        for window in grid["events"].values():
            if len(window) != 2 or not np.isfinite(window).all() or not 0 <= window[0] <= window[1]:
                raise ValueError("Invalid event endpoints")


def compare_grids(a: Sequence[ControlGrid], b: Sequence[ControlGrid], reps: int) -> list[GridCheck]:
    validate_grids(a, reps)
    validate_grids(b, reps)
    checks: list[GridCheck] = []
    for x, y in zip(a, b, strict=True):
        offset = max(
            float(np.max(np.abs(np.subtract(times, y["events"][key]))))
            for key, times in x["events"].items()
        )
        delta = {k: y[k] - x[k] for k in METRICS.values()}
        passed = offset <= 0.002 and all(
            abs(d) <= max(1e-6, 0.001 * min(x[k], y[k])) for k, d in delta.items()
        )
        checks.append(
            GridCheck(step_s=x["step_s"], passed=passed, event_error_s=offset, cost_delta=delta)
        )
    return checks


def read_motion(folder: Path, reps: int) -> tuple[Measurement, CubicHermiteSpline]:
    """Validate a measured run and interpolate its absolute rod angles on the verified interval."""
    row = read_measurement(folder, reps)
    if row["physical"] is not True:
        raise ValueError(f"Missing physical replay of {reps} reps in {folder}")
    validate_grids(row["grids"], reps)
    saved = folder / "pose.npz"
    if digest(saved) != row.get("pose_sha256"):
        raise ValueError(f"Trajectory changed after verification in {folder}")
    with np.load(saved) as pose:
        t, q, omega = pose["t"], pose["q"], pose["w"]
    end = row["grids"][-1]["events"][top_name(reps)][1]
    if (
        t.ndim != 1
        or len(t) < 2
        or q.shape != (len(t), 4)
        or omega.shape != q.shape
        or t[0] != 0
        or abs(t[-1] - end) > 8 * np.spacing(end)
    ):
        raise ValueError(f"Pose does not cover measured interval in {folder}")
    return row, CubicHermiteSpline(t, q, omega, extrapolate=False)


def angle_errors(first: CubicHermiteSpline, second: CubicHermiteSpline) -> list[float]:
    """Find extrema of each difference cubic, including those between samples."""
    end = min(first.x[-1], second.x[-1])
    knots = np.union1d(first.x, second.x)
    knots = knots[knots <= end]
    q = second(knots) - first(knots)
    omega = second(knots, 1) - first(knots, 1)
    errors = []
    for i in range(4):
        diff = CubicHermiteSpline(knots, q[:, i], omega[:, i], extrapolate=False)
        roots = diff.derivative().roots(extrapolate=False)
        peak = np.max(np.abs(diff(np.r_[knots, roots[np.isfinite(roots)]])))
        errors.append(float(np.rad2deg(peak)))
    return errors


def compare_case(first: Path, second: Path, reps: int, objective: str) -> Comparison:
    a, pose_a = read_motion(first, reps)
    b, pose_b = read_motion(second, reps)
    checks = compare_grids(a["grids"], b["grids"], reps)
    errors = angle_errors(pose_a, pose_b)
    key = METRICS[objective]
    before, after = a["grids"][-1][key], b["grids"][-1][key]
    if before <= 0:
        raise ValueError("Expected a positive baseline objective")
    return Comparison(
        baseline=before,
        candidate=after,
        delta_pct=100 * (after / before - 1),
        exact_controls=a["sha256"] == b["sha256"],
        grids=checks,
        rod_angle_errors_deg=errors,
        common_end_s=min(pose_a.x[-1], pose_b.x[-1]),
        strict=all(g["passed"] for g in checks) and max(errors) <= 0.5,
        quality=after <= before * 1.005,
    )


def compare_runs(
    baseline: Path, candidate: Path, studies: Sequence[str], objectives: Sequence[str], gate: str
) -> ComparisonReport:
    validate_run(baseline)
    validate_run(candidate)
    rows: dict[str, Comparison] = {}
    for study in studies:
        for objective in objectives:
            folder = Path(study) / objective
            rows[f"{study}_{objective}"] = compare_case(
                baseline / folder, candidate / folder, STUDIES[study], objective
            )
    if gate not in ("strict", "quality"):
        raise ValueError("Unknown comparison gate")
    return ComparisonReport(
        gate=gate, studies=rows, passed=bool(rows) and all(r[gate] for r in rows.values())
    )
