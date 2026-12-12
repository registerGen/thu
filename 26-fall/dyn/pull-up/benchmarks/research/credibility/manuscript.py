"""Course manuscript data for credibility."""

from ..records import Row, Tables
from ..tex import scientific


def replay_errors(tables: Tables, scores: dict[str, Row], pairs: list[Row]) -> dict[str, str]:
    return dict(
        EventSpread=f"{1000 * max(r['max_event_spread_s'] for r in scores.values()):.4f}",
        WorkSpread=scientific(max(s["max_positive_J"] - s["min_positive_J"] for s in scores.values())),
        TorqueSpread=f"{max(s['max_squared_Nm2s'] - s['min_squared_Nm2s'] for s in scores.values()):.3f}",
        SegmentError=scientific(max(g["max_segment_residual_J"] for g in tables["grids"])),
        AscentError=scientific(max(abs(r["residual_J"]) for r in tables["ascents"])),
        PairError=scientific(max(abs(r["work_residual_J"]) for r in pairs)),
    )
