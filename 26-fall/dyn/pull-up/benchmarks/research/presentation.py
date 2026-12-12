"""Display conventions shared by the plots and Markdown renderer."""

from collections.abc import Iterable

from .objectives.ranking import representatives
from .records import Row, Tables


def table(header: str, rows: Iterable[list[str]]) -> str:
    lines = [header, "|".join(["---"] * (header.count("|") + 1))]
    lines.extend("|".join(row) for row in rows)
    return "\n".join("|" + s + "|" for s in lines) if len(lines) > 2 else "No observations."


def plot(name: str, alt: str) -> str:
    return f"[![{alt}](figures/{name}.png)](figures/{name}.svg)"


def primary(row: Row) -> bool:
    return row["kind"] == "objective" and row["label"].startswith("baseline-")


def label(row: Row) -> str:
    if row["kind"] == "pool":
        return f"{row['reps']} × pool"
    setting, source = row["label"].split("-")
    return f"{row['reps']} × {source[0].upper()} · {setting}"


def examples(tables: Tables) -> list[Row]:
    """Show each matched baseline and each distinct best-observed pair."""
    return [
        p
        for p in tables["decomposition"]
        if primary(p) or (p["kind"] == "pool" and p["a_case"] != p["b_case"])
    ]


def termination(status: str) -> str:
    return "iteration-limited" if status == "Maximum_Iterations_Exceeded" else status


def pool_label(g: Row) -> str:
    return f"{g['reps']} rep" + ("s" if g["reps"] != 1 else "")


def span(values: list[float]) -> str:
    if len(values) == 1:
        return f"{values[0]:.2f}"
    return f"{min(values):.2f}–{max(values):.2f}" if values else "—"


def format_value(n: float | None) -> str:
    return "—" if n is None else f"{n:.3g}"


def changes(row: Row, *fields: str) -> list[str]:
    return ["—" if row.get(k) is None else f"{row[k]:+.2f}" for k in fields]


def selection_labels(groups: list[Row]) -> dict[str, str]:
    result = {}
    for g in groups:
        if g["count"]:
            for key in representatives([g]):
                mode = "W+T" if g["work"] == g["torque"] else "W" if g["work"] == key else "T"
                result[key] = f"{g['reps']} × {mode}"
    return result
