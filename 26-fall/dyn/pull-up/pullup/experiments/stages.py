"""One solve → flow projection → independent replay, with separate eligibility flags."""

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from pathlib import Path
from time import monotonic
from typing import Any

import numpy as np

from pullup.model import MomentCurve, MotionBounds
from pullup.model.protocol import GRIDS, phase_end_time, settings
from pullup.ocp import MeshSpec, hip_constraints
from pullup.ocp.transcription import PathConstraint
from pullup.records import PhaseGuess, SolveMode
from pullup.solver import project, solve
from pullup.storage import data, digest, read_control, save_npz, write_control
from pullup.verification import Audit, convergence_reason, horizon_curve, measure, paired_measure, verify
from pullup.verification.hip_windows import HipAudit, assess, assess_both, measured_peak
from pullup.verification.timing import reversal_timing

from .seeds import reconstruct, screen_single


@dataclass(frozen=True)
class Pass:
    reps: int
    mode: SolveMode
    spacing: float
    budget: int
    seed: int = 2
    reversal: bool = False
    polish: bool = False
    preparation: bool = False
    nominal_seed: bool = False
    guard_mesh: bool = False
    continuation: bool = False
    smoothing_W: float | None = None
    origin: str = "free"
    band_deg: float = 2.0
    guard_spacing: float | None = None

    def settings(self, mesh: MeshSpec) -> dict[str, Any]:
        """Use the same mesh margins as the transcription, including fixed-guard studies."""
        return dict(
            **asdict(self),
            angle_guard_deg=mesh.angle_guard,
            clearance_m=mesh.clearance(self.mode),
            next_clock_reserve_s=mesh.clock_reserve(self.mode),
            work_smoothing_W=mesh.smoothing(self.smoothing_W) if self.mode == "work" else None,
            accel_factor=mesh.accel_factor,
            slew_factor=mesh.slew_factor,
            expand_graph=True,
            limited_memory=self.continuation,
            recover_last=self.reps == 10,
        )


@dataclass
class Stage:
    """Only small summaries cross process boundaries. Large arrays stay in stage files."""

    path: Path
    row: dict[str, Any]

    @property
    def eligible(self) -> bool:
        required = ("eligible", "physical", "planned_ok", "mesh_ok")
        return (
            all(self.row.get(key) for key in required)
            and tuple(self.row.get("replay_steps_s", ())) == GRIDS
            and all(
                self.row.get(k) is not None and np.isfinite(self.row[k]) for k in ("work_J", "torque2")
            )
        )

    def write[T, **P](self, fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
        before = monotonic()
        value = fn(*args, **kwargs)
        self.row["io_s"] += monotonic() - before
        return value

    def guess(self) -> PhaseGuess:
        path = self.path / "projected.npz"
        if digest(path) != self.row["projected_sha256"]:
            raise ValueError(f"projection changed since verification at {self.path}")
        with np.load(path) as fit:
            return PhaseGuess(fit["durations"], fit["t"], fit["x"], fit["u"])

    def curve(self) -> MomentCurve:
        curve, key = read_control(self.path / "controls.csv")
        if key != self.row["sha256"]:
            raise ValueError(f"control changed since verification at {self.path}")
        return curve

    def hip(self) -> HipAudit:
        return json.loads((self.path / "hip.json").read_text())

    def cost(self, mode: str, *, screen: bool = False) -> float:
        key = "work_J" if mode == "work" else "torque2"
        return self.row[("screen_" if screen else "") + key]


def _path_constraint(
    spec: Pass, parent: Stage | None, guess: PhaseGuess | None
) -> PathConstraint | None:
    if spec.origin == "free":
        return None
    if parent is None or guess is None:
        raise ValueError("a measured parent is required for a hip restriction")
    hip = parent.hip()
    if measured_peak(hip, spec.origin) is None:
        raise ValueError(f"no complete {spec.origin} windows for {parent.path}")
    grid = hip["grids"][-1]
    if spec.origin == "entry":
        return hip_constraints.restriction(guess, grid["events"]["windows"], spec.band_deg - 0.12)
    times = [w["minimum_start_s"] for w in grid["windows"]]
    return hip_constraints.constraint(guess, times, spec.band_deg - 0.12, sparse=True, observables={})


def _record_replay(
    stage: Stage,
    spec: Pass,
    fitted: PhaseGuess,
    bounds: MotionBounds,
    *,
    matched_parent: Stage | None = None,
) -> None:
    """Screening selects parents. Only nominal full-horizon replays enter free ranking."""
    row = stage.row
    protocol, _ = settings(spec.reps)
    mesh_ok, widths = protocol.assess_mesh(fitted.t, fitted.durations, row["mesh"], spec.spacing)
    planned = protocol.planned_clocks_fit(fitted.durations) and fitted.t[-1] <= bounds.problem.horizon
    curve = matched_parent.curve() if matched_parent else horizon_curve(fitted.t, fitted.tau_act, bounds)
    row.update(
        mesh_ok=bool(mesh_ok),
        widths_s=widths.tolist(),
        planned_ok=bool(planned),
        sha256=stage.write(write_control, stage.path / "controls.csv", curve),
    )
    if not mesh_ok or not planned:
        row["reason"] = "actual mesh too wide" if not mesh_ok else "planned clock exceeded"
        return

    if spec.reps == 1:
        check, motion, runs = screen_single(curve, bounds)
        if not check["verified"] or motion is None:
            row["reason"] = check["reason"] or "failed two-grid single screen"
            return
        if spec.mode == "torque":
            timing = reversal_timing(motion)
            row["screen_timing"] = timing
            if spec.reversal and not timing["reversal"]:
                row["reason"] = "preparation missed hip reversal"
                return
        row.update(screen_ok=True, screen_work_J=check["work_J"], screen_torque2=check["torque2"])
        if spec.preparation:
            row.update(
                reason="preparation only",
                work_J=check["work_J"],
                torque2=check["torque2"],
                replay_steps_s=GRIDS[:2],
                physical=True,
            )
            return

        grids = [
            measure(curve, 1, dt, bounds.problem.horizon, motion_bounds=bounds, run=run)[0]
            for dt, run in zip(GRIDS, [*runs, None], strict=True)
        ]
        reason = convergence_reason(grids)
        audit = Audit(not reason, reason, grids)
    elif spec.nominal_seed:
        # Resolve planned timing and the independent full-horizon pool score together.
        nominal, planned = [], []
        for dt in GRIDS:
            full, prefix, _, _ = paired_measure(curve, 10, dt, float(fitted.t[-1]), motion_bounds=bounds)
            nominal.append(full)
            planned.append(prefix)
        screen_reason = convergence_reason(planned)
        row.update(screen_ok=not screen_reason, screen_reason=screen_reason)
        stage.write(data, stage.path / "screen.json", Audit(not screen_reason, screen_reason, planned))
        reason = convergence_reason(nominal)
        audit = Audit(not reason, reason, nominal)
    elif matched_parent and matched_parent.row.get("nominal_seed"):
        # A matched seed uses identical torque bytes and different initial states.
        # Reuse its nominal grid results while evaluating the separate hip clock.
        hip, _ = assess(curve, phase_end_time(fitted.durations), bounds)
        stage.write(data, stage.path / "hip.json", hip)
        for key in ("physical", "replay_steps_s", "events", "work_J", "torque2", "reason"):
            row[key] = matched_parent.row[key]
        row.update(
            screen_ok=hip["physical"],
            eligible=matched_parent.eligible and hip["physical"],
            nominal_stage=matched_parent.row["stage"],
        )
        if not hip["physical"]:
            row["reason"] = hip["reason"] or "incomplete matched seed windows"
        return
    elif matched_parent or spec.origin != "free":
        audit, hip, _, _ = assess_both(curve, phase_end_time(fitted.durations), bounds)
        stage.write(data, stage.path / "hip.json", hip)
        if matched_parent and not hip["physical"]:
            row.update(reason=hip["reason"] or "incomplete matched seed windows")
            return
        if spec.origin != "free":
            peak = measured_peak(hip, spec.origin)
            row.update(
                hip_peak_deg=peak,
                intervention_ok=peak is not None and peak <= 2.0,
                band_ok=peak is not None and peak <= spec.band_deg,
            )
    elif spec.reps == 10 and spec.preparation:
        audit, _ = verify(curve, 10, planned_end=float(fitted.t[-1]), motion_bounds=bounds)
        row["replay_clock"] = "planned prefix with full fallback"
    else:
        audit, _ = verify(curve, spec.reps, motion_bounds=bounds)

    stage.write(data, stage.path / "audit.json", audit)
    if spec.reps == 2:
        # Reuse the first two integrations for selecting the next mesh's parent.
        a, b = audit.grids[:2]
        ok = not any(g.measured["reason"] or g.events.reason for g in (a, b))
        if (
            ok
            and "work_J" in b.measured
            and not convergence_reason([replace(g, reason="") for g in (a, b)])
        ):
            row.update(
                screen_ok=True, screen_work_J=b.measured["work_J"], screen_torque2=b.measured["torque2"]
            )
    last = audit.grids[-1]
    row.update(
        physical=audit.verified,
        reason=audit.reason,
        replay_steps_s=GRIDS,
        events=last.events.windows,
        work_J=last.measured.get("work_J"),
        torque2=last.measured.get("torque2"),
    )
    if spec.reps == 10 and not spec.nominal_seed:
        row["screen_ok"] = audit.verified
    if audit.verified and len(audit.grids) == len(GRIDS):
        row["eligible"] = not spec.preparation or spec.nominal_seed and row["screen_ok"]
        if spec.preparation and not row["eligible"]:
            row["reason"] = "preparation only"


def execute(
    path: Path,
    spec: Pass,
    guess: PhaseGuess | None,
    parent: Stage | None,
    *,
    profile: bool,
    mesh: list[int] | None = None,
    matched: bool = False,
    trial: str | None = None,
) -> Stage:
    """Persist all stages, including projected failures and budget-limited iterates."""
    started = monotonic()
    path.mkdir(parents=True, exist_ok=False)
    protocol, bounds = settings(spec.reps)
    if matched:
        if parent is None:
            raise ValueError("missing seed parent")
        mesh = parent.row["mesh"]
    resolved = MeshSpec.resolve(
        protocol,
        guess,
        spec.guard_spacing or spec.spacing,
        mesh,
        guard_mesh=spec.guard_mesh,
        reserve_clock=spec.continuation,
        width_limit_s=spec.spacing if spec.continuation or trial else None,
        polish=spec.polish,
    )
    row = dict(
        **spec.settings(resolved),
        parent=parent.row["stage"] if parent else None,
        stage=f"{path.parent.name}/{path.name}",
        eligible=False,
        screen_ok=False,
        physical=False,
        planned_ok=False,
        mesh_ok=False,
        reason="",
        work_J=None,
        torque2=None,
        projection_s=0.0,
        replay_s=0.0,
        io_s=0.0,
    )
    stage = Stage(path, row)
    if parent:
        row.update(
            parent_control_sha256=parent.row.get("sha256"),
            parent_projected_sha256=parent.row.get("projected_sha256"),
        )
    if trial:
        assert parent is not None
        row.update(trial=trial, start=parent.row["start"], source_mode=parent.row["mode"])
    if guess is not None:
        row["guess_sha256"] = {
            key: sha256(a.tobytes()).hexdigest() for key, a in guess.storage_arrays().items()
        }

    def record_history(status: str, iterations: int, trace: dict[str, list[float]]) -> None:
        row.update(status=status, iterations=iterations)
        history = {
            key: [v if np.isfinite(v) else None for v in trace[key]]
            for key in ("obj", "inf_pr", "inf_du")
        }
        target = path / "iterations.json"
        stage.write(data, target, history)
        row["history_sha256"] = digest(target)

    print(
        f"{row['stage']}  {spec.mode}  {spec.spacing * 1e3:g} ms  {spec.budget} iterations", flush=True
    )
    try:
        if matched:
            assert parent and guess is not None
            fit = reconstruct(guess.durations, parent.curve(), parent.row["mesh"], bounds=bounds)
            row.update(
                status="reconstructed",
                iterations=0,
                build_s=0.0,
                solve_s=0.0,
                first_iteration_s=None,
                mesh=parent.row["mesh"],
                primal_residual=None,
                dual_residual=None,
                projection_s=monotonic() - started,
            )
        else:
            mesh = list(resolved.counts)
            row["mesh"] = mesh
            stage.write(data, path / "launch.json", row)
            sol = solve(
                spec.mode,
                guess,
                spec.guard_spacing or spec.spacing,
                bounds,
                protocol,
                seed=spec.seed,
                reversal=spec.reversal,
                polish=spec.polish,
                mesh_counts=mesh,
                max_iter=spec.budget,
                guard_mesh=spec.guard_mesh,
                recover_last=spec.reps == 10,
                reserve_clock=spec.continuation,
                work_smoothing_W=spec.smoothing_W,
                width_limit_s=spec.spacing if spec.continuation or trial else None,
                profile=profile,
                path_constraint=_path_constraint(spec, parent, guess),
                limited_memory=spec.continuation,
                on_iterations=record_history if trial else None,
            )
            raw = sol.result
            row.update(
                mesh=sol.mesh,
                variables=sol.variables,
                constraints=sol.constraints,
                status=raw["status"],
                iterations=raw["iterations"],
                build_s=sol.build_s,
                solve_s=sol.solve_s,
                cache_hit=sol.cache_hit,
                first_iteration_s=sol.first_iteration_s,
                backend_wall_s=sol.backend_wall_s,
                ipopt_options=sol.ipopt_options,
                failed_constraints=sol.failed_constraints,
                converged=raw["status"] in {"Solve_Succeeded", "Solved_To_Acceptable_Level"},
            )
            stage.write(
                save_npz,
                path / "primal.npz",
                durations=sol.durations,
                t=raw["t"],
                x=raw["x"],
                u=raw["tau_act"],
            )
            row["primal_sha256"] = stage.write(digest, path / "primal.npz")
            for key in ("primal_residual", "dual_residual", "transcription_cost"):
                if not np.isfinite(raw[key]):
                    raise ValueError(f"nonfinite {key}")
                row[key] = raw[key]
            before = monotonic()
            projected = project(raw, bounds)
            fit = PhaseGuess(sol.durations, projected["t"], projected["x"], projected["tau_act"])
            row.update(
                projection_s=monotonic() - before,
                projection_residual=projected["projection_residual"],
                projection_max_Nm=projected["projection_max_Nm"],
            )

        if (
            fit.x.shape != (len(fit.t), 8)
            or fit.tau_act.shape != (len(fit.t), 3)
            or any(not np.isfinite(a).all() for a in fit)
        ):
            raise ValueError("invalid projected states or torques")
        stage.write(save_npz, path / "projected.npz", **fit.storage_arrays())
        row.update(
            projected_sha256=stage.write(digest, path / "projected.npz"),
            durations_s=fit.durations.tolist(),
        )
        before = monotonic()
        io = row["io_s"]
        _record_replay(stage, spec, fit, bounds, matched_parent=parent if matched else None)
        row["replay_s"] = monotonic() - before - (row["io_s"] - io)
    except (ValueError, ArithmeticError, RuntimeError, np.linalg.LinAlgError) as error:
        row.update(eligible=False, reason=str(error))
    row["elapsed_s"] = monotonic() - started
    data(path / "stage.json", row)
    print(f"{row['stage']}  {row.get('status', 'failed')}  {row['reason'] or 'verified'}", flush=True)
    return stage
