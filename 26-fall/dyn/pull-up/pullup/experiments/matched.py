"""Fixed-input comparisons from the published work and torque selections."""

import json
from pathlib import Path

import numpy as np

from pullup.analysis import STUDIES
from pullup.model.protocol import settings
from pullup.records import SolveMode
from pullup.storage import (
    REFERENCE_ROOT,
    data,
    digest,
    fingerprint,
    load_references,
    read_control,
    save_npz,
)

from .config import ExperimentConfig
from .seeds import reconstruct
from .stages import Pass, Stage, execute


def prepare(root: Path, studies: tuple[str, ...], cfg: ExperimentConfig) -> None:
    """Reconstruct each law once. Both starts use the same per-phase width bounds."""
    refs = load_references()
    for study in studies:
        protocol, bounds = settings(STUDIES[study])
        records = refs[study]
        meshes = [
            protocol.mesh(np.asarray(ref["stage"]["durations_s"]), cfg.coarse_s)
            for ref in records.values()
        ]
        counts = list(map(max, zip(*meshes, strict=True)))
        for mode, ref in records.items():
            source = ref["stage"]
            curve, sha = read_control(REFERENCE_ROOT / ref["reference"])
            if sha != ref["sha256"] or fingerprint(bounds) != ref["task_sha256"]:
                raise ValueError(f"Unverified reference for {study}/{mode}")
            guess = reconstruct(np.asarray(source["durations_s"]), curve, source["mesh"], bounds=bounds)
            folder = root / f"{study}_{mode}"
            target = folder / "projected.npz"
            save_npz(target, **guess.storage_arrays())
            data(
                folder / "start.json",
                dict(
                    start=mode,
                    mode=source["mode"],
                    stage=source["stage"],
                    sha256=sha,
                    projected_sha256=digest(target),
                    reps=STUDIES[study],
                    mesh=counts,
                ),
            )


def trial_pass(cfg: ExperimentConfig, reps: int, mode: SolveMode, variant: str) -> Pass:
    budget = cfg.ten_work_iterations if reps == 10 else cfg.optimization_iterations
    return Pass(
        reps,
        mode,
        cfg.fine_s if variant == "mesh" else cfg.coarse_s,
        budget * 2 if variant == "budget" else budget,
        guard_mesh=True,
        continuation=reps == 10,
        guard_spacing=cfg.coarse_s,
        smoothing_W=cfg.smoothing_W[0],
    )


def trial(
    root: Path, cfg: ExperimentConfig, start: str, mode: SolveMode, variant: str, profile: bool
) -> Stage:
    folder = root.parent.parent / "starts" / start
    parent = Stage(folder, json.loads((folder / "start.json").read_bytes()))
    spec = trial_pass(cfg, parent.row["reps"], mode, variant)
    mesh = [2 * n if variant == "mesh" else n for n in parent.row["mesh"]]
    return execute(root / mode, spec, parent.guess(), parent, profile=profile, mesh=mesh, trial=variant)
