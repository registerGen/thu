"""Findings and Markdown for coverage."""

from collections import Counter

from ..presentation import pool_label, table, termination
from ..records import Row, Tables


def missing_pool(g: Row, cases: list[str]) -> Row:
    return dict(
        topic="coverage",
        reps=g["reps"],
        cases=cases,
        evidence=["attempts", "scores"],
        observation="No verified eligible control in the snapshot.",
        limit="This leaves feasibility and ranking open.",
    )


def screening(tables: Tables) -> list[str]:
    extra = tables["mesh_exclusions"]
    if not extra:
        return []
    stages = sum(len(r["routes"]) for r in extra)
    passed = sum(r["verified"] for r in extra)
    lines = [
        f"Mesh width screening rejected {stages} stages before physical verification. "
        f"Supplemental replay verified {passed} of {len(extra)} distinct additional "
        "[controls](evidence/mesh_exclusions.csv). The original rankings exclude them."
    ]
    for expanded in tables["expanded_rankings"]:
        original = next(g for g in tables["comparisons"] if g["reps"] == expanded["reps"])
        if original["count"]:
            same = all(original[k] == expanded[k] for k in ("work", "torque"))
            lines.append(
                f"For {pool_label(original)}, adding verified exclusions changes the reversal count "
                f"from {original['conflicts']}/{original['pairs']} to "
                f"{expanded['conflicts']}/{expanded['pairs']}. "
                + ("Both selections are unchanged." if same else "At least one selection changes.")
            )
    return lines


def coverage(index: Row, tables: Tables, verified_count: int) -> list[str]:
    groups = tables["comparisons"]
    counts = Counter(r["outcome"] for r in tables["attempts"])
    stages = ", ".join(f"{n} {kind}" for kind, n in sorted(counts.items()))
    return [
        "## 1. Which motions does the evidence cover?",
        "The four-link model starts from rest. The shoulder must stay above the bar for "
        "0.10 s within each 3 s deadline measured from launch or the previous hold completion. "
        "Between holds the shoulder must pass within 20 mm of full hang with elbow flexion "
        "at most 5° at the same instant. Trunk and leg tilt are descriptive. "
        "There is no dwell or final return requirement.",
        f"Elbow, shoulder and hip damping are {tuple(index['joint_damping_Nms_rad'])} "
        "N·m·s/rad respectively. Costs use active torque alone.",
        f"The snapshot contains {len(tables['attempts'])} stage records "
        f"({stages}). Interrupted means a launch had no completed record at freeze. "
        f"Independent replay verified {verified_count} of {len(tables['scores'])} distinct eligible "
        "controls. Each control counts once per repetition count.",
        table(
            "Pool|Verified|Coverage",
            (
                [
                    pool_label(g),
                    str(g["count"]),
                    "observed" if g["count"] else "open · no verified control",
                ]
                for g in groups
            ),
        ),
        *screening(tables),
    ]


def selections(names: dict[str, str], scores: dict[str, Row]) -> list[str]:
    rows = []
    for k, name in names.items():
        r = scores[k]
        rows.append(
            [
                name,
                r["sha256"][:10],
                f"{r['positive_J']:.2f}",
                f"{r['squared_Nm2s']:.1f}",
                f"{r['finish_s']:.3f}",
                ", ".join(r["modes"]),
                ", ".join(r["routes"]),
                ", ".join(map(termination, r["statuses"])),
            ]
        )
    return [
        "## Best observed controls across the verified pool",
        "W and T identify the lowest observed positive work and squared torque across all "
        "eligible routes in each pool. A shared winner carries both letters. Selection uses "
        "the finest grid with digest order for ties. Reconstruction supplies a saved law "
        "without a new solve. Solver status and replay feasibility are separate.",
        table("Law|SHA prefix|W (J)|T (N² m² s)|Finish (s)|Search|Stage|Status", rows),
    ]
