"""Figures for optimization from verified evidence."""

from matplotlib.figure import Figure

from ..plotting import COLORS
from ..records import MODES, Row


def convergence(traces: list[Row], reps: int) -> Figure:
    fig = Figure(figsize=(11, 6.5), layout="constrained")
    fig.suptitle(f"IPOPT diagnostics   ·   {reps} rep" + ("s" if reps != 1 else ""))
    axes = fig.subplots(3, 2, sharex=True)
    for j, mode in enumerate(MODES):
        axes[0, j].set_title(("Work", "Squared torque")[j], loc="left")
        series = {}
        for row in traces:
            if row["mode"] == mode:
                series.setdefault((row["trial"], row["start"]), []).append(row)
        for i, (key, text) in enumerate(
            (
                ("transcription_cost", "Solver objective"),
                ("primal_residual", "Primal"),
                ("dual_residual", "Dual"),
            )
        ):
            ax = axes[i, j]
            if j == 0:
                ax.set_ylabel(text)
            for n, ((setting, start), samples) in enumerate(series.items()):
                ax.plot(
                    [p["iteration"] for p in samples],
                    [p[key] for p in samples],
                    color=COLORS[n],
                    label=f"{start[0].upper()} · {setting}",
                    lw=1.1,
                    ls="--" if setting == "budget" else "-",
                )
            if i and any(r[key] and r[key] > 0 for r in traces if r["mode"] == mode):
                ax.set_yscale("log")
        if series:
            axes[0, j].legend(loc="lower right", bbox_to_anchor=(1, 1), ncols=2, fontsize=8)
    fig.supxlabel("Iteration")
    return fig


def endpoint_changes(pairs: list[Row]) -> Figure:
    """Align cost and swing changes by pair number in the report."""
    fig = Figure(figsize=(12, 1.6 + 0.36 * len(pairs)), layout="constrained")
    fig.suptitle("Change between saved optimization endpoints", weight="bold")
    axes = fig.subplots(1, 4, sharey=True)
    fields = (
        ("percent_positive_J", "Work (%)"),
        ("percent_squared_Nm2s", "Squared torque (%)"),
        ("delta_peak_swing_deg_s", "Peak swing (°/s)"),
        ("delta_rms_swing_deg_s", "RMS swing (°/s)"),
    )
    for ax, (field, label), color in zip(axes, fields, COLORS, strict=True):
        ax.set_title(label, fontsize=11)
        ax.axvline(0, color="#61707d", lw=0.9)
        for i, row in enumerate(pairs):
            value = row[field]
            if value is not None:
                ax.plot([0, value], [i, i], lw=2, color=color)
                ax.scatter(value, i, color=color, zorder=3)
        ax.margins(x=0.12)
    axes[0].set_yticks(
        range(len(pairs)),
        [f"{i}   ·   {r['reps']} × {r['mode']}   ·   {r['kind']}" for i, r in enumerate(pairs, 1)],
    )
    axes[0].invert_yaxis()
    return fig
