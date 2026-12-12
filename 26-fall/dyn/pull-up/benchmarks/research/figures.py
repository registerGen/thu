"""Render the same selections and matched pairs as the Markdown report."""

from pathlib import Path

import matplotlib as mpl
import numpy as np
from matplotlib.figure import Figure

from pullup.model.protocol import GRIDS

from .mechanics.energy import SEGMENTS
from .mechanics.plots import coordination, joint_work, ledgers
from .objectives.plots import cost_scatter
from .objectives.ranking import representatives
from .optimization.plots import convergence, endpoint_changes
from .optimization.report import trace_groups
from .plotting import COLORS, mark_events
from .presentation import examples, selection_labels
from .records import JOINTS, Row, Tables, verified_scores
from .repetition.plots import ascent_work, phase_work
from .sensitivity.plots import probe_matrix


def save(fig: Figure, out: Path, name: str) -> None:
    fig.savefig(out / (name + ".svg"), metadata={"Date": None})
    fig.savefig(out / (name + ".png"), dpi=160)


def histories(
    source: Path, out: Path, selected: list[str], names: dict[str, str], phases: list[Row]
) -> None:
    for name, axis, lines in (
        ("motion", "Angle (°)", ("elbow flexion", "hip flexion", "trunk tilt", "leg tilt")),
        ("energy", "Energy change (J)", SEGMENTS),
        ("reaction", "Power into distal segment (W)", JOINTS),
    ):
        fig = Figure(figsize=(10, 3.2 * len(selected)), layout="constrained")
        axes = fig.subplots(len(selected), 1, squeeze=False, sharey=True)
        for ax, key in zip(axes.flat, selected, strict=True):
            folder = source / "replays" / key
            filename = f"grid-{len(GRIDS) - 1}.npz" if name == "motion" else "energy.npz"
            with np.load(folder / filename) as z:
                t = z["t"]
                if name == "motion":
                    a, b, c, d = z["q"].T
                    y = np.rad2deg(np.column_stack((b - a, c - d, c + np.pi / 2, d + np.pi / 2)))
                elif name == "energy":
                    y = z["translational_J"] + z["rotational_J"] + z["potential_J"]
                    y -= y[0]
                else:
                    y = z["reaction_W"]
            mark_events(ax, phases, key, hold_color="#dfe9ea", bottom_color="#29364a", width=1)
            for i, line in enumerate(lines):
                ax.plot(t, y[:, i], lw=1.35, color=COLORS[i], label=line.replace("_", " "))
            ax.set_title(names[key], loc="left")
            ax.margins(x=0)
        axes[0, 0].legend(ncols=len(lines), loc="lower right", bbox_to_anchor=(1, 1))
        fig.supxlabel("Time from launch (s)")
        fig.supylabel(axis)
        save(fig, out, name)


def render_pairs(source: Path, out: Path, tables: Tables) -> None:
    pairs = examples(tables)
    if pairs:
        save(ledgers(pairs), out, "ledgers")
    for i, pair in enumerate(pairs, 1):
        save(coordination(source, pair, tables["phases"]), out, f"coordination-{i}")
        if pair["reps"] > 1:
            save(ascent_work(pair, tables["ascents"]), out, f"ascents-{i}")
    for i, ((_, reps), rows) in enumerate(trace_groups(tables).items(), 1):
        save(convergence(rows, reps), out, f"iterations-{i}")


def render(source: Path, out: Path, tables: Tables) -> None:
    out.mkdir()
    groups = tables["comparisons"]
    names = selection_labels(groups)
    with mpl.rc_context(
        {
            "svg.hashsalt": "pullup-research",
            "font.family": "DejaVu Sans",
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "axes.axisbelow": True,
            "grid.alpha": 0.22,
        }
    ):
        save(cost_scatter(groups, tables["scores"]), out, "costs")
        render_pairs(source, out, tables)
        if tables["optimization_pairs"]:
            save(endpoint_changes(tables["optimization_pairs"]), out, "optimization")
        if names:
            covered = [g for g in groups if g["count"]]
            show = next((g for g in covered if g["reps"] == 2), covered[0])
            scores = verified_scores(tables["scores"])
            histories(source, out, representatives([show]), names, tables["phases"])
            save(joint_work(names, scores), out, "work")
            save(phase_work(names, scores, tables["phases"]), out, "repetitions")
            save(probe_matrix(names, tables["sensitivity"]), out, "sensitivity")
