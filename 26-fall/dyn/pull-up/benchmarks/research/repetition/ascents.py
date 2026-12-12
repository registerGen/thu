"""Follow each motion through its ordered ascents, holds and descents."""

import numpy as np

from pullup.model import Trajectory, relative_rates
from pullup.model.protocol import bottom_name, top_name

from ..records import JOINTS, Intervals, Row


def phase_intervals(events: dict[str, tuple[float, float]], reps: int) -> Intervals:
    result: Intervals = []
    begin = 0.0
    for rep in range(1, reps + 1):
        start, stop = events[top_name(rep)]
        result.extend([(f"ascent_{rep}", begin, start), (f"hold_{rep}", start, stop)])
        if rep < reps:
            begin = events[bottom_name(rep)][0]
            result.append((f"descent_{rep}", stop, begin))
    result.append(("whole_motion", 0.0, events[top_name(reps)][1]))
    return result


def event_rows(case: str, run: Trajectory, states: list[Row]) -> list[Row]:
    rows = []
    for s in states:
        q, omega = s["q"], s["omega"]
        omega_rel = relative_rates(omega)
        row: Row = dict(
            case=case,
            rep=s["rep"],
            event=s["event"],
            time_s=s["t"],
            K_J=s["K_J"],
            U_J=s["U_J"],
            E_J=s["E_J"],
            com_y_m=s["com_y_m"],
            com_rise_m=s["com_y_m"] - states[0]["com_y_m"],
            potential_rise_J=s["U_J"] - states[0]["U_J"],
            shoulder_rise_m=(1 + np.sin(q[:2])) @ run.parameters.lengths[:2],
            swing_deg_s=np.rad2deg(abs(omega_rel[2])),
        )
        for i, joint in enumerate(JOINTS):
            row[joint + "_deg"] = np.rad2deg(q[i + 1] - q[i])
            row[joint + "_deg_s"] = np.rad2deg(omega_rel[i])
        rows.append(row)
    return rows


def ascent_rows(states: list[Row], phases: list[Row]) -> list[Row]:
    """Each signed contribution is relative to ascent 1 of this very law."""
    costs = {p["phase"]: p for p in phases}
    first = costs["ascent_1"]
    rows = []
    count = len(states) // 3
    for i in range(count):
        start, end, _ = states[i * 3 : i * 3 + 3]
        cost = costs[f"ascent_{i + 1}"]
        terms = dict(
            start_K_J=states[0]["K_J"] - start["K_J"],
            start_U_J=states[0]["U_J"] - start["U_J"],
            end_K_J=end["K_J"] - states[1]["K_J"],
            end_U_J=end["U_J"] - states[1]["U_J"],
            loss_J=cost["dissipated_J"] - first["dissipated_J"],
            absorption_J=first["negative_J"] - cost["negative_J"],
        )
        delta = cost["positive_J"] - first["positive_J"]
        rows.append(
            dict(
                case=cost["case"],
                rep=i + 1,
                initial=i == 0,
                final=i == count - 1,
                entry_K_J=start["K_J"],
                entry_U_J=start["U_J"],
                entry_rise_m=start["com_rise_m"],
                positive_J=cost["positive_J"],
                absorbed_J=-cost["negative_J"],
                dissipated_J=cost["dissipated_J"],
                hold_J=costs[f"hold_{i + 1}"]["positive_J"],
                preceding_descent_J=costs[f"descent_{i}"]["positive_J"] if i else None,
                delta_positive_J=delta,
                **terms,
                residual_J=delta - sum(terms.values()),
            )
        )
    return rows


def repeated_metrics(states: list[Row], costs: list[Row]) -> Row:
    """Use the same event sequence on each grid, excluding the launch from bottom means."""
    if len(states) == 3:
        return {}
    later = [p for p in costs if p["phase"].startswith("ascent_")][1:]
    return dict(
        mean_bottom_K_J=float(np.mean([s["K_J"] for s in states[3::3]])),
        mean_bottom_U_J=float(np.mean([s["U_J"] - states[0]["U_J"] for s in states[3::3]])),
        mean_later_work_J=float(np.mean([c["positive_J"] for c in later])),
        **{
            j + "_descent_absorption_J": -sum(
                c[j + "_negative_J"] for c in costs if c["phase"].startswith("descent_")
            )
            for j in JOINTS
        },
    )


def ascent_changes(a: Row, b: Row) -> Row:
    fields = ("entry_K_J", "entry_U_J", "positive_J", "absorbed_J", "dissipated_J", "hold_J")
    return dict(rep=a["rep"], **{"delta_" + k: b[k] - a[k] for k in fields})
