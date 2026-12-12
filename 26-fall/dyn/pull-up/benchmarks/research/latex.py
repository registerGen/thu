"""Bind the Chinese course manuscript to the independently replayed v3 study."""

from pathlib import Path

from pullup.storage import atomic

from .archive import read_snapshot
from .coverage.manuscript import screening_effects
from .credibility.manuscript import replay_errors
from .evidence import read_evidence
from .mechanics.manuscript import cost_ledger, hip_histories, joint_budget
from .objectives.manuscript import objective_tables, ordered_pairs
from .optimization.manuscript import selected_residuals, single_work_comparison, solver_diagnostics
from .records import Row, Tables, verified_scores
from .repetition.manuscript import ascent_examples
from .sensitivity.manuscript import physical_checks
from .strategy.manuscript import entry_geometry
from .tex import ARCHIVE, COUNTS

BEGIN = "% BEGIN generated study data"
END = "% END generated study data"


def replace_data(template: str, blocks: dict[str, str]) -> str:
    """Keep the entire manuscript outside one explicitly delimited preamble block."""
    if template.count(BEGIN) != 1 or template.count(END) != 1:
        raise ValueError("Expected one generated study data block")
    before, _, tail = template.partition(BEGIN)
    _, end, after = tail.partition(END)
    if not end or r"\begin{document}" not in after:
        raise ValueError("Generated block must be in the preamble")
    lines = [rf"\newcommand{{\Study{k}}}{{%" + "\n" + v + "%\n}" for k, v in sorted(blocks.items())]
    return before + BEGIN + "\n" + "\n".join(lines) + "\n" + END + after


def manuscript_blocks(source: Path, index: Row, tables: Tables) -> dict[str, str]:
    pairs = ordered_pairs(tables)
    scores = verified_scores(tables["scores"])
    pools = sorted(tables["comparisons"], key=lambda g: g["reps"])
    if len(scores) != 58 or [g["reps"] for g in pools] != list(COUNTS):
        raise ValueError("Expected the verified v3 control pool")
    double = next(r for r in pairs if r["reps"] == 2 and r["label"] == "baseline-work")
    ten = next(r for r in pairs if r["reps"] == 10 and r["label"] == "baseline-work")
    sixth = next(r for r in tables["ascents"] if r["case"] == ten["a_case"] and r["rep"] == 6)
    return {
        **entry_geometry(source, index, ten["a_case"], sixth),
        "Joints": joint_budget(tables["joint_changes"], ten),
        "Digest": index["snapshot_sha256"][:16],
        "Residuals": selected_residuals(tables, pools),
        **objective_tables(pools, scores, pairs),
        **single_work_comparison(scores[pools[0]["work"]]),
        **cost_ledger(pairs),
        **hip_histories(source, index, tables, double),
        **ascent_examples(tables, ten),
        **screening_effects(tables),
        **physical_checks(tables),
        **replay_errors(tables, scores, pairs),
        **solver_diagnostics(tables),
    }


def generate(source: Path, template: Path, out: Path | None) -> None:
    index, tables = read_evidence(source)
    if index["snapshot_sha256"] != read_snapshot(ARCHIVE)["sha256"]:
        raise ValueError("Course report requires the matched v3 snapshot")
    blocks = manuscript_blocks(source, index, tables)
    original = template.read_text(encoding="utf-8")
    updated = replace_data(original, blocks)
    if out is None:
        if original != updated:
            raise ValueError("Stale LaTeX data. Regenerate the course manuscript.")
        return
    if out.resolve() == template.resolve():
        raise ValueError("Use a separate output file to review generated changes")
    with atomic(out) as stream:
        stream.write(updated.encode("utf-8"))
