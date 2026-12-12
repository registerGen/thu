"""Figures for sensitivity from verified evidence."""

from matplotlib.figure import Figure

from ..plotting import COLORS
from ..records import Row
from .probes import PROBES


def probe_matrix(names: dict[str, str], probes: list[Row]) -> Figure:
    fig = Figure(figsize=(9, 1.6 + 0.43 * len(names)), layout="constrained")
    ax = fig.subplots()
    ax.grid(False)
    results = {(r["case"], r["probe"]): r["passed"] for r in probes}
    for y, key in enumerate(names):
        for x, probe in enumerate(PROBES):
            passed = results.get((key, probe))
            color = "#65707f" if passed is None else COLORS[int(not passed)]
            ax.barh(y, 0.98, left=x - 0.49, height=0.92, color=color)
            ax.text(
                x,
                y,
                "—" if passed is None else "Pass" if passed else "Fail",
                color="white",
                ha="center",
                va="center",
                weight="bold",
            )
    ax.set_yticks(range(len(names)), list(names.values()))
    ax.set_xticks(range(len(PROBES)), list(PROBES.values()))
    ax.xaxis.tick_top()
    ax.invert_yaxis()
    ax.margins(0)
    return fig
