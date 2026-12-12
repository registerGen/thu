"""Build evidence from replayed controls, independently of any search or renderer."""

from dataclasses import dataclass
from pathlib import Path

from pullup.model import MomentCurve, Trajectory
from pullup.model.metrics import phase_rows
from pullup.model.protocol import GRIDS
from pullup.storage import data

from .archive import load, read_snapshot
from .coverage.candidates import Candidate, candidates, stage_attempts
from .coverage.screening import expanded_rankings, mesh_exclusions
from .credibility.checks import check_aliases, refinements, replay_spread
from .evidence import write_evidence
from .findings import findings
from .mechanics.accounting import compare_pairs
from .mechanics.energy import integrate
from .mechanics.motion import event_states, motion_diagnostics
from .objectives.matched import planned_trials, stability
from .objectives.ranking import compare_objectives, pool_pairs, representatives
from .optimization.quality import endpoint_pairs, endpoints, omit_winners
from .optimization.trials import trial_changes
from .publish import export_references
from .records import JOINTS, Row, Tables
from .repetition.ascents import ascent_rows, event_rows, phase_intervals, repeated_metrics
from .replay import read_motion, replay_pool
from .sensitivity.margins import selected_margins
from .sensitivity.probes import sensitivity
from .strategy.motion import bottom_metrics, posture_and_timing, swing_metrics


@dataclass(frozen=True)
class GridMeasurement:
    """Keep the states and phase integrals associated with one measured motion."""

    motion: Trajectory
    states: list[Row]
    costs: list[Row]
    transfers: list[Row]
    summary: Row


def measure_grid(
    law: Candidate, curve: MomentCurve, folder: Path, index: int, grid: Row
) -> GridMeasurement:
    motion = read_motion(folder, index, curve)
    windows = grid["events"]["windows"]
    intervals = phase_intervals(windows, law.reps)
    history = folder / "energy.npz" if index == len(GRIDS) - 1 else None
    transfers, errors = integrate(motion, intervals, history)
    costs = phase_rows(motion, curve, intervals)
    states = event_states(motion, law.reps, windows)
    measured = grid["measured"]
    summary = dict(
        case=law.key,
        step_s=GRIDS[index],
        positive_J=measured["work_J"],
        squared_Nm2s=measured["torque2"],
        finish_s=measured["completion_s"],
        energy_residual_J=measured["energy_residual_J"],
        delta_K_J=states[-1]["K_J"] - states[0]["K_J"],
        delta_U_J=states[-1]["U_J"] - states[0]["U_J"],
        negative_J=costs[-1]["negative_J"],
        dissipated_J=costs[-1]["dissipated_J"],
        **repeated_metrics(states, costs),
        **swing_metrics(motion),
        **errors,
        **{j + "_reaction_J": transfers[-1][j + "_reaction_J"] for j in JOINTS},
    )
    return GridMeasurement(motion, states, costs, transfers, summary)


def measure_candidate(source: Path, replays: Path, law: Candidate) -> Tables:
    folder = replays / law.key
    audit = load(folder / "audit.json")
    score: Row = dict(
        case=law.key,
        reps=law.reps,
        sha256=law.sha,
        verified=audit["verified"],
        reason=audit["reason"],
        modes=sorted({s["mode"] for s in law.stages}),
        routes=sorted({s["stage"] for s in law.stages}),
        statuses=sorted({s["status"] for s in law.stages}),
    )
    if not audit["verified"]:
        return dict(scores=[score])
    curve = law.curve(source)
    grids = audit["grids"]
    if len(grids) != len(GRIDS):
        raise ValueError(f"Expected {len(GRIDS)} replay grids for {law.key}")
    check_aliases(law.key, law.stages, grids[-1])
    grid_rows = []
    finest = None
    for index, grid in enumerate(grids):
        finest = measure_grid(law, curve, folder, index, grid)
        grid_rows.append(finest.summary)
    assert finest is not None

    score.update(replay_spread(grids, grid_rows))
    motion, states = finest.motion, finest.states
    details = [
        dict(case=law.key, **cost, **{k: v for k, v in flow.items() if k != "phase"})
        for cost, flow in zip(finest.costs, finest.transfers, strict=True)
    ]
    diagnostics = motion_diagnostics(motion, states)
    data(folder / "mechanics.json", diagnostics)
    score.update(
        **posture_and_timing(motion),
        terminal_energy_J=states[-1]["E_J"],
        delta_K_J=diagnostics["delta_K_J"],
        delta_U_J=diagnostics["delta_U_J"],
        peak_bar_N=diagnostics["sampled"]["peak_reaction_N"],
        **{k: v for k, v in finest.costs[-1].items() if k.endswith(("_J", "_Nm2s"))},
    )
    events = event_rows(law.key, motion, states)
    return dict(
        scores=[score],
        phases=details,
        bottoms=bottom_metrics(states, events),
        grids=grid_rows,
        event_states=events,
        ascents=ascent_rows(events, details),
    )


def measure_pool(source: Path, replays: Path, laws: list[Candidate]) -> Tables:
    tables: Tables = {k: [] for k in ("scores", "phases", "bottoms", "grids", "event_states", "ascents")}
    for law in laws:
        for name, rows in measure_candidate(source, replays, law).items():
            tables[name].extend(rows)
    return tables


def summarize(source: Path, out: Path, manifest: Row, laws: list[Candidate], jobs: int) -> None:
    replays = out / "replays"
    tables = measure_pool(source, replays, laws)
    scores = tables["scores"]
    groups = compare_objectives(scores)
    selected = representatives(groups)
    attempts = stage_attempts(manifest)
    tables.update(
        attempts=attempts,
        comparisons=groups,
        refinements=refinements(scores, attempts),
        endpoints=endpoints(groups, scores, attempts),
        optimization_pairs=endpoint_pairs(scores, [a for a in attempts if not a.get("trial")]),
        omissions=omit_winners(groups, scores),
        sensitivity=sensitivity(source, [law for law in laws if law.key in selected], jobs),
        margins=selected_margins(groups, replays),
    )
    # Supplemental replays must never change the official selection.
    tables["mesh_exclusions"] = mesh_exclusions(source, attempts, scores)
    tables["expanded_rankings"] = expanded_rankings(scores, tables["mesh_exclusions"])

    tables.update(planned_trials(source, manifest, scores))
    tables["trial_changes"] = trial_changes(tables["trials"], scores, replays)
    matched = [pair for pair in tables["matched_pairs"] if pair["complete"]]
    tables.update(compare_pairs(matched + pool_pairs(groups), tables))
    tables["stability"] = stability(tables["decomposition"], tables["matched_pairs"])
    tables["findings"] = findings(tables)
    export_references(source, out, manifest, groups, laws)
    write_evidence(out, manifest, tables)


def analyze(source: Path, out: Path, jobs: int) -> None:
    manifest = read_snapshot(source)
    laws = candidates(manifest)
    out.mkdir(parents=True)
    replay_pool(source, out / "replays", laws, jobs)
    summarize(source, out, manifest, laws, jobs)
