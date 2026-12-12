"""Degree-four right Radau transcription shared by all repetition counts.

Only the moving durations, normalized torque knots and collocation states are
free in the nominal problem. A hold has fixed duration. The last stage is at
the right endpoint, so a join needs neither an extra state nor an equality.
"""

from collections.abc import Callable
from dataclasses import dataclass

import casadi as ca
import numpy as np

from pullup.model import MotionBounds
from pullup.model.protocol import RepProtocol
from pullup.records import PhaseGuess, SolveMode

from .initialization import StageGuess, interpolate
from .mesh import MeshSpec
from .radau import (
    DEGREE,
    STAGES,
    bound_polynomial,
    constrain_reversal,
    dynamics,
    interval_equation,
    quadrature,
)

type PathConstraint = Callable[[ca.Opti, list[ca.MX], list[ca.MX], list[int]], None]


@dataclass
class RadauProblem:
    """Symbolic handles needed to initialize, inspect and decode the NLP."""

    opt: ca.Opti
    mesh: MeshSpec
    durations: list[ca.MX]
    tau_act_scaled: ca.MX
    tau_act: ca.MX
    stages: list[ca.MX]

    def initialize(self, start: StageGuess) -> None:
        for d, value in zip(self.durations, start.durations, strict=True):
            if d.is_symbolic():
                self.opt.set_initial(d, value)
        self.opt.set_initial(self.tau_act_scaled, start.tau_act_scaled)
        for x, target in zip(self.stages, start.states, strict=True):
            self.opt.set_initial(x, target.T)


@dataclass(frozen=True)
class Formulation:
    mode: SolveMode
    mesh: MeshSpec
    bounds: MotionBounds
    protocol: RepProtocol
    reversal: bool
    smoothing_W: float

    def __post_init__(self) -> None:
        task = self.bounds.problem.task
        if self.mode not in ("feasible", "work", "torque"):
            raise ValueError("unknown collocation objective")
        if task.repetitions != self.protocol.repetitions or task.hold != self.protocol.hold:
            raise ValueError("inconsistent model and protocol")
        if self.reversal and not self.mesh.single:
            raise ValueError("reversal preparation requires a single ascent")

    def start(self, guess: PhaseGuess | None, seed: int) -> StageGuess:
        problem = self.bounds.problem
        start = interpolate(
            guess,
            self.mesh.counts,
            problem.body,
            np.asarray(problem.caps),
            self.protocol.hold,
            seed,
            self.mode == "feasible",
        )
        start.tau_act_scaled[:, 0] = np.asarray(self.bounds.initial_tau_act) / problem.caps
        return start


def _clock(opt: ca.Opti, spec: Formulation) -> tuple[list[ca.MX], ca.MX, ca.MX]:
    mesh, protocol = spec.mesh, spec.protocol
    counts = mesh.counts
    ds = []
    for i, phase in enumerate(protocol.layout):
        if phase == "hold":
            ds.append(ca.MX(protocol.hold))
            continue
        d = opt.variable()
        deadline = protocol.phase_limit(i)
        opt.subject_to(opt.bounded(0.0 if mesh.single else 0.001, d, deadline - protocol.hold))
        if mesh.guard_mesh:
            # Reserve 10 ns against solver bound roundoff on a final mesh attempt.
            opt.subject_to(d <= counts[i] * (mesh.width_limit_s or mesh.spacing) - 1e-8)
        ds.append(d)
    # Preserve the default graph. A shorter total clock never redistributes deadlines.
    horizon = spec.bounds.problem.horizon
    if horizon < protocol.first_deadline + (protocol.repetitions - 1) * protocol.next_deadline:
        opt.subject_to(sum(ds) <= horizon)
    if mesh.single:
        n, nh = counts
        hold = protocol.hold
        width = ca.horzcat(ca.repmat(ds[0] / n, 1, n), ca.DM.ones(1, nh) * hold / nh)
        starts = (
            np.r_[np.arange(n) / n, np.ones(nh)][None, :] * ds[0]
            + ca.DM(np.r_[np.zeros(n), np.arange(nh) * hold / nh]).T
        )
    else:
        # Clearance can cause a measured hold to start before its planned time.
        reserve = mesh.clock_reserve(spec.mode)
        for i in range(2, len(ds), 3):
            opt.subject_to(sum(ds[i : i + 3]) <= protocol.phase_limit(i) - reserve)
        width = ca.horzcat(*(ca.repmat(d / k, 1, k) for d, k in zip(ds, counts, strict=True)))
        starts = ca.horzcat(
            *(
                sum(ds[:i]) + ca.DM(np.arange(k) / k).T * d
                for i, (d, k) in enumerate(zip(ds, counts, strict=True))
            )
        )
    return ds, width, starts


def _controls(opt: ca.Opti, spec: Formulation, width: ca.MX) -> tuple[ca.MX, ca.MX]:
    bounds = spec.bounds
    caps = np.asarray(bounds.problem.caps)
    tau_act_scaled = opt.variable(3, width.size2() + 1)
    opt.subject_to(opt.bounded(-1, tau_act_scaled, 1))
    tau_act = ca.diag(ca.DM(caps)) @ tau_act_scaled
    initial = ca.DM(np.asarray(bounds.initial_tau_act) / caps)
    opt.subject_to(tau_act_scaled[:, 0] == initial)
    delta = tau_act[:, 1:] - tau_act[:, :-1]
    slew_guard = spec.mesh.slew_factor
    allowed = (
        slew_guard * ca.DM(bounds.slew) @ width
        if spec.mesh.single
        else ca.DM(bounds.slew) @ width * slew_guard
    )
    opt.subject_to(ca.vec(allowed - delta) >= 0)
    opt.subject_to(ca.vec(allowed + delta) >= 0)
    return tau_act_scaled, tau_act


def _events(opt: ca.Opti, spec: Formulation, q: ca.MX, endpoint: bool) -> None:
    problem = spec.bounds.problem
    l1, l2 = problem.body.lengths[:2]
    height = l1 * ca.sin(q[0, :]) + l2 * ca.sin(q[1, :])
    clearance = problem.task.height + spec.mesh.clearance(spec.mode)
    i = 0
    for phase, k in zip(spec.protocol.layout, spec.mesh.counts, strict=True):
        if phase == "hold":
            # Preserve the two original row orders for comparison at iteration limits.
            if spec.mesh.single:
                opt.subject_to(height[:, i : i + k] >= clearance)
                if endpoint:
                    opt.subject_to(height[:, i - 1] >= clearance)
            else:
                opt.subject_to(height[:, i - int(endpoint) : i + k] >= clearance)
        if phase == "descent" and endpoint:
            bottom = problem.task.bottom
            e = i + k - 1
            bottom_height = -sum(problem.body.lengths[:2]) + bottom.max_rise_above_hang
            opt.subject_to(height[e] <= bottom_height - 0.0003)
            guard = np.deg2rad(0.10)
            opt.subject_to(q[1, e] - q[0, e] <= bottom.elbow_tolerance - guard)
        i += k


def _equations(
    nlp: RadauProblem, spec: Formulation, left: ca.MX, width: ca.MX, refine: bool
) -> list[ca.MX]:
    opt, mesh, bounds = nlp.opt, spec.mesh, spec.bounds
    n = width.size2()
    rhs = dynamics(bounds.problem.body).map(n)
    angles = np.deg2rad(bounds.angles_deg)
    # Preserve rounding order (the angle units differ at this intermediate step).
    accel = (
        np.deg2rad(np.asarray(bounds.acceleration) * mesh.accel_factor)
        if mesh.single
        else np.deg2rad(bounds.acceleration) * mesh.accel_factor
    )
    cap = ca.repmat(ca.DM(accel), 1, n)
    stage_torques = []
    for j, c in enumerate(STAGES):
        x = nlp.stages[j]
        stage_tau_act = (1 - c) * nlp.tau_act[:, :-1] + c * nlp.tau_act[:, 1:]
        stage_torques.append(stage_tau_act)
        rate = rhs(x, stage_tau_act)
        if not mesh.single:
            interval_equation(opt, left, nlp.stages, j, width, rate)
        a = ca.vertcat(rate[4, :], rate[5, :], rate[5, :] - rate[4, :])
        opt.subject_to(opt.bounded(-ca.vec(cap), ca.vec(a), ca.vec(cap)))
        if mesh.single:
            interval_equation(opt, left, nlp.stages, j, width, rate)
        q = x[:4, :]
        if refine:
            launch = ca.vertcat(
                q[1, 0] - q[0, 0], np.pi + q[2, 0] - q[1, 0], q[2, 0] - q[3, 0], q[2, 0] + np.pi / 2
            )
            opt.subject_to(opt.bounded(ca.DM(angles[:, 0]), launch, ca.DM(angles[:, 1])))
        _events(opt, spec, q, j == DEGREE - 1)
    return stage_torques


def _objective(
    nlp: RadauProblem, spec: Formulation, width: ca.MX, start: StageGuess, stage_torques: list[ca.MX]
) -> ca.MX:
    """Smooth work for IPOPT. Independent replay integrates the positive part."""
    tau_act = nlp.tau_act
    a, b = tau_act[:, :-1], tau_act[:, 1:]
    squared = ca.sum2(width * ca.sum1(a * a + a * b + b * b)) / 3
    if spec.mode == "torque":
        return squared / 10000
    cost = ca.MX(0.0)
    for j, stage_tau_act in enumerate(stage_torques):
        x = nlp.stages[j]
        if spec.mode == "work":
            omega = x[4:, :]
            # Preserve one shared torque node per stage for dynamics and work.
            # This fixes the AD accumulation order near IPOPT iteration limits.
            omega_rel = omega[1:, :] - omega[:-1, :]
            power = stage_tau_act * omega_rel
            squared_power = power * power if spec.mesh.single else power**2
            values = 0.5 * (power + ca.sqrt(squared_power + spec.smoothing_W**2))
            cost += quadrature(j, width, values) / 100
        else:
            target = ca.DM(start.states[j][:, :4].T)
            cost += quadrature(j, width, (x[:4, :] - target) ** 2)
    if spec.mode == "feasible":
        # This auxiliary tracking cost is used only to construct a feasible start.
        variation = 0.1 * ca.sumsqr(nlp.tau_act_scaled[:, 1:] - nlp.tau_act_scaled[:, :-1])
        if spec.mesh.single:
            cost = (
                cost + squared / 150000 + 0.1 * (nlp.durations[0] - start.durations[0]) ** 2 + variation
            )
        else:
            cost += squared / 150000 + variation
            cost += 0.1 * sum((d - v) ** 2 for d, v in zip(nlp.durations, start.durations, strict=True))
    return cost


def assemble(
    spec: Formulation, start: StageGuess, path_constraint: PathConstraint | None
) -> RadauProblem:
    """Build the graph without binding an IPOPT backend or retaining a solution."""
    opt = ca.Opti()
    mesh = spec.mesh
    ds, width, starts = _clock(opt, spec)
    tau_act_scaled, tau_act = _controls(opt, spec, width)
    n = sum(mesh.counts)
    stages = [opt.variable(8, n) for _ in STAGES]
    left = ca.horzcat(ca.DM(spec.bounds.problem.initial), stages[-1][:, :-1])
    refine = not mesh.single or spec.mode != "feasible"
    bound_polynomial(opt, spec.bounds, stages, left, width, starts, n, mesh.angle_guard, refine)
    if path_constraint is not None:
        path_constraint(opt, stages, ds, list(mesh.counts))
    nlp = RadauProblem(opt, mesh, ds, tau_act_scaled, tau_act, stages)
    stage_torques = _equations(nlp, spec, left, width, refine)
    if spec.reversal:
        constrain_reversal(opt, stages, mesh.counts[0])
    opt.minimize(_objective(nlp, spec, width, start, stage_torques))
    return nlp


def build_problem(
    mode: SolveMode,
    guess: PhaseGuess | None,
    spacing: float,
    bounds: MotionBounds,
    protocol: RepProtocol,
    *,
    seed: int = 2,
    polish: bool = False,
    reversal: bool = False,
    mesh_counts: list[int] | None = None,
    guard_mesh: bool = False,
    reserve_clock: bool = False,
    work_smoothing_W: float | None = None,
    width_limit_s: float | None = None,
    path_constraint: PathConstraint | None = None,
) -> RadauProblem:
    """Return a fresh, initialized Opti graph for evaluation or derivative checks."""
    mesh = MeshSpec.resolve(
        protocol,
        guess,
        spacing,
        mesh_counts,
        guard_mesh=guard_mesh,
        reserve_clock=reserve_clock,
        width_limit_s=width_limit_s,
        polish=polish,
    )
    spec = Formulation(mode, mesh, bounds, protocol, reversal, mesh.smoothing(work_smoothing_W))
    start = spec.start(guess, seed)
    problem = assemble(spec, start, path_constraint)
    problem.initialize(start)
    return problem
