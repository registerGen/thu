"""Replay distinct laws and run independent checks in deterministic candidate order."""

import multiprocessing
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

import numpy as np

from pullup.model import MomentCurve, Trajectory
from pullup.model.protocol import BODY, GRIDS, settings
from pullup.storage import data, save_npz
from pullup.verification import Audit, convergence_reason, measure

from .coverage.candidates import Candidate


def map_laws[T](worker: Callable[[Candidate], T], laws: list[Candidate], jobs: int) -> list[T]:
    if not laws:
        return []
    with ProcessPoolExecutor(max_workers=jobs, mp_context=multiprocessing.get_context("spawn")) as pool:
        return list(pool.map(worker, laws))


def replay_one(source: Path, out: Path, law: Candidate) -> None:
    """Retain all three motions for independent energy quadrature checks."""
    curve = law.curve(source)
    _, bounds = settings(law.reps)
    folder = out / law.key
    folder.mkdir()
    grids = []
    for i, dt in enumerate(GRIDS):
        grid, motion = measure(curve, law.reps, dt, bounds.problem.horizon, motion_bounds=bounds)
        grids.append(grid)
        if motion is not None and motion.cumulative_work is not None:
            assert motion.cumulative_dissipation is not None
            save_npz(
                folder / f"grid-{i}.npz",
                t=motion.times,
                q=motion.q,
                w=motion.omega,
                u=motion.tau_act,
                work=motion.cumulative_work,
                loss=motion.cumulative_dissipation,
            )
    reason = convergence_reason(grids)
    data(folder / "audit.json", Audit(not reason, reason, grids))
    print(law.key[:24], reason or "verified", flush=True)


def replay_pool(source: Path, out: Path, laws: list[Candidate], jobs: int) -> None:
    out.mkdir(parents=True)
    map_laws(partial(replay_one, source, out), laws, jobs)


def read_motion(folder: Path, index: int, curve: MomentCurve) -> Trajectory:
    with np.load(folder / f"grid-{index}.npz") as z:
        return Trajectory(BODY, z["t"], z["q"], z["w"], z["u"], curve, z["work"], z["loss"])
