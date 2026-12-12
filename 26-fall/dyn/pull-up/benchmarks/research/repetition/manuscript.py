"""Course manuscript data for repetition."""

from statistics import fmean

from ..pgfplots import plot
from ..records import Row, Tables
from ..tex import rows


def ascent_examples(tables: Tables, pair: Row) -> dict[str, str]:
    results = {}
    a, b = pair["a_case"], pair["b_case"]
    stages = []
    for case in (a, b):
        climbs = sorted((r for r in tables["ascents"] if r["case"] == case), key=lambda r: r["rep"])
        if [r["rep"] for r in climbs] != list(range(1, 11)):
            raise ValueError("Missing ascent records")
        for field in ("preceding_descent_J", "positive_J", "hold_J"):
            stages.append(
                [
                    "—" if climbs[0][field] is None else f"{climbs[0][field]:.2f}",
                    f"{fmean(c[field] for c in climbs[1:-1]):.2f}",
                    f"{climbs[-1][field]:.2f}",
                ]
            )
    results["Climbs"] = rows(
        [label, *stages[i], *stages[i + 3]] for i, label in enumerate(("前一回落", "上拉", "保持"))
    )
    for name, field, factor in (
        ("EntryU", "start_U_J", -1),
        ("EntryK", "start_K_J", -1),
        ("Ascent", "positive_J", 1),
    ):
        results[name] = "\n".join(
            plot(
                f"curve{j}",
                sorted((r["rep"], factor * r[field]) for r in tables["ascents"] if r["case"] == c),
            )
            for j, c in enumerate((a, b))
        )
    sixth = next(r for r in tables["ascents"] if r["case"] == a and r["rep"] == 6)
    for name, field in zip(
        ("SixDelta", "SixK", "SixU", "SixEndK", "SixEndU", "SixLoss", "SixAbs"),
        ("delta_positive_J", "start_K_J", "start_U_J", "end_K_J", "end_U_J", "loss_J", "absorption_J"),
        strict=True,
    ):
        results[name] = f"{sixth[field]:+.2f}"
    return results
