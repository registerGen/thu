"""Findings and Markdown for repetition."""

from statistics import fmean

from ..presentation import plot, span, table
from ..records import Row


def moving_bottom(r: Row) -> Row:
    return dict(
        topic="moving bottom",
        cases=[r["case"]],
        rep=r["rep"],
        evidence=["event_states", "ascents", "phases"],
        observation=f"Compared with ascent one, positive work changed by {r['delta_positive_J']:+.2f} J. "
        f"Starting energy contributed {r['start_K_J'] + r['start_U_J']:+.2f} J.",
        limit="End states, actuator absorption and damping can also change.",
    )


def repetitions(names: dict[str, str], phases: list[Row]) -> list[str]:
    rows = []
    for k, name in names.items():
        costs = {p["phase"]: p["positive_J"] for p in phases if p["case"] == k}
        ascents = [v for p, v in costs.items() if p.startswith("ascent")]
        descents = [v for p, v in costs.items() if p.startswith("descent")]
        rows.append(
            [
                name,
                f"{costs['whole_motion'] / len(ascents):.2f}",
                f"{ascents[0]:.2f}",
                span(ascents[1:]),
                span(descents),
            ]
        )
    return [
        "## 5. What changes across repetitions?",
        "Positive work in joules. The first ascent starts at rest. Later ascents start "
        "at moving bottoms. The final hold has no required descent, so the mean includes "
        "an endpoint advantage. The plot shows the longest available task.",
        table("Law|Mean per rep|First ascent|Later ascents|Descents", rows),
        plot("repetitions", "Phase contributions by repetition"),
        "Different repetition counts have separate search histories and free terminal "
        "states. A lower mean alone cannot demonstrate energy recovery or a periodic cycle.",
    ]


def ascent_table(pair: Row, climbs: list[Row]) -> str:
    rows = []
    for arm, case in (("Work", pair["a_case"]), ("Torque", pair["b_case"])):
        later = [r for r in climbs if r["case"] == case and not r["initial"]]
        for position, group in (("interior mean", later[:-1]), ("last", later[-1:])):
            if group:
                rows.append(
                    [
                        arm,
                        position,
                        *[
                            f"{fmean(r[k] for r in group):+.2f}"
                            for k in (
                                "delta_positive_J",
                                "start_K_J",
                                "start_U_J",
                                "end_K_J",
                                "end_U_J",
                                "loss_J",
                                "absorption_J",
                            )
                        ],
                    ]
                )
    return table("Arm|Ascent|Δwork|Start K|Start U|End K|End U|Loss|Absorbed", rows)
