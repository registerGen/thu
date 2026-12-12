"""Assemble the research questions from checked evidence without running dynamics."""

from pathlib import Path
from textwrap import fill

from .coverage.report import coverage, selections
from .credibility.report import reliability
from .evidence import TABLES, copy_evidence, read_evidence
from .figures import render
from .mechanics.report import energy, ledger
from .objectives.report import conclusions, cost_differences, matched_study
from .optimization.report import optimization
from .presentation import selection_labels
from .records import Row, Tables, verified_scores
from .repetition.report import repetitions
from .sensitivity.report import sensitivity
from .strategy.report import strategy


def markdown(index: Row, tables: Tables) -> str:
    groups = tables["comparisons"]
    covered = [g for g in groups if g["count"]]
    names = selection_labels(groups)
    scores = verified_scores(tables["scores"])
    parts = [
        "# Work, torque and energy transfer in damped pull-ups",
        "This study replays saved torque controls to ask how "
        "motions differ in effort and how the body redistributes energy during each pull-up.",
        *coverage(index, tables, len(scores)),
        *matched_study(index, tables),
        *ledger(tables),
        *selections(names, scores),
    ]
    if names:
        parts.extend(strategy(names, scores, tables["bottoms"]))
        parts.extend(energy(names, scores, tables["findings"]))
        parts.extend(cost_differences(covered))
        parts.extend(repetitions(names, tables["phases"]))
        parts.extend(sensitivity())
        parts.extend(reliability(covered, tables))
    parts.extend(optimization(names, tables))
    distinct = sum(g["work"] != g["torque"] for g in covered)
    parts.extend(
        [
            "## 9. What can we claim?",
            *conclusions(tables["decomposition"]),
            f"**Observation.** Different controls attained the two minima in {distinct} of "
            f"{len(covered)} covered pools. Check the pair counts and replay spreads before "
            "interpreting small differences. Empty pools leave feasibility open.",
            "**Mechanical explanation.** Joint reactions redistribute energy internally. "
            "Signed actuator work and passive dissipation account for the net body energy change. "
            "The bottom event allows motion through the hang.",
            "**Open questions.** Does limiting leg speed relative to the trunk change "
            "either cost? Would matching terminal states preserve the rankings? "
            "These observations cannot establish a causal benefit of swing, local or global optimality, "
            "human metabolic cost or the necessity of a particular strategy.",
            "### Evidence and reproduction",
            "Each table joins by full case identifier or by repetition count. "
            "The stage records carry the control digest. The analysis index also identifies "
            "the replay histories used in the figures.",
            " · ".join(f"[{k}](evidence/{k}.json)" for k in TABLES),
            f"Snapshot SHA-256\n\n{index['snapshot_sha256']}",
            "[Analysis index](evidence/index.json) with runtime versions and file digests.",
        ]
    )
    return (
        "\n\n".join(
            s
            if "\n" in s or s.startswith(("#", "[", "|"))
            else fill(s, 80, break_long_words=False, break_on_hyphens=False)
            for s in parts
        )
        + "\n"
    )


def report(source: Path, out: Path) -> None:
    index, tables = read_evidence(source)
    out.mkdir(parents=True)
    copy_evidence(source, out, index)
    render(source, out / "figures", tables)
    (out / "report.md").write_text(markdown(index, tables), encoding="utf-8")
