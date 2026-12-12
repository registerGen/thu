"""Process-local IPOPT backend. No candidate selection or physical scoring."""

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic

import casadi as ca
import numpy as np

from pullup.model import Array, MotionBounds
from pullup.model.protocol import RepProtocol
from pullup.ocp import MeshSpec, RadauProblem
from pullup.ocp.initialization import StageGuess, knot_times
from pullup.ocp.radau import dynamics
from pullup.ocp.transcription import Formulation, PathConstraint, assemble
from pullup.records import PhaseGuess, SolveMode, SolverResult

from .jacobian import ConstraintCache


@dataclass
class Solution:
    """Raw primal values and solver diagnostics, before projection or replay."""

    result: SolverResult
    durations: Array
    mesh: list[int]
    variables: int
    constraints: int
    build_s: float
    solve_s: float
    failed_constraints: list[dict[str, object]] | None
    backend_wall_s: dict[str, float]
    first_iteration_s: float | None
    cache_hit: bool
    ipopt_options: dict[str, int | str | float]


@dataclass(frozen=True)
class SolverOptions:
    max_iter: int | None = None
    limited_memory: bool = False
    expand_graph: bool = True
    profile: bool = False

    def ipopt(self, spec: Formulation) -> dict[str, int | str | float]:
        iterations = self.max_iter
        if iterations is None:
            iterations = 650 if spec.mode == "feasible" else 500
        if type(iterations) is not int or iterations < 0:
            raise ValueError("expected a nonnegative iteration budget")
        options = dict(
            print_level=0,
            sb="yes",
            max_iter=iterations,
            tol=2e-7,
            acceptable_tol=5e-6,
            bound_relax_factor=1e-10,
            linear_solver="mumps",
        )
        if not spec.mesh.single or spec.mode != "feasible":
            options.update(
                mu_strategy="adaptive",
                acceptable_tol=5e-4,
                acceptable_iter=5,
                acceptable_constr_viol_tol=1e-7,
                acceptable_obj_change_tol=1e-7,
            )
        if self.limited_memory:
            options.update(hessian_approximation="limited-memory")
        if self.profile:
            options.update(print_level=3, print_timing_statistics="yes")
        return options


@dataclass
class _Clock:
    started: float = 0.0
    first: float | None = None

    def iteration(self, _index: int) -> None:
        # CasADi constructs the native solver and derivatives lazily on solve.
        if self.first is None:
            self.first = monotonic() - self.started


class _Worker:
    """Keep the three standard single torque graphs or one larger NLP.

    Experiments use separate processes, each solving serially. Tracking and
    external path callbacks can embed arbitrary target values in expressions,
    so those problems get fresh graphs. A hip Jacobian may still be reused
    after checking the complete canonical constraint expression.
    """

    def __init__(self) -> None:
        self.cache: OrderedDict[tuple[Formulation, SolverOptions], RadauProblem] = OrderedDict()
        self.clock = _Clock()
        self.derivatives = ConstraintCache()

    def prepare(
        self,
        spec: Formulation,
        options: SolverOptions,
        start: StageGuess,
        path_constraint: PathConstraint | None,
    ) -> tuple[RadauProblem, bool]:
        key = (spec, options) if path_constraint is None and spec.mode != "feasible" else None
        if key is not None and key in self.cache:
            self.cache.move_to_end(key)
            problem = self.cache[key]
            problem.initialize(start)
            return problem, True

        # Release old factorizations before building a large solver. Single
        # multistarts interleave coarse, fine and final guard settings.
        if not _small(spec) or any(not _small(old) for old, _ in self.cache):
            self.cache.clear()
        if len(self.cache) >= 3:
            self.cache.popitem(last=False)
        ipopt = options.ipopt(spec)
        problem = assemble(spec, start, path_constraint)
        problem.initialize(start)
        plugin: dict[str, bool | ca.Function] = dict(
            print_time=False, expand=options.expand_graph, record_time=True
        )
        if path_constraint is not None and options.limited_memory and options.expand_graph:
            plugin["jac_g"] = self.derivatives.get(problem.opt)
        problem.opt.callback(self.clock.iteration)
        problem.opt.solver("ipopt", plugin, ipopt)
        if key is not None:
            self.cache[key] = problem
        return problem, False


def _small(spec: Formulation) -> bool:
    return spec.mesh.single and sum(spec.mesh.counts) <= 126


_worker = _Worker()


def clear_cache() -> None:
    """Release solver and derivative caches between independent benchmark runs."""
    global _worker
    _worker = _Worker()
    dynamics.cache_clear()


def _violations(sol: ca.OptiAdvanced, opt: ca.Opti) -> list[dict[str, object]]:
    g = np.asarray(sol.value(opt.g)).ravel()
    low = np.asarray(sol.value(opt.lbg)).ravel()
    high = np.asarray(sol.value(opt.ubg)).ravel()
    gap = np.maximum(low - g, g - high)
    return [
        dict(index=int(i), violation=float(gap[i]), description=sol.g_describe(int(i)))
        for i in np.argsort(gap)[-8:][::-1]
        if gap[i] > 0.0
    ]


_RECOVERABLE = {
    "Infeasible_Problem_Detected",
    "Restoration_Failed",
    "Error_In_Step_Computation",
    "Search_Direction_Becomes_Too_Small",
    "Maximum_WallTime_Exceeded",
}


def solve(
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
    max_iter: int | None = None,
    guard_mesh: bool = False,
    recover_last: bool = False,
    reserve_clock: bool = False,
    work_smoothing_W: float | None = None,
    width_limit_s: float | None = None,
    path_constraint: PathConstraint | None = None,
    limited_memory: bool = False,
    expand_graph: bool = True,
    profile: bool = False,
    on_iterations: Callable[[str, int, dict[str, list[float]]], None] | None = None,
) -> Solution:
    """Solve from a primal start without carrying forward IPOPT multipliers.

    Pass mesh_counts to fix the mesh independently of the phase guess.
    """
    begin = monotonic()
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
    options = SolverOptions(max_iter, limited_memory, expand_graph, profile)
    start = spec.start(guess, seed)
    problem, hit = _worker.prepare(spec, options, start, path_constraint)
    opt = problem.opt
    _worker.clock.started, _worker.clock.first = begin, None
    failed = None
    built = monotonic()
    try:
        sol = opt.solve_limited()
    except RuntimeError:
        if on_iterations is not None and (trace := opt.debug.stats().get("iterations")):
            failure = opt.debug.stats()
            on_iterations(failure["return_status"], failure["iter_count"], trace)
            on_iterations = None
        if not recover_last:
            raise
        sol = opt.debug
        if sol.stats()["return_status"] not in _RECOVERABLE:
            raise
        failed = _violations(sol, opt)
    elapsed = monotonic() - built
    stats = sol.stats()
    if on_iterations is not None:
        on_iterations(stats["return_status"], stats["iter_count"], stats["iterations"])
    ds = np.array([float(sol.value(d)) for d in problem.durations])
    t = knot_times(ds, mesh.counts)
    raw = SolverResult(
        t=t,
        x=np.vstack((bounds.problem.initial, np.asarray(sol.value(problem.stages[-1])).T)),
        tau_act=np.asarray(sol.value(problem.tau_act)).T,
        ascent=float(ds[0]),
        iterations=int(stats["iter_count"]),
        status=stats["return_status"],
        transcription_cost=float(sol.value(opt.f)),
        max_step=float(np.diff(t).max()),
        primal_residual=float(stats["iterations"]["inf_pr"][-1]),
        dual_residual=float(stats["iterations"]["inf_du"][-1]),
    )
    backend = {k: float(v) for k, v in stats.items() if k.startswith("t_wall_")}
    return Solution(
        raw,
        ds,
        list(mesh.counts),
        int(opt.nx),
        int(opt.ng),
        built - begin,
        elapsed,
        failed,
        backend,
        _worker.clock.first,
        hit,
        options.ipopt(spec),
    )
