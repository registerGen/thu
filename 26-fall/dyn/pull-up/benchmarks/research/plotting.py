"""Common styling and event markers for research plots."""

from matplotlib.axes import Axes

from .records import Row

COLORS = ("#00756c", "#c85825", "#415aa1", "#8d4985")


def mark_events(
    ax: Axes, phases: list[Row], case: str, *, hold_color: str, bottom_color: str, width: float
) -> None:
    for phase in phases:
        if phase["case"] != case:
            continue
        if phase["phase"].startswith("hold_"):
            ax.axvspan(phase["begin_s"], phase["end_s"], color=hold_color)
        elif phase["phase"].startswith("descent_"):
            ax.axvline(phase["end_s"], color=bottom_color, lw=width, ls="--")
