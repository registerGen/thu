"""Course manuscript data for coverage."""

from ..records import MODES, Tables


def screening_effects(tables: Tables) -> dict[str, str]:
    excluded = tables["mesh_exclusions"]
    (expanded,) = tables["expanded_rankings"]
    (base,) = [g for g in tables["comparisons"] if g["reps"] == 2]
    (late,) = [r for r in excluded if not r["verified"]]
    if (
        expanded["reps"] != 2
        or any(expanded[k] != base[k] for k in MODES)
        or late["min_deadline_margin_s"] >= 0
    ):
        raise ValueError("Mesh sensitivity no longer matches the manuscript")
    return dict(
        Screened=str(len(excluded)),
        ExtraVerified=str(sum(r["verified"] for r in excluded)),
        LateMs=f"{-1000 * late['min_deadline_margin_s']:.3f}",
        OriginalRanks=f"{base['conflicts']}/{base['pairs']}",
        ExpandedRanks=f"{expanded['conflicts']}/{expanded['pairs']}",
    )
