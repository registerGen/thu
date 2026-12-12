"""Course manuscript data for objectives."""

from collections import Counter
from itertools import product

from ..pgfplots import plot
from ..records import MODES, Row, Tables
from ..tex import COUNTS, rows
from .matched import CELLS

LABELS = tuple(f"{test}-{start}" for test, start in CELLS)


def ordered_pairs(tables: Tables) -> list[Row]:
    """Reject partial studies and ambiguous joins before generating any material."""
    pairs = [p for p in tables["matched_pairs"] if p["kind"] == "objective"]
    keys = list(product(COUNTS, LABELS))
    if (
        Counter((p["reps"], p["label"]) for p in pairs) != Counter(keys)
        or not all(p["complete"] for p in tables["matched_pairs"])
        or len(tables["matched_pairs"]) != 30
    ):
        raise ValueError("Expected all matched pairs from the complete study")
    balances = {p["pair"]: p for p in tables["decomposition"] if p["kind"] == "objective"}
    results = {}
    for p in pairs:
        row = balances[p["pair"]]
        if any(row[key] != p[key] for key in ("reps", "label", "a_case", "b_case")):
            raise ValueError("Mismatched pair in decomposition")
        results[p["reps"], p["label"]] = row
    return [results[k] for k in keys]


def objective_tables(pools: list[Row], scores: dict[str, Row], pairs: list[Row]) -> dict[str, str]:
    winners = [(g["reps"], m, scores[g[m]]) for g in pools for m in MODES]
    effects = []
    for i, r in enumerate(pairs):
        a, b = scores[r["a_case"]], scores[r["b_case"]]
        effects.append(
            [
                str(r["reps"]),
                "ABCD"[i % 4],
                f"{a['finish_s']:.2f}",
                f"{b['finish_s']:.2f}",
                f"{r['delta_positive_J']:+.2f}",
                f"{r['delta_squared_Nm2s'] / 1000:+.2f}",
                f"{r['delta_peak_swing_deg_s']:+.2f}",
                f"{r['delta_rms_swing_deg_s']:+.2f}",
            ]
        )
    results = dict(
        Matched=rows(effects),
        Winners=rows(
            [
                str(n),
                "正功" if m == "work" else "力矩",
                f"{r['positive_J']:.2f}",
                f"{r['squared_Nm2s']:.1f}",
                f"{r['finish_s']:.2f}",
                f"{r['peak_swing_deg_s']:.2f}",
                f"{r['rms_swing_deg_s']:.2f}",
            ]
            for n, m, r in winners
        ),
        Pool=rows(
            [
                str(g["reps"]),
                str(g["count"]),
                str(g["conflicts"]),
                str(g["pairs"]),
                f"{g['percent_positive_J']:+.2f}",
                f"{g['percent_squared_Nm2s']:+.2f}",
            ]
            for g in pools
        ),
        Pairs=str(len(pairs)),
    )
    for name, g in zip(("One", "Two", "Ten"), pools, strict=True):
        pool = sorted((s for s in scores.values() if s["reps"] == g["reps"]), key=lambda r: r["case"])
        results["Scatter" + name] = "\n".join(
            plot(style, ((s["positive_J"], s["squared_Nm2s"] / 1000) for s in group))
            for style, group in (
                ("cloud", pool),
                ("bestW", [scores[g["work"]]]),
                ("bestT", [scores[g["torque"]]]),
            )
        )
    for name, field, scale in (
        ("ExtraWork", "delta_positive_J", 1),
        ("Swing", "delta_rms_swing_deg_s", 1),
        ("Duration", "duration_Nm2s", 0.001),
        ("Intensity", "intensity_Nm2s", 0.001),
    ):
        results[name] = "\n".join(
            plot(f"series{j}", ((i + 1, r[field] * scale) for i, r in enumerate(pairs[j::4])))
            for j in range(4)
        )
    return results
