"""Export a complete, replayable set of best observed laws from the measured pool."""

from pathlib import Path
from shutil import copyfile

from pullup.analysis import METRICS, STUDIES
from pullup.analysis.compare import validate_grids
from pullup.analysis.results import control_grid
from pullup.model.protocol import settings
from pullup.records import FrozenReference
from pullup.storage import data, digest, fingerprint

from .archive import load
from .coverage.candidates import Candidate
from .records import Row


def export_references(
    source: Path, out: Path, manifest: Row, groups: list[Row], laws: list[Candidate]
) -> None:
    pools = {g["reps"]: g for g in groups if g["count"]}
    if pools.keys() != set(STUDIES.values()):
        return
    by_key = {law.key: law for law in laws}
    root = out / "references"
    studies: dict[str, dict[str, FrozenReference]] = {}
    for study, reps in STUDIES.items():
        studies[study] = {}
        for mode in METRICS:
            law = by_key[pools[reps][mode]]
            audit = load(out / "replays" / law.key / "audit.json")
            if not audit["verified"]:
                raise ValueError(f"Unverified selection {law.key}")
            grids = [control_grid(grid, reps) for grid in audit["grids"]]
            validate_grids(grids, reps)
            target = root / study / mode / "controls.csv"
            target.parent.mkdir(parents=True)
            copyfile(source / "controls" / f"{law.sha}.csv", target)
            if digest(target) != law.sha:
                raise ValueError(f"Control changed during publication: {law.key}")
            _, bounds = settings(reps)
            studies[study][mode] = FrozenReference(
                reference=target.relative_to(root).as_posix(),
                sha256=law.sha,
                task_sha256=fingerprint(bounds),
                stage=law.stages[0],
                grids=grids,
            )
    path = root / "references.json"
    data(path, dict(snapshot_sha256=manifest["sha256"], studies=studies))
    (root / "references.sha256").write_text(digest(path) + "\n")
