"""Figures for mechanics from verified evidence."""

from pathlib import Path

import numpy as np
from matplotlib.figure import Figure

from ..plotting import COLORS, mark_events
from ..presentation import label
from ..records import JOINTS, Row


def coordination(source: Path, pair: Row, phases: list[Row]) -> Figure:
    fig = Figure(figsize=(12, 6.3), layout="constrained")
    axes = fig.subplots(3, 2, sharex=True, sharey="row")
    fig.suptitle(f"Joint coordination   ·   {label(pair)}")
    for col, key in enumerate(("a_case", "b_case")):
        case = pair[key]
        axes[0, col].set_title(
            ("Work", "Squared torque")[col] + "   ·   " + case.split("-")[1][:8], loc="left", fontsize=10
        )
        with np.load(source / "replays" / case / "energy.npz") as law:
            for i, (field, unit) in enumerate(
                (
                    ("torque_Nm", "Moment (N m)"),
                    ("relative_rad_s", "Rate (rad/s)"),
                    ("power_W", "Power (W)"),
                )
            ):
                ax = axes[i, col]
                ax.axhline(0, color="#687681", lw=0.7)
                if col == 0:
                    ax.set_ylabel(unit)
                mark_events(ax, phases, case, hold_color="#e0e7ec", bottom_color="#657283", width=0.9)
                for j, joint in enumerate(JOINTS):
                    ax.plot(law["t"], law[field][:, j], lw=1.15, color=COLORS[j], label=joint)
                ax.margins(x=0.01)
    axes[0, 1].legend(loc="lower right", bbox_to_anchor=(1, 1), ncols=3, fontsize=9)
    fig.supxlabel("Time from launch (s)")
    return fig


def ledgers(rows: list[Row]) -> Figure:
    fig = Figure(figsize=(12, 1.8 + 0.7 * len(rows)), layout="constrained")
    fig.suptitle("Torque minus work selection   ·   contributions and total")
    axes = fig.subplots(1, 2, sharey=True)
    for ax, fields, names, total, unit in zip(
        axes,
        (("kinetic_J", "potential_J", "loss_J", "absorption_J"), ("duration_Nm2s", "intensity_Nm2s")),
        (("Kinetic", "Potential", "Damping", "Absorbed"), ("Duration", "Intensity")),
        ("delta_positive_J", "delta_squared_Nm2s"),
        ("Positive work (J)", "Squared torque (N² m² s)"),
        strict=True,
    ):
        y = np.arange(len(rows))
        for i, (key, name) in enumerate(zip(fields, names, strict=True)):
            ax.barh(
                y + (i - (len(fields) - 1) / 2) * 0.18,
                [r[key] for r in rows],
                height=0.17,
                color=COLORS[i],
                label=name,
            )
        ax.scatter(
            [r[total] for r in rows], y, marker="D", color="#263445", s=22, zorder=3, label="Total"
        )
        ax.axvline(0, color="#687681", lw=0.7)
        ax.set_xlabel(unit)
        ax.legend(loc="lower left", bbox_to_anchor=(0, 1), ncols=5, fontsize=8)
    axes[0].set_yticks(range(len(rows)), [label(p) for p in rows])
    axes[0].invert_yaxis()
    return fig


def joint_work(names: dict[str, str], index: dict[str, Row]) -> Figure:
    fig = Figure(figsize=(10, 2 + 0.45 * len(names)), layout="constrained")
    ax = fig.subplots()
    y = np.arange(len(names))
    for part in ("positive", "negative"):
        base = np.zeros(len(names))
        for i, joint in enumerate(JOINTS):
            widths = np.array([index[k][f"{joint}_{part}_J"] / index[k]["reps"] for k in names])
            ax.barh(y, widths, left=base, color=COLORS[i], label=joint if part == "positive" else None)
            base += widths
    ax.axvline(0, color="#223549", lw=1)
    ax.set_yticks(y, list(names.values()))
    ax.invert_yaxis()
    ax.set_xlabel("Mean signed actuator work per repetition (J)")
    ax.legend(ncols=3, loc="lower center", bbox_to_anchor=(0.5, 1))
    return fig
