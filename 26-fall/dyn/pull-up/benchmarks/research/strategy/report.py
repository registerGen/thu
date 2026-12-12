"""Findings and Markdown for strategy."""

from ..presentation import plot, table
from ..records import SWING_METRICS, Row


def swing_finding(r: Row) -> Row:
    return dict(
        topic="strategy",
        reps=r["reps"],
        cases=[r["case"]],
        evidence=["scores", "bottoms", "phases"],
        observation=(
            f"Leg speed relative to the trunk peaked at {r['peak_swing_deg_s']:.2f}°/s "
            f"with a time-weighted RMS of {r['rms_swing_deg_s']:.2f}°/s."
        ),
        hypothesis="A limit on relative hip speed could change the observed cost tradeoff.",
        limit="A causal claim requires matched trials with and without a relative speed limit.",
    )


def onset_time(x: float | None) -> str:
    return "—" if x is None else f"{x:.3f}"


def strategy(names: dict[str, str], scores: dict[str, Row], bottoms: list[Row]) -> list[str]:
    rows = []
    for key, name in names.items():
        r = scores[key]
        passes = [b for b in bottoms if b["case"] == key]
        rows.append(
            [
                name,
                onset_time(r["hip_5deg_s"]),
                onset_time(r["elbow_5deg_s"]),
                *[f"{r[k]:.2f}" for k in SWING_METRICS],
                f"{max(b['swing_deg_s'] for b in passes):.2f}" if passes else "—",
                f"{r['peak_tilt_deg']:.2f}",
            ]
        )
    return [
        "## 2. How do the segments move?",
        "Leg swing speed is |ω_legs − ω_trunk| in degrees per second. If the trunk and legs "
        "rotate together, swing speed is zero even when the legs are far from vertical. "
        "Absolute leg tilt describes posture in the bar frame.",
        "Peak and time-weighted root-mean-square (RMS) swing speeds cover launch through "
        "the last hold. Bottom speed is the maximum at measured bottom events. A dash means "
        "there is no bottom. Hip and elbow onsets mark a sustained 5° change for 50 ms.",
        table(
            "Law|Hip onset (s)|Elbow onset (s)|Peak (°/s)|RMS (°/s)|Bottom (°/s)|Peak leg tilt (°)", rows
        ),
        "Shading marks holds and dashed lines mark bottom events in the time histories. "
        "Open a plot for its vector version.",
        plot("motion", "Joint angles and absolute tilts"),
    ]
