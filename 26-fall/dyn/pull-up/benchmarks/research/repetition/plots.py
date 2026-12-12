"""Figures for repetition from verified evidence."""

import numpy as np
from matplotlib.figure import Figure

from ..plotting import COLORS
from ..presentation import label
from ..records import Row


def ascent_work(pair: Row, climbs: list[Row]) -> Figure:
    fig = Figure(figsize=(11, 5.6), layout="constrained")
    fig.suptitle(f"Ascent work relative to the first ascent   ·   {label(pair)}")
    axes = fig.subplots(2, 2, sharex=True, sharey="row")
    for col, key in enumerate(("a_case", "b_case")):
        rows = [r for r in climbs if r["case"] == pair[key]]
        x = [r["rep"] for r in rows]
        top, ax = axes[:, col]
        top.set_title(("Work", "Squared torque")[col], loc="left")
        for i, (field, text) in enumerate((("start_K_J", "Kinetic"), ("start_U_J", "Potential"))):
            top.plot(x, [-r[field] for r in rows], marker="o", color=COLORS[i], label=text)
        for i, (a, b, text) in enumerate(
            (
                ("start_K_J", "start_U_J", "Start"),
                ("end_K_J", "end_U_J", "End"),
                ("loss_J", None, "Loss"),
                ("absorption_J", None, "Absorbed"),
            )
        ):
            ax.bar(
                np.array(x) + (i - 1.5) * 0.19,
                [r[a] + (r[b] if b else 0) for r in rows],
                0.18,
                label=text,
                color=COLORS[i],
            )
        ax.plot(x, [r["delta_positive_J"] for r in rows], "D-", ms=4, color="#263445", label="Total")
        ax.axhline(0, color="#687681", lw=0.7)
        ax.set_xticks(x)
    axes[0, 0].set_ylabel("Entry above hang (J)")
    axes[1, 0].set_ylabel("Contributions (J)")
    for ax in axes[:, 1]:
        ax.legend(loc="lower right", bbox_to_anchor=(1, 1), ncols=5, fontsize=8)
    fig.supxlabel("Repetition")
    return fig


def phase_work(names: dict[str, str], index: dict[str, Row], phases: list[Row]) -> Figure:
    longest = max(index[k]["reps"] for k in names)
    selected = [k for k in names if index[k]["reps"] == longest]
    fig = Figure(figsize=(10, 3.1 * len(selected)), layout="constrained")
    axes = fig.subplots(len(selected), 1, squeeze=False, sharey=True)
    for ax, key in zip(axes.flat, selected, strict=True):
        x = np.arange(1, longest + 1)
        base = np.zeros(longest)
        work = {p["phase"]: p["positive_J"] for p in phases if p["case"] == key}
        for i, phase in enumerate(("ascent", "hold", "descent")):
            values = [work.get(f"{phase}_{n}", 0) for n in x]
            ax.bar(x, values, bottom=base, color=COLORS[i], label=phase)
            base += values
        ax.set_xticks(x)
        ax.set_title(names[key], loc="left")
    axes[0, 0].legend(ncols=3, loc="lower right", bbox_to_anchor=(1, 1))
    fig.supxlabel("Repetition including the following descent, where present")
    fig.supylabel("Positive work (J)")
    return fig
