"""Findings and Markdown for credibility."""

from ..presentation import pool_label, table
from ..records import METRICS, SWING_METRICS, Row, Tables, verified_pool


def reliability(groups: list[Row], tables: Tables) -> list[str]:
    spreads, changes = [], []
    for g in groups:
        cases = verified_pool(tables["scores"], g["reps"])
        keys = {c["case"] for c in cases}
        grids = [r for r in tables["grids"] if r["case"] in keys]
        spreads.append(
            [
                pool_label(g),
                *[
                    f"{max(r['max_' + k] - r['min_' + k] for r in cases):.3g}"
                    for k in (*METRICS, *SWING_METRICS)
                ],
                f"{1000 * max(r['max_event_spread_s'] for r in cases):.3g}",
                f"{max(r['max_segment_residual_J'] for r in grids):.3g}",
            ]
        )
        edges = [r for r in tables["refinements"] if r["reps"] == g["reps"]]
        if edges:
            row = [pool_label(g), str(len(edges))]
            for field in METRICS:
                distinct = [e for e in edges if not e["overlap_" + field]]
                lower = sum(e["delta_" + field] < 0 for e in distinct)
                row.append(f"{lower} / {len(distinct) - lower} / {len(edges) - len(distinct)}")
            changes.append(row)
    return [
        "## 7. How stable are the observations?",
        "Maximum within-law spreads across 2, 1 and 0.5 ms replays include both endpoints "
        "of every event. The last column bounds the observed absolute segment energy "
        "residual over all sampled times and grids.",
        table("Pool|W (J)|T (N² m² s)|Peak swing (°/s)|RMS swing (°/s)|Event (ms)|Segment (J)", spreads),
        "Distinct verified parent–child pairs within a pool, counted once across resumed "
        "runs. Counts give lower / higher / overlapping scores for the child. A missing "
        "link supplies no evidence. These continuations can change objectives and meshes.",
        table("Pool|Links|W|T", changes),
        "Replay spread measures integration sensitivity. It supplies neither a bound on "
        "optimization error nor a universal threshold for a meaningful effect.",
    ]
