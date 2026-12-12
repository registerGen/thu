"""Figures for objectives from verified evidence."""

from matplotlib.figure import Figure

from ..plotting import COLORS
from ..presentation import pool_label
from ..records import MODES, Row, verified_pool


def cost_scatter(groups: list[Row], scores: list[Row]) -> Figure:
    fig = Figure(figsize=(11, 3.7), layout="constrained")
    fig.suptitle("Observed costs by repetition count")
    for ax, group in zip(fig.subplots(1, 3).flat, groups, strict=True):
        ax.set_title(pool_label(group), loc="left")
        if not group["count"]:
            ax.text(0.5, 0.5, "No eligible replay", ha="center", transform=ax.transAxes)
            ax.set_axis_off()
            continue
        for s in verified_pool(scores, group["reps"]):
            ax.scatter(s["positive_J"], s["squared_Nm2s"] / 1000, color="#8190a2", s=24)
            for i, mode in enumerate(MODES):
                if group[mode] == s["case"]:
                    ax.scatter(
                        s["positive_J"],
                        s["squared_Nm2s"] / 1000,
                        marker=("s", "D")[i],
                        c=COLORS[i],
                        s=(80, 38)[i],
                        zorder=3,
                    )
        ax.margins(0.12)
    fig.supxlabel("Positive work (J)     ·     square  W     /     diamond  T")
    fig.supylabel("Squared torque (10³ N² m² s)")
    return fig
