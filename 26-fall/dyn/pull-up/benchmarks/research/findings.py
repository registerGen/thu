"""Collect each goal's observations in stable evidence order."""

from .coverage.report import missing_pool
from .mechanics.report import energy_finding, mechanical_findings
from .objectives.ranking import representatives
from .objectives.report import selection_finding, stability_finding
from .optimization.report import optimization_finding
from .records import Row, Tables, verified_scores
from .repetition.report import moving_bottom
from .sensitivity.report import probe_finding
from .strategy.report import swing_finding


def findings(tables: Tables) -> list[Row]:
    scores = verified_scores(tables["scores"])
    results = []
    for group in tables["comparisons"]:
        reps = group["reps"]
        cases = [r["case"] for r in tables["scores"] if r["reps"] == reps]
        if not group["count"]:
            results.append(missing_pool(group, cases))
            continue
        results.append(optimization_finding(group, tables["optimization_pairs"], tables["omissions"]))
        results.append(selection_finding(group, cases))
        for case in representatives([group]):
            results.append(energy_finding(case, reps, tables["phases"]))
            results.append(swing_finding(scores[case]))
            results.append(probe_finding(case, reps, tables["sensitivity"]))
    results.extend(mechanical_findings(tables))
    results.extend(stability_finding(row) for row in tables["stability"])
    results.extend(moving_bottom(row) for row in tables["ascents"] if not row["initial"])
    return results
