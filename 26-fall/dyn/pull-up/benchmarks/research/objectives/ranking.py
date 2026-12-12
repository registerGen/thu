"""Rank verified laws within tasks, independently of the search objective."""

from itertools import combinations

from pullup.analysis import STUDIES

from ..records import METRICS, MODES, SWING_METRICS, Row, overlap, relative, verified_pool


def winners(pool: list[Row]) -> tuple[Row, Row]:
    work, torque = (min(pool, key=lambda r: (r[k], r["case"])) for k in METRICS)
    return work, torque


def rank_counts(pool: list[Row]) -> dict[str, int]:
    # Count unordered pairs with opposite measured rankings and disjoint
    # replay ranges. No normality or independent sampling assumption.
    conflicts = overlaps = 0
    for a, b in combinations(pool, 2):
        if any(overlap(a, b, k) for k in METRICS):
            overlaps += 1
        elif (a[METRICS[0]] - b[METRICS[0]]) * (a[METRICS[1]] - b[METRICS[1]]) < 0:
            conflicts += 1
    return dict(conflicts=conflicts, overlap=overlaps, pairs=len(pool) * (len(pool) - 1) // 2)


def compare_objectives(rows: list[Row]) -> list[Row]:
    result = []
    for reps in STUDIES.values():
        pool = verified_pool(rows, reps)
        item: Row = dict(reps=reps, count=len(pool))
        if pool:
            work, torque = winners(pool)
            item.update(work=work["case"], torque=torque["case"])
            for field in (*METRICS, "finish_s", "terminal_energy_J", *SWING_METRICS):
                delta = torque[field] - work[field]
                item["delta_" + field] = delta
                item["range_" + field] = [min(r[field] for r in pool), max(r[field] for r in pool)]
                if field in METRICS:
                    item["percent_" + field] = relative(delta, work[field])
            item.update(rank_counts(pool))
        result.append(item)
    return result


def representatives(groups: list[Row]) -> list[str]:
    return list(dict.fromkeys(g[mode] for g in groups if g["count"] for mode in MODES))


def pool_pairs(groups: list[Row]) -> list[Row]:
    return [
        dict(
            pair=f"pool/{g['reps']}",
            kind="pool",
            label="pool",
            reps=g["reps"],
            a_case=g["work"],
            b_case=g["torque"],
        )
        for g in groups
        if g["count"]
    ]
