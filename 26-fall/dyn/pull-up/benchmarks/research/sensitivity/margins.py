"""Check measured constraint margins on selected controls."""

from pathlib import Path

from pullup.model.protocol import settings, top_name

from ..archive import load
from ..records import MODES, Row
from ..repetition.ascents import phase_intervals


def deadlines(events: Row, reps: int) -> list[Row]:
    protocol, _ = settings(reps)
    previous = 0.0
    rows = []
    for rep in range(1, reps + 1):
        if top_name(rep) not in events:
            break
        end = events[top_name(rep)][1]
        elapsed = end - previous
        rows.append(
            dict(
                limit="deadline",
                side="upper",
                value=elapsed,
                margin=protocol.limit(rep) - elapsed,
                unit="s",
                time_s=end,
                phase=f"hold_{rep}",
                initial_equality=False,
            )
        )
        previous = end
    return rows


def margins(grid: Row, reps: int) -> list[Row]:
    """Holds include both endpoints. The measured bottom ends the descent."""
    events = grid["events"]["windows"]
    intervals = phase_intervals(events, reps)[:-1]
    rows = []
    for name, bounds in grid["measured"]["prefix_extrema"].items():
        for side, key in (("lower", "minimum"), ("upper", "maximum")):
            t = bounds[key + "_time_s"]
            phase = next(
                label
                for label, _, end in intervals
                if t < end or (t == end and not label.startswith("ascent"))
            )
            margin = bounds[side + "_margin"]
            rows.append(
                dict(
                    limit=name,
                    side=side,
                    value=bounds[key],
                    margin=margin,
                    unit=bounds["unit"],
                    time_s=t,
                    phase=phase,
                    initial_equality=t == 0 and margin == 0,
                )
            )
    return rows + deadlines(events, reps)


def selected_margins(groups: list[Row], replays: Path) -> list[Row]:
    result = []
    for g in groups:
        if not g["count"]:
            continue
        for mode in MODES:
            case = g[mode]
            grid = load(replays / case / "audit.json")["grids"][-1]
            for row in margins(grid, g["reps"]):
                result.append(dict(case=case, reps=g["reps"], selection=mode, **row))
    return result
