"""Numerical contracts independent of published controls."""

import unittest
import weakref
from dataclasses import replace

import casadi as ca
import numpy as np

from pullup.model import MotionBounds, derivative
from pullup.model.protocol import RepProtocol, settings
from pullup.ocp import MeshSpec, RadauProblem, build_problem, hip_constraints
from pullup.ocp.initialization import knot_times
from pullup.ocp.radau import DEGREE, STAGES, B, C, dynamics
from pullup.records import PhaseGuess, SolveMode, SolverResult
from pullup.solver import Solution, clear_cache, project, solve
from pullup.solver.jacobian import block_jacobian


def motion(reps: int) -> tuple[RepProtocol, MotionBounds, PhaseGuess]:
    protocol, bounds = settings(reps)
    ds = np.array([1.0, 0.1] + [0.5, 0.8, 0.1] * (reps - 1))
    t = np.r_[0.0, np.cumsum(ds)]
    x = np.tile(bounds.problem.initial, (len(t), 1))
    return protocol, bounds, PhaseGuess(ds, t, x, np.zeros((len(t), 3)))


class TestTranscription(unittest.TestCase):
    def test_radau_basis_and_weights(self) -> None:
        self.assertEqual(DEGREE, 4)
        self.assertEqual(STAGES[-1], 1.0)
        c = np.asarray(STAGES)
        for k in range(DEGREE + 1):
            derivative_at_stages = (np.r_[0.0, c] ** k) @ np.asarray(C)
            np.testing.assert_allclose(derivative_at_stages, k * c ** (k - 1), atol=1e-12)
        for k in range(2 * DEGREE - 1):
            self.assertAlmostEqual(float(np.asarray(B).ravel() @ c**k), 1 / (k + 1), places=12)

    def test_symbolic_dynamics(self) -> None:
        body = settings(1)[1].problem.body
        rng = np.random.default_rng(20)
        x, tau_act = rng.normal(size=(10, 8)), rng.normal(size=(10, 3)) * 40
        symbolic = np.asarray(dynamics(body).map(len(x))(x.T, tau_act.T)).T
        np.testing.assert_allclose(symbolic, derivative(x, tau_act, body), atol=1e-10, rtol=1e-11)

    def test_shared_endpoints_and_torque_scaling(self) -> None:
        for reps in (1, 2, 10):
            protocol, bounds, guess = motion(reps)
            counts = [2] * len(guess.durations)
            t = knot_times(guess.durations, tuple(counts))
            n = sum(counts)
            nlp = build_problem("torque", guess, 0.05, bounds, protocol, mesh_counts=counts)
            opt = nlp.opt
            self.assertEqual(opt.nx, (2 * reps - 1) + 3 * (n + 1) + DEGREE * 8 * n)
            self.assertEqual(len(np.unique(t)), n + 1)
            # Deliberately cross zero within a knot interval.
            tau_act_scaled = np.linspace(-0.5, 0.5, 3 * (n + 1)).reshape(n + 1, 3)
            opt.set_initial(nlp.tau_act_scaled, tau_act_scaled.T)
            physical = tau_act_scaled * np.asarray(bounds.problem.caps)
            np.testing.assert_allclose(
                np.asarray(opt.debug.value(nlp.tau_act, opt.initial())).T, physical
            )
            mid = 0.5 * (physical[:-1] + physical[1:])
            exact = np.diff(t) @ np.sum(mid**2 + np.diff(physical, axis=0) ** 2 / 12, axis=1)
            self.assertAlmostEqual(opt.debug.value(opt.f, opt.initial()), exact / 10000, places=12)

    def test_work_smoothing_is_per_joint(self) -> None:
        protocol, bounds, guess = motion(1)
        nlp = build_problem(
            "work", guess, 0.05, bounds, protocol, mesh_counts=[3, 1], work_smoothing_W=0.8
        )
        opt = nlp.opt
        tau_act = np.array([3.0, 3.0, 1.0])
        velocity = np.array([0.0, 1.0, 0.0, 0.0])
        opt.set_initial(nlp.tau_act_scaled, np.tile((tau_act / bounds.problem.caps)[:, None], (1, 5)))
        for stage in nlp.stages:
            opt.set_initial(stage, np.tile(np.r_[np.zeros(4), velocity][:, None], (1, 4)))
        p = tau_act * np.diff(velocity)
        expected = sum(0.5 * (p + np.hypot(p, 0.8))) * sum(guess.durations) / 100
        self.assertAlmostEqual(opt.debug.value(opt.f, opt.initial()), expected, places=12)

    def test_total_horizon_adds_only_one_clock_bound(self) -> None:
        protocol, bounds, guess = motion(2)
        short = replace(bounds, problem=replace(bounds.problem, horizon=5.5))
        opts = [
            build_problem("work", guess, 0.05, b, protocol, mesh_counts=[2, 1, 2, 2, 1]).opt
            for b in (bounds, short)
        ]
        full, reduced = opts
        self.assertEqual(reduced.ng, full.ng + 1)
        # Both graphs still give the first ascent 3 s minus the hold.
        for opt in opts:
            self.assertAlmostEqual(opt.debug.value(opt.ubg[0], opt.initial()), 2.9)
        # CasADi moves the two fixed holds to the other side of the inequality.
        remaining = reduced.debug.value(reduced.ubg[3] - reduced.g[3], reduced.initial())
        self.assertAlmostEqual(remaining, 5.5 - sum(guess.durations))

    def test_mesh_and_protocol_consistency(self) -> None:
        p, b, g = motion(1)
        self.assertEqual(MeshSpec.resolve(p, g, 0.05).counts, (58, 5))
        self.assertEqual(MeshSpec.resolve(p, g, 0.025).counts, (116, 10))
        for invalid in ([0, 1], [2.0, 3], [1], [True, 1]):
            with self.assertRaises(ValueError):
                build_problem("work", g, 0.05, b, p, mesh_counts=invalid)
        with self.assertRaises(ValueError):
            build_problem("work", None, 0.05, b, settings(2)[0], mesh_counts=[2] * 5)
        p, b, g = motion(2)
        tau_act = (1.1, -0.25, 0.3)
        bounds = replace(
            b,
            initial_tau_act=tau_act,
            problem=replace(b.problem, task=replace(b.problem.task, height=0.002)),
        )
        nlp = build_problem("work", g, 0.05, bounds, p)
        opt = nlp.opt
        values = opt.debug.value(nlp.tau_act[:, 0], opt.initial())
        np.testing.assert_allclose(values, tau_act)
        # The launch equality follows the box bounds on the control knots.
        i = len(nlp.durations) - 1 + nlp.tau_act_scaled.numel()
        for limit in (opt.lbg, opt.ubg):
            np.testing.assert_allclose(
                opt.debug.value(limit[i : i + 3], opt.initial()),
                np.asarray(tau_act) / bounds.problem.caps,
            )
        with self.assertRaises(ValueError):
            build_problem("work", g._replace(t=g.t[::-1]), 0.05, b, p)

    def test_hip_callback_adds_only_auxiliary_variables(self) -> None:
        p, b, guess = motion(2)
        mesh = [2, 1, 2, 2, 1]
        base = build_problem("torque", guess, 0.05, b, p, mesh_counts=mesh)
        path = hip_constraints.constraint(guess, [0.0, 1.6], 1.88, sparse=True)
        constrained = build_problem("torque", guess, 0.05, b, p, mesh_counts=mesh, path_constraint=path)
        self.assertEqual(constrained.opt.nx, base.opt.nx + 3)
        self.assertGreater(constrained.opt.ng, base.opt.ng)

    def test_wide_and_local_jacobian_rows(self) -> None:
        x, p = ca.SX.sym("x", 100), ca.SX.sym("p", 1)
        g = ca.vertcat(x[0] * p, ca.sumsqr(x), x[67] * x[45])
        f = ca.Function("constraints", [x, p], [g])
        jac = block_jacobian(f)
        point = np.linspace(-1.0, 1.0, 100)
        values, mat = jac(point, 2.0)
        np.testing.assert_allclose(values, f(point, 2.0))
        ref = ca.Function("ref", [x, p], [ca.jacobian(g, x)])
        np.testing.assert_allclose(mat, ref(point, 2.0))


class TestSolver(unittest.TestCase):
    def test_reuse_resets_primals_and_preserves_termination(self) -> None:
        clear_cache()
        self.addCleanup(clear_cache)
        p, b = settings(1)

        def attempt(seed: int, budget: int = 1) -> Solution:
            return solve("torque", None, 0.05, b, p, max_iter=budget, seed=seed, mesh_counts=[4, 1])

        a, changed = attempt(2), attempt(3)
        self.assertFalse(attempt(2, budget=2).cache_hit)
        repeated = attempt(2)
        self.assertFalse(a.cache_hit)
        self.assertTrue(changed.cache_hit)
        self.assertTrue(repeated.cache_hit)
        self.assertEqual(a.result["status"], "Maximum_Iterations_Exceeded")
        self.assertEqual(a.result["iterations"], 1)
        self.assertTrue(a.first_iteration_s is not None and a.first_iteration_s > 0.0)
        self.assertIn("t_wall_nlp_jac_g", a.backend_wall_s)
        self.assertNotEqual(a.result["transcription_cost"], changed.result["transcription_cost"])
        for field in ("t", "x", "tau_act"):
            np.testing.assert_allclose(repeated.result[field], a.result[field], atol=1e-12, rtol=1e-12)
        old_x = weakref.ref(changed.result["x"])
        del changed
        self.assertIsNone(old_x())

    def test_eviction_and_fresh_targets(self) -> None:
        from pullup.ocp.transcription import Formulation
        from pullup.solver.ipopt import SolverOptions, _Worker

        p, b, guess = motion(1)
        worker = _Worker()

        def prepare(count: int, mode: SolveMode = "torque") -> tuple[RadauProblem, bool]:
            mesh = MeshSpec.resolve(p, guess, 0.05, [count, 1])
            spec = Formulation(mode, mesh, b, p, False, 4.0)
            return worker.prepare(spec, SolverOptions(), spec.start(guess, 2), None)

        first, hit = prepare(2)
        self.assertFalse(hit)
        old = weakref.ref(first)
        del first
        for n in (3, 4, 5):
            prepare(n)
        self.assertIsNone(old())
        self.assertTrue(prepare(4)[1])
        self.assertFalse(prepare(3, "feasible")[1])
        self.assertFalse(prepare(3, "feasible")[1])
        self.assertFalse(prepare(126)[1])
        self.assertEqual(len(worker.cache), 1)
        self.assertFalse(prepare(4)[1])
        self.assertEqual(len(worker.cache), 1)

    def test_projection_reduces_defect_without_modifying_raw(self) -> None:
        _, b, g = motion(1)
        raw = SolverResult(
            t=np.array([0.0, 0.003, 0.006]),
            tau_act=g.tau_act.copy(),
            x=g.x.copy(),
            ascent=0.003,
            iterations=0,
            status="fixture",
            transcription_cost=0.0,
            primal_residual=1e-6,
            dual_residual=0.0,
            max_step=0.003,
        )
        raw["x"][1, 0] += 1e-6
        before = raw["x"].copy()
        b = replace(b, initial_tau_act=(0.013, -0.027, 0.005))
        projected = project(raw, b)
        self.assertLess(projected["projection_residual"], 1e-12)
        np.testing.assert_array_equal(before, raw["x"])
        np.testing.assert_array_equal(projected["tau_act"][0], b.initial_tau_act)
