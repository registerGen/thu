"""Explain the changes in work and squared torque between paired motions."""

from math import sqrt

from ..records import JOINTS, SWING_METRICS, Row, Tables, by_case, ranges
from ..repetition.ascents import ascent_changes


def decompose(a: Row, b: Row) -> Row:
    """Symmetric duration/intensity decomposition and signed work difference."""
    duration_a, duration_b = a["finish_s"], b["finish_s"]
    tau_act_rms_sq_a, tau_act_rms_sq_b = a["squared_Nm2s"] / duration_a, b["squared_Nm2s"] / duration_b
    duration = (duration_b - duration_a) * (tau_act_rms_sq_b + tau_act_rms_sq_a) / 2
    intensity = (tau_act_rms_sq_b - tau_act_rms_sq_a) * (duration_b + duration_a) / 2
    work = dict(
        kinetic_J=b["delta_K_J"] - a["delta_K_J"],
        potential_J=b["delta_U_J"] - a["delta_U_J"],
        loss_J=b["dissipated_J"] - a["dissipated_J"],
        absorption_J=a["negative_J"] - b["negative_J"],
    )
    delta_w_pos = b["positive_J"] - a["positive_J"]
    delta_i2 = b["squared_Nm2s"] - a["squared_Nm2s"]
    return dict(
        **{k: b[k] - a[k] for k in a if k.startswith("mean_") or k.endswith("_descent_absorption_J")},
        delta_positive_J=delta_w_pos,
        **work,
        work_residual_J=delta_w_pos - sum(work.values()),
        delta_squared_Nm2s=delta_i2,
        duration_Nm2s=duration,
        intensity_Nm2s=intensity,
        torque_residual_Nm2s=delta_i2 - duration - intensity,
        a_rms_Nm=sqrt(tau_act_rms_sq_a),
        b_rms_Nm=sqrt(tau_act_rms_sq_b),
        delta_finish_s=duration_b - duration_a,
        **{"delta_" + k: b[k] - a[k] for k in SWING_METRICS},
    )


def phase_changes(a: Row, b: Row) -> list[Row]:
    rows = []
    for joint in JOINTS:
        row: Row = dict(phase=a["phase"], joint=joint)
        for name in ("positive_J", "negative_J", "dissipated_J", "reaction_J", "squared_Nm2s"):
            k = joint + "_" + name
            row["delta_" + name] = b[k] - a[k]
        for prefix, r in (("a_", a), ("b_", b)):
            duration = r["duration_s"]
            row[prefix + "rms_Nm"] = sqrt(r[joint + "_squared_Nm2s"] / duration) if duration else None
            row[prefix + "rms_deg_s"] = r.get(joint + "_rms_deg_s")
        rows.append(row)
    return rows


def compare_pairs(pairs: list[Row], tables: Tables) -> Tables:
    """Compare second minus first, including pairs whose two laws coincide."""
    replay = by_case(tables["grids"])
    costs = by_case(tables["phases"])
    climbs = by_case(tables["ascents"])
    balances, joints, repetitions = [], [], []
    for pair in pairs:
        a, b = pair["a_case"], pair["b_case"]
        changes = [decompose(x, y) for x, y in zip(replay[a], replay[b], strict=True)]
        final = changes[-1]
        balances.append({**pair, **final, **ranges(changes, final)})
        for x, y in zip(costs[a], costs[b], strict=True):
            joints.extend(dict(pair=pair["pair"], **r) for r in phase_changes(x, y))
        for x, y in zip(climbs[a], climbs[b], strict=True):
            repetitions.append(dict(pair=pair["pair"], **ascent_changes(x, y)))
    return dict(decomposition=balances, joint_changes=joints, ascent_changes=repetitions)


def largest_loading(pair: Row, joints: list[Row]) -> Row:
    phases = (r for r in joints if r["pair"] == pair["pair"] and r["phase"] != "whole_motion")
    return max(phases, key=lambda r: abs(r["delta_squared_Nm2s"]))
