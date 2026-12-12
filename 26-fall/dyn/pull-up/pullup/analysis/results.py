"""Export the verified law and measured prefix independently of any optimizer."""

import csv
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from textwrap import fill
from time import perf_counter
from typing import Any

from pullup.model import Trajectory
from pullup.model.metrics import phase_rows
from pullup.model.protocol import settings, top_name
from pullup.records import ControlGrid, FrozenReference, Measurement
from pullup.storage import atomic, data, digest, fingerprint, read_control, save_npz
from pullup.verification import verify
from pullup.verification.replay import GridRecord, grid_record

from .compare import compare_grids

JOINTS = ("elbow", "shoulder", "hip")


def control_grid(g: GridRecord, reps: int) -> ControlGrid:
    return ControlGrid(
        step_s=g["measured"]["step_s"],
        events=g["events"]["windows"],
        physical=not g["reason"] and g["physical_prefix_reps"] == reps,
        reason=g["reason"],
        work_J=g["measured"].get("work_J"),
        torque2=g["measured"].get("torque2"),
        dissipated_J=g["measured"].get("dissipated_J"),
        energy_residual_J=g["measured"].get("energy_residual_J"),
    )


def measure(
    source: Path,
    reps: int,
    dest: Path,
    *,
    expected_hash: str | None = None,
    plots: bool = False,
) -> Measurement:
    started = perf_counter()
    curve, identity = read_control(source)
    if expected_hash is not None and identity != expected_hash:
        raise ValueError(f"Control digest mismatch in {source}")
    with atomic(dest / "controls.csv") as target:
        target.write(source.read_bytes())
    if digest(dest / "controls.csv") != identity:
        raise ValueError("Control changed while copying")
    protocol, bounds = settings(reps)
    audit, motion = verify(curve, reps, motion_bounds=bounds)
    verification_s = perf_counter() - started
    grids = [control_grid(grid_record(g), reps) for g in audit.grids]
    row = Measurement(
        repetitions=reps,
        task_sha256=fingerprint(bounds),
        sha256=identity,
        physical=audit.verified,
        reason=audit.reason,
        grids=grids,
        verification_s=verification_s,
    )
    data(dest / "audit.json", audit)
    if audit.verified:
        if motion is None or motion.cumulative_work is None:
            raise ValueError("Missing verified trajectory or work integrals")
        if motion.cumulative_dissipation is None:
            raise ValueError("Missing damping integrals")
        save_npz(
            dest / "pose.npz",
            t=motion.times,
            q=motion.q,
            w=motion.omega,
            u=motion.tau_act,
            work=motion.cumulative_work,
            passive_Nm=motion.tau_damp,
            net_Nm=motion.tau_net,
            dissipated_J=motion.cumulative_dissipation,
        )
        row["pose_sha256"] = digest(dest / "pose.npz")
        intervals = protocol.measured_phases(grids[-1]["events"])
        table(dest / "phases.csv", phase_rows(motion, curve, intervals))
        if plots:
            plot_motion(dest, motion)
    row["export_s"] = perf_counter() - started - verification_s
    data(dest / "measurement.json", row)
    return row


def summarize(row: Measurement, reference: FrozenReference | None = None) -> dict[str, Any]:
    fine = row["grids"][-1]
    reps = row["repetitions"]
    finish = fine["events"].get(top_name(reps), (None, None))[1]
    result: dict[str, Any] = dict(
        physical=row["physical"],
        dissipated_J=fine.get("dissipated_J"),
        energy_residual_J=fine.get("energy_residual_J"),
        reason=row["reason"],
        sha256=row["sha256"],
        work_J=fine["work_J"],
        torque2=fine["torque2"],
        completion_s=finish,
        events=fine["events"],
        verification_s=row["verification_s"],
        export_s=row.get("export_s"),
        passed=row["physical"],
    )
    if reference and row["task_sha256"] != reference["task_sha256"]:
        raise ValueError("Frozen reference uses a different physical task")
    if reference and row["physical"]:
        checks = compare_grids(reference["grids"], row["grids"], reps)
        result.update(
            target_checks=checks,
            exact_reference=row["sha256"] == reference["sha256"],
            passed=all(c["passed"] for c in checks) and row["sha256"] == reference["sha256"],
        )
    return result


def table(path: Path, rows: Sequence[Mapping[str, object]]) -> None:
    if not rows:
        return
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def plot_motion(dest: Path, motion: Trajectory) -> None:
    assert motion.cumulative_work is not None
    from matplotlib.figure import Figure

    fig = Figure(figsize=(10, 7), layout="constrained")
    torque, power, work = fig.subplots(3, 1, sharex=True)
    for axis, series, label in (
        (torque, motion.tau_act, "Torque (N m)"),
        (power, motion.joint_power, "Power (W)"),
        (work, motion.cumulative_work[:, 0], "Positive work (J)"),
    ):
        axis.axhline(0, color="#888888", linewidth=0.6)
        for name, values, color in zip(JOINTS, series.T, ("#2468ac", "#d6604d", "#21815b"), strict=True):
            axis.plot(motion.times, values, label=name.title(), color=color, linewidth=1.2)
        axis.set_ylabel(label)
        axis.grid(alpha=0.2)
        axis.margins(x=0)
    torque.legend(ncols=3)
    work.set_xlabel("Elapsed time (s)")
    fig.savefig(dest / "joints.png", dpi=160)


def profile_stages(root: Path) -> dict[str, object]:
    """Stage sums can exceed wall time if independent branches run concurrently."""
    rows = []
    fields = (
        "status",
        "iterations",
        "variables",
        "constraints",
        "cache_hit",
        "build_s",
        "first_iteration_s",
        "solve_s",
        "projection_s",
        "replay_s",
        "io_s",
        "elapsed_s",
        "primal_residual",
        "dual_residual",
        "mesh_ok",
        "planned_ok",
        "physical",
        "work_J",
        "torque2",
        "reason",
    )
    for file in sorted((root / "stages").rglob("stage.json")):
        stage = json.loads(file.read_bytes())
        rows.append({"stage": str(file.parent.relative_to(root)), **{k: stage.get(k) for k in fields}})
    table(root / "stages.csv", rows)
    totals = {
        name: sum(r.get(name) or 0 for r in rows)
        for name in ("build_s", "solve_s", "projection_s", "replay_s", "io_s")
        if any(r.get(name) is not None for r in rows)
    }
    return dict(
        stage_count=len(rows), stage_sums=totals, cache_hits=sum(bool(row["cache_hit"]) for row in rows)
    )


def report(root: Path, summary: dict[str, Any]) -> None:
    def number(x: float | None) -> str:
        return "–" if x is None else f"{x:.6f}"

    lines = [
        "# Pull-up results",
        "",
        f"Elapsed time was {summary['elapsed_s']:.2f} s.",
        "",
        "| Case | Physical | Work (J) | Torque² ((N m)² s) | Finish (s) |",
        "|---|---|---:|---:|---:|",
    ]
    for name, result in summary["studies"].items():
        values = [
            name,
            str(result["physical"]),
            *(number(result[k]) for k in ("work_J", "torque2", "completion_s")),
        ]
        lines.append("| " + " | ".join(values) + " |")
    lines.extend(["", "| Case | IPOPT status |", "|---|---|"])
    for name, result in summary["studies"].items():
        lines.append(f"| {name} | {result.get('status', 'replay')} |")
    lines += [
        "",
        fill(
            "Each score ends at the measured completion of the last hold. "
            "A feasible solution at the iteration limit provides an upper bound. "
            "See each audit for all three grids, event times and margins.",
            width=80,
        ),
    ]
    for name, result in summary["studies"].items():
        if not result["passed"]:
            lines.extend(
                ["", fill(f"**{name}** {result['reason'] or 'Failed reference checks'}", width=80)]
            )
    (root / "report.md").write_text("\n".join(lines) + "\n")
