"""Retain stage aliases while counting each law once per physical task."""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from pullup.model import MomentCurve
from pullup.storage import read_control

from ..records import ELIGIBLE_OUTCOMES, Row, case_id


@dataclass(frozen=True)
class Candidate:
    reps: int
    sha: str
    stages: list[Row]

    @property
    def key(self) -> str:
        return case_id(self.reps, self.sha)

    def curve(self, source: Path) -> MomentCurve:
        curve, actual = read_control(source / "controls" / f"{self.sha}.csv")
        if actual != self.sha:
            raise ValueError(f"Changed control for {self.key}")
        return curve


def stage_attempts(manifest: Row) -> list[Row]:
    return [dict(run=run["name"], **row) for run in manifest["runs"] for row in run["stages"]]


def distinct_laws(stages: Iterable[Row]) -> list[Candidate]:
    laws: dict[str, Candidate] = {}
    for stage in stages:
        law = Candidate(stage["reps"], stage["sha256"], [])
        laws.setdefault(law.key, law).stages.append(stage)
    return list(laws.values())


def candidates(manifest: Row) -> list[Candidate]:
    eligible = (s for s in stage_attempts(manifest) if s["outcome"] in ELIGIBLE_OUTCOMES)
    return sorted(distinct_laws(eligible), key=lambda c: (-c.reps, c.key))
