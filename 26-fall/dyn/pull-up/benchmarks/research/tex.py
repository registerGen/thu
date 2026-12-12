"""Formatting and fixed study dimensions shared by the course manuscript."""

import re
from collections.abc import Iterable
from pathlib import Path

ARCHIVE = Path(__file__).resolve().parents[1] / "results/research/v3"
COUNTS = (1, 2, 10)


def rows(items: Iterable[Iterable[str]]) -> str:
    def cell(s: str) -> str:
        # Measurement cells have a decimal point. Digests such as 5e920833 are labels.
        return rf"\num{{{s}}}" if re.fullmatch(r"[+-]?\d+\.\d+(?:e[+-]\d+)?", s) else s

    return "\n".join(" & ".join(map(cell, item)) + r" \\" for item in items)


def scientific(x: float) -> str:
    return f"{x:.2e}" if x else "0"
