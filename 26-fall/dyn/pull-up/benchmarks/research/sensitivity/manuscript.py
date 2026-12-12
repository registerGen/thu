"""Course manuscript data for sensitivity."""

from ..records import Tables
from ..tex import COUNTS, rows
from .probes import PROBES


def physical_checks(tables: Tables) -> dict[str, str]:
    examples = []
    for n, mode, limit, side, phase, title, unit, digits in (
        (
            1,
            "torque",
            "upper_arm_speed",
            "upper",
            "ascent_1",
            "首次上拉，上臂角速度",
            r"\degree\per\second",
            3,
        ),
        (2, "torque", "deadline", "upper", "hold_1", "首次保持完成，用时", r"\second", 6),
        (10, "work", "shoulder_torque", "lower", "descent_9", "第九次回落，肩力矩", r"\newton\metre", 7),
    ):
        (r,) = [
            m
            for m in tables["margins"]
            if (m["reps"], m["selection"], m["limit"], m["side"], m["phase"])
            == (n, mode, limit, side, phase)
        ]
        bound = r["value"] + (1 if side == "upper" else -1) * r["margin"]
        examples.append(
            [
                f"{n} {mode[0].upper()}",
                title,
                rf"\unit{{{unit}}}",
                f"{r['time_s']:.6f}",
                f"{r['value']:.{digits}f}",
                rf"\num{{{bound:.0f}}}",
                f"{r['margin']:.{digits}f}",
            ]
        )
    return dict(
        Margins=rows(examples),
        Checks=rows(
            [
                str(n),
                *[
                    f"{sum(s['passed'] for s in tables['sensitivity'] if s['reps'] == n and s['probe'] == p)}/2"
                    for p in PROBES
                ],
            ]
            for n in COUNTS
        ),
    )
