"""Build the dependency graph once and schedule independent routes in worker processes."""

from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from dataclasses import dataclass
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from pullup.records import SolveMode
from pullup.storage import data

from . import matched
from .config import ExperimentConfig
from .routes import Route, best
from .stages import Stage


@dataclass(frozen=True)
class Job:
    name: str
    operation: str
    parents: tuple[str, ...] = ()
    mode: SolveMode = "feasible"
    nominal: bool = False
    start: str = ""
    origin: str = "free"
    work_pair: tuple[float, float] | None = None


def plan(cfg: ExperimentConfig, studies: tuple[str, ...], objectives: tuple[str, ...]) -> list[Job]:
    if not studies or set(studies) - {"single", "double", "ten"}:
        raise ValueError("choose single, double or ten")
    if not objectives or set(objectives) - {"work", "torque"}:
        raise ValueError("choose work or torque")
    if cfg.profile == "smoke" and (studies != ("single",) or objectives != ("torque",)):
        raise ValueError("smoke is the original single torque route")
    if cfg.profile == "matched":
        if set(objectives) != {"work", "torque"}:
            raise ValueError("matched studies require both objectives")
        # Dispatch longer tasks first in each wave.
        return [
            Job(f"{study}_from_{start}_{variant}_{mode}", variant, mode=mode, start=f"{study}_{start}")
            for variant in ("baseline", "budget", "mesh")
            for study in reversed(studies)
            for start in (("work", "torque") if variant == "baseline" else ("work",))
            for mode in ("work", "torque")
        ]
    work, torque = "work" in objectives, "torque" in objectives
    ten = "ten" in studies
    double_work = "double" in studies and work
    single_torque = ("single" in studies and torque) or double_work
    graph = []
    # Begin the longest dependency chain first. Unrelated single starts run in parallel.
    if ten or ("double" in studies and torque):
        graph.append(Job("double_torque", "double"))
    if ten:
        graph.extend(
            [
                Job("ten_prepare", "seed", ("double_torque",)),
                Job("ten_seed_torque", "seed", ("ten_prepare",), mode="torque", nominal=work),
            ]
        )
        if torque and "work" in cfg.torque_sources:
            graph.append(Job("ten_seed_work", "seed", ("ten_seed_torque",), mode="work"))
        sources = set(cfg.torque_sources if torque else ())
        for source in sorted(sources):
            graph.append(Job(f"ten_matched_{source}", "matched", (f"ten_seed_{source}",)))
        if torque:
            for source in cfg.torque_sources:
                for origin in cfg.hip_origins:
                    graph.append(
                        Job(
                            f"ten_torque_{source}_{origin}",
                            "torque",
                            (f"ten_matched_{source}",),
                            origin=origin,
                        )
                    )
        if work:
            for spacing in cfg.ten_work_spacing_s:
                for smoothing in cfg.smoothing_W:
                    graph.append(
                        Job(
                            f"ten_work_{spacing}_{smoothing}",
                            "work",
                            ("ten_seed_torque",),
                            work_pair=(spacing, smoothing),
                        )
                    )
    if ("single" in studies and work) or (single_torque and "work_derived" in cfg.starts):
        graph.append(Job("single_work", "single", start="work"))
    if single_torque:
        for start in cfg.starts:
            parents = ("single_work",) if start == "work_derived" else ()
            graph.append(Job(f"single_{start}", "single", parents, start=start))
    if double_work:
        names = tuple(f"single_{start}" for start in cfg.starts)
        if "original" in cfg.starts:
            graph.append(Job("double_work_original", "double", ("single_original",)))
        graph.append(Job("double_work_best", "double_best", names))
    return graph


@dataclass
class Outcome:
    winner: Stage | None
    candidates: list[Stage]
    reason: str = ""


def _worker(
    root: Path, cfg: ExperimentConfig, job: Job, parents: dict[str, Stage | None], profile: bool
) -> Outcome:
    route = Route(root / job.name, cfg, profile)
    missing = [k for k, value in parents.items() if value is None]
    if missing and job.operation != "double_best":
        return Outcome(None, [], f"unavailable parents {missing}")
    parent = next(iter(parents.values()), None)
    try:
        match job.operation:
            case "baseline" | "budget" | "mesh":
                winner = matched.trial(route.root, cfg, job.start, job.mode, job.operation, profile)
                route.stages.append(winner)
            case "single":
                winner = route.single(job.start, parent)
            case "double":
                winner = route.double(parent)
            case "double_best":
                selected = best([p for p in parents.values() if p is not None], "torque")
                if selected is None:
                    return Outcome(None, [], "no eligible single torque starts")
                original = parents.get("single_original")
                if original and selected.row["sha256"] == original.row["sha256"]:
                    return Outcome(None, [], "same parent control as double_work_original")
                winner = route.double(selected)
            case _ if parent is None:
                raise ValueError(f"missing prerequisite for {job.name}")
            case "seed":
                winner = route.ten_seed(parent, job.mode, job.nominal)
            case "matched":
                winner = route.matched_seed(parent)
            case "work" if job.work_pair is not None:
                winner = route.ten_work(parent, *job.work_pair)
            case "torque":
                winner = route.ten_torque(parent, job.origin)
            case _:
                raise ValueError(f"unknown route {job.operation}")
    except (ValueError, RuntimeError, ArithmeticError, np.linalg.LinAlgError) as exc:
        return Outcome(None, route.stages, str(exc))
    if winner and job.operation not in ("seed",) and not winner.eligible:
        winner = None
    return Outcome(winner, route.stages, "" if winner else "no verified route winner")


def schedule(
    graph: list[Job], root: Path, cfg: ExperimentConfig, jobs: int, profile: bool
) -> dict[str, Outcome]:
    """Release work only when all parents have finished. Never fork an active IPOPT instance."""
    if type(jobs) is not int or jobs < 1:
        raise ValueError("jobs must be a positive integer")
    done: dict[str, Outcome] = {}

    def inputs(job: Job) -> tuple[Path, ExperimentConfig, Job, dict[str, Stage | None], bool]:
        return root, cfg, job, {key: done[key].winner for key in job.parents}, profile

    def complete(job: Job, outcome: Outcome) -> None:
        done[job.name] = outcome
        data(
            root / job.name / "route.json",
            dict(
                job=job,
                reason=outcome.reason,
                selected=outcome.winner.row["stage"] if outcome.winner else None,
                attempts=[s.row["stage"] for s in outcome.candidates],
            ),
        )

    if jobs == 1 or len(graph) == 1:
        for job in graph:
            complete(job, _worker(*inputs(job)))
        return done

    remaining = list(graph)
    running = {}
    with ProcessPoolExecutor(max_workers=jobs, mp_context=get_context("spawn")) as pool:
        while remaining or running:
            for job in remaining.copy():
                if len(running) >= jobs:
                    break
                if all(k in done for k in job.parents):
                    running[pool.submit(_worker, *inputs(job))] = job
                    remaining.remove(job)
            if not running:
                raise ValueError("unresolved route dependencies")
            completed, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in completed:
                complete(running.pop(future), future.result())
    return done


# Study name → objective → winning stage directory.
type ExperimentResult = dict[str, dict[str, Path]]


def run(
    config: ExperimentConfig,
    *,
    studies: tuple[str, ...],
    objectives: tuple[str, ...],
    out: Path,
    jobs: int,
    profile: bool = False,
) -> ExperimentResult:
    """Solve the requested families, cross-rank all eligible laws for each study."""
    graph = plan(config, studies, objectives)
    root = out / "stages"
    root.mkdir(parents=True, exist_ok=False)
    data(root / "plan.json", graph)
    if config.profile == "matched":
        matched.prepare(out / "starts", studies, config)
        base = [job for job in graph if job.operation == "baseline"]
        refinements = [job for job in graph if job.operation != "baseline"]
        outcomes = schedule(base, root, config, jobs, profile)
        outcomes.update(schedule(refinements, root, config, jobs, profile))
    else:
        outcomes = schedule(graph, root, config, jobs, profile)

    def requested(job: Job, study: str) -> bool:
        if not job.name.startswith(study + "_"):
            return False
        if config.profile == "matched":
            return True
        if study == "single":
            return ("work" if job.name == "single_work" else "torque") in objectives
        if study == "double":
            return ("torque" if job.name == "double_torque" else "work") in objectives
        return True

    result = {}
    failed = []
    for study in studies:
        selected = {}
        pool = [
            s
            for job in graph
            if requested(job, study)
            for s in outcomes[job.name].candidates
            if s.eligible
        ]
        if pool:
            for mode in objectives:
                selected[mode] = min(pool, key=lambda s: (s.cost(mode), s.row["stage"])).path
        else:
            failed.append(study)
        data(
            root / (study + "_selection.json"),
            dict(
                eligible=[s.row["stage"] for s in pool],
                selected={k: str(v.relative_to(root)) for k, v in selected.items()},
                failures={
                    k: o.reason for k, o in outcomes.items() if o.reason and k.startswith(study + "_")
                },
            ),
        )
        result[study] = selected
    if failed:
        raise RuntimeError(f"No eligible controls for {', '.join(failed)}. See {root} for diagnostics.")
    return result
