"""Findings and Markdown for sensitivity."""

from ..presentation import plot
from ..records import Row


def probe_finding(key: str, reps: int, probes: list[Row]) -> Row:
    failed = [p["probe"] for p in probes if p["case"] == key and not p["passed"]]
    return dict(
        topic="robustness",
        reps=reps,
        cases=[key],
        evidence=["sensitivity"],
        observation="Failed checks include " + ", ".join(failed) + "."
        if failed
        else "All recorded probes passed.",
        limit="The probes test only the named event or cap on a fixed control.",
    )


def sensitivity() -> list[str]:
    return [
        "## 6. Which fixed controls tolerate a perturbation?",
        "The [measured margins](evidence/margins.csv) give each extremum and "
        "completion deadline by phase. A small gap alone cannot establish an active "
        "constraint. The initial pose forces equality at the elbow and shoulder.",
        "The first four columns check only the first hold at 1 ms. The last checks "
        "the entire saved command against lower torque caps. A dash indicates an "
        "unavailable check.",
        plot("sensitivity", "Sensitivity of the representatives"),
        "A failure is local to the saved law and check. Reoptimization or feedback might "
        "restore performance.",
    ]
