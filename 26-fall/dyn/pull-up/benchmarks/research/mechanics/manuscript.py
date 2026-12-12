"""Course manuscript data for mechanics."""

from math import sqrt
from pathlib import Path

import numpy as np

from pullup.model import anatomical_angles
from pullup.model.protocol import BODY, GRIDS
from pullup.storage import read_control

from ..pgfplots import coordinates, plot, poses, trace
from ..records import JOINTS, Row, Tables
from ..strategy.manuscript import double_motion, event_history
from ..tex import ARCHIVE, rows
from .motion import centre_of_mass


def cost_ledger(pairs: list[Row]) -> dict[str, str]:
    results = dict(
        Ledger=rows(
            [
                str(r["reps"]),
                "ABCD"[i % 4],
                *[
                    f"{r[k]:+.2f}"
                    for k in ("delta_positive_J", "kinetic_J", "potential_J", "loss_J", "absorption_J")
                ],
            ]
            for i, r in enumerate(pairs)
            if i % 4 < 2
        ),
    )
    ten = [p for p in pairs if p["reps"] == 10]
    results["ElbowMin"] = f"{min(r['min_elbow_descent_absorption_J'] for r in ten):.0f}"
    results["ElbowMax"] = f"{max(r['max_elbow_descent_absorption_J'] for r in ten):.0f}"
    results["TenWork"] = f"{ten[0]['delta_positive_J']:.0f}"
    results["TenLoss"] = f"{ten[0]['loss_J']:.0f}"
    for name, fields in (
        (
            "Braking",
            ("elbow_descent_absorption_J", "shoulder_descent_absorption_J", "hip_descent_absorption_J"),
        ),
        ("WorkParts", ("absorption_J", "loss_J", "terminal")),
    ):
        results[name] = "\n".join(
            plot(
                f"bar{j}",
                (
                    (i + 1, r[field] if field != "terminal" else r["kinetic_J"] + r["potential_J"])
                    for i, r in enumerate(ten)
                ),
            )
            for j, field in enumerate(fields)
        )
    return results


def joint_budget(changes: list[Row], pair: Row) -> str:
    """Close the whole-task ledger by joint, counting negative work as positive absorption."""
    selected = [r for r in changes if r["pair"] == pair["pair"] and r["phase"] == "whole_motion"]
    joints = {r["joint"]: r for r in selected}
    if len(selected) != len(JOINTS) or set(joints) != set(JOINTS):
        raise ValueError("Incomplete joint budget")
    values = np.array(
        [
            [
                r["delta_squared_Nm2s"],
                r["delta_positive_J"],
                -r["delta_negative_J"],
                r["delta_dissipated_J"],
            ]
            for r in (joints[key] for key in JOINTS)
        ]
    )
    totals = [pair[key] for key in ("delta_squared_Nm2s", "delta_positive_J", "absorption_J", "loss_J")]
    if not np.allclose(values.sum(axis=0), totals, atol=1e-7, rtol=1e-10):
        raise ValueError("Joint changes do not match whole-motion costs")
    return rows(
        [joint, f"{burden / 1000:+.2f}", f"{output:+.2f}", f"{absorbed:+.2f}", f"{loss:+.2f}"]
        for joint, (burden, output, absorbed, loss) in zip(("肘", "肩", "髋"), values, strict=True)
    )


def hip_histories(source: Path, index: Row, tables: Tables, pair: Row) -> dict[str, str]:
    """Compare the two baseline solves initialized from the published double W."""
    samples = []
    hip = []
    marks = {}
    lines: dict[str, list[str]] = {}
    for j, key in enumerate(("a_case", "b_case")):
        case = pair[key]
        folder = source / "replays" / case
        for name in (f"grid-{len(GRIDS) - 1}.npz", "energy.npz"):
            if (folder / name).relative_to(source).as_posix() not in index["files"]:
                raise ValueError("Unindexed motion history")
        states = event_history(source, index, case, 2)
        pose = double_motion(folder, states)
        arm = ("W", "T")[j]
        label = ("正功", "力矩")[j]
        if j == 0:
            marks["Model"] = coordinates(BODY, np.asarray(pose(2.5), dtype=float))
        # Two common clock readings complement the event-aligned snapshots.
        times = [0.0, 2.0, states[1]["t"], states[2]["t"], 3.6, states[3]["t"], states[4]["t"]]
        samples.append((label, [(time, np.asarray(pose(time), dtype=float)) for time in times]))
        law, sha = read_control(ARCHIVE / "controls" / (case.split("-", 1)[1] + ".csv"))
        if case != f"2-{sha}":
            raise ValueError("Incorrect two-repetition control")
        with np.load(folder / "energy.npz") as z:
            t = z["t"]
            events = np.array([s["t"] for s in states])
            anchors = np.r_[events, law.times[law.times < t[-1]]]
            energy = z["translational_J"][:, -1] + z["rotational_J"][:, -1] + z["potential_J"][:, -1]
            q = np.asarray(pose(t), dtype=float)
            heights = centre_of_mass(q, BODY)[:, 1]
            shoulder = np.sin(q[:, :2]) @ BODY.lengths[:2]
            for key, values in (
                ("Flexion", np.rad2deg(anatomical_angles(q)[:, 2])),
                ("ShoulderHeight", 100 * (shoulder - shoulder[0])),
                ("ComHeight", 100 * (heights - heights[0])),
                ("Moment", z["torque_Nm"][:, 2]),
                ("Rate", z["relative_rad_s"][:, 2]),
                ("Power", z["power_W"][:, 2]),
                ("Reaction", z["reaction_W"][:, 2]),
                ("LegEnergy", energy - energy[0]),
            ):
                lines.setdefault(key, []).append(trace(f"law{j}", t, values, anchors))
            marks["Events" + arm] = rf"\eventmarks{{{arm}}}" + "".join(
                f"{{{v:.6f}}}" for v in events[1:]
            )
        for phase, caption in (
            ("ascent_1", "首次上拉"),
            ("descent_1", "回落"),
            ("ascent_2", "再次上拉"),
        ):
            r = next(s for s in tables["phases"] if s["case"] == case and s["phase"] == phase)
            if phase == "descent_1":
                precision = 3 if j == 0 else 1
                marks["HipLoss" + arm] = f"{r['hip_dissipated_J']:.{precision}f}"
            if j == 0 and phase == "ascent_2":
                marks["HipNet"] = f"{r['hip_positive_J'] + r['hip_negative_J']:.2f}"
                for name, field in (
                    ("TrunkDrive", "hip_active_proximal_J"),
                    ("LegForce", "hip_reaction_J"),
                    ("LegDrive", "hip_active_distal_J"),
                    ("LegDamp", "hip_passive_distal_J"),
                    ("LegGain", "legs_delta_J"),
                ):
                    marks[name] = f"{r[field]:.2f}"
            hip.append(
                [
                    label,
                    caption,
                    f"{sqrt(r['hip_squared_Nm2s'] / r['duration_s']):.2f}",
                    f"{r['hip_rms_deg_s']:.2f}",
                    f"{r['hip_positive_J']:.2f}",
                    f"{r['hip_negative_J']:.2f}",
                    f"{r['hip_reaction_J']:+.2f}",
                ]
            )
    result = {k: "\n".join(v) for k, v in lines.items()}
    return dict(result, **marks, Poses=poses(BODY, samples), Hip=rows(hip))
