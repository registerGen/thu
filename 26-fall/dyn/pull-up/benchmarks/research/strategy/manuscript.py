"""Postures and height traces from the same replay used for the energy ledger."""

from pathlib import Path

import numpy as np
from scipy.interpolate import CubicHermiteSpline

from pullup.model import PullUpModel, coefficients
from pullup.model.protocol import BODY, GRIDS

from ..archive import load
from ..mechanics.motion import centre_of_mass
from ..pgfplots import entry_comparison
from ..records import Row


def event_history(source: Path, index: Row, case: str, reps: int) -> list[Row]:
    path = source / "replays" / case / "mechanics.json"
    if path.relative_to(source).as_posix() not in index["files"]:
        raise ValueError("Unindexed event history")
    states: list[Row] = load(path)["states"]
    expected = [(i, name) for i in range(1, reps + 1) for name in ("entry", "hold_start", "hold_end")]
    if [(s["rep"], s["event"]) for s in states] != expected:
        raise ValueError("Missing or unordered motion events")
    return states


def double_motion(folder: Path, states: list[Row]) -> CubicHermiteSpline:
    """Match the orientation reconstruction used in event_states without extrapolation."""
    with np.load(folder / f"grid-{len(GRIDS) - 1}.npz") as z:
        pose = CubicHermiteSpline(z["t"], z["q"], z["w"], extrapolate=False)
    if not np.allclose(pose([s["t"] for s in states]), [s["q"] for s in states], rtol=0, atol=1e-10):
        raise ValueError("Replay and event postures disagree")
    return pose


def entry_geometry(source: Path, index: Row, case: str, sixth: Row) -> dict[str, str]:
    """Resolve the COM rise into the four contributions b_i Δsin(q_i)/total mass."""
    states = event_history(source, index, case, 10)
    q = np.array([s["q"] for s in states if s["rep"] in (1, 6) and s["event"] == "entry"])
    shoulders = [PullUpModel(BODY).joint_positions(angles).B[1] for angles in q]
    weight = sum(BODY.masses) * BODY.g
    rise = np.diff(centre_of_mass(q, BODY)[:, 1]).item()
    _, gravity = coefficients(BODY)
    parts = gravity * (np.sin(q[1]) - np.sin(q[0])) / weight
    if (
        sixth["case"] != case
        or sixth["rep"] != 6
        or not np.allclose(
            [rise, rise, rise],
            [parts.sum(), sixth["entry_rise_m"], -sixth["start_U_J"] / weight],
            atol=1e-10,
            rtol=0,
        )
    ):
        raise ValueError("Sixth entry geometry and ascent ledger disagree")
    return dict(
        EntryPoses=entry_comparison(BODY, q[0], q[1]),
        ComRise=f"{100 * rise:.1f}",
        ShoulderRise=f"{100 * (shoulders[1] - shoulders[0]):.2f}",
        ArmContribution=f"{100 * sum(parts[:2]):.1f}",
        TrunkContribution=f"{100 * parts[2]:.1f}",
        LegContribution=f"{100 * parts[3]:.1f}",
    )
