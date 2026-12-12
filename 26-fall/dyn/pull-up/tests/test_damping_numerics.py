"""Check the damped Radau graph, projection and matched initialization."""

import unittest
from dataclasses import replace

import casadi as ca
import numpy as np

from pullup.model import MomentCurve, PullUpModel, derivative, simulate
from pullup.model.protocol import settings
from pullup.ocp import MeshSpec
from pullup.ocp.radau import dynamics
from pullup.ocp.transcription import Formulation, assemble
from pullup.records import SolveMode
from pullup.solver import clear_cache, solve
from pullup.solver.projection import SCALE, propagate


class DampedNumerics(unittest.TestCase):
    def setUp(self) -> None:
        protocol, bounds = settings(1)
        self.spec = Formulation("torque", MeshSpec((4, 1), 0.05), bounds, protocol, False, 4.0)
        body = replace(bounds.problem.body, leg_inertia_kgm2=2.7)
        modified = replace(bounds, problem=replace(bounds.problem, body=body))
        self.modified = replace(self.spec, bounds=modified)

    def test_damped_dynamics_and_jacobian(self) -> None:
        body = self.spec.bounds.problem.body
        rhs = dynamics(body)
        self.assertIsNot(rhs, dynamics(self.modified.bounds.problem.body))
        rng = np.random.default_rng(23)
        x, tau_act = rng.normal(size=(8, 8)), 10 * rng.normal(size=(8, 3))
        np.testing.assert_allclose(
            np.asarray(rhs.map(len(x))(x.T, tau_act.T)).T, derivative(x, tau_act, body), atol=1e-10
        )
        z = ca.SX.sym("z", 11)
        jacobian = ca.Function("damped_jacobian", [z], [ca.jacobian(rhs(z[:8], z[8:]), z)])
        point = np.r_[x[0], tau_act[0]]
        step = 1e-5
        perturbed = point + step * np.vstack((np.eye(11), -np.eye(11)))
        plus, minus = np.split(derivative(perturbed[:, :8], perturbed[:, 8:], body), 2)
        np.testing.assert_allclose(jacobian(point), (plus - minus).T / (2 * step), atol=1e-7, rtol=1e-7)

    def test_projection_flow_matches_independent_simulation(self) -> None:
        problem = self.spec.bounds.problem
        initial = np.r_[problem.q0, [0.2, -0.1, 0.5, 0.1]]
        law = MomentCurve([0, 0.012], [[0, 0, 0], [3, -4, 5]])
        caps = np.asarray(problem.caps)
        local = np.r_[initial / SCALE, (law.nodes / caps).ravel()]
        final = propagate(local[None], law.times[1:], problem.body, caps)[0] * SCALE
        run = simulate(
            PullUpModel(problem.body),
            initial[:4],
            initial[4:],
            law.times,
            law,
            method="DOP853",
            max_step=0.0005,
        )
        np.testing.assert_allclose(final, np.r_[run.q[-1], run.omega[-1]], atol=1e-10, rtol=1e-10)

    def test_frozen_primals_and_actuator_objectives(self) -> None:
        start = self.spec.start(None, 2)
        start.tau_act_scaled[:, 1:] = np.array([[0.3], [-0.2], [0.1]])

        def objective(spec: Formulation, mode: SolveMode) -> float:
            problem = assemble(replace(spec, mode=mode), start, None)
            problem.initialize(start)
            opt = problem.opt
            return float(opt.debug.value(opt.f, opt.initial()))

        for mode in ("work", "torque"):
            self.assertEqual(objective(self.spec, mode), objective(self.modified, mode))

    def test_solver_cache_isolation(self) -> None:
        clear_cache()
        self.addCleanup(clear_cache)
        results = []
        for spec in (self.spec, self.modified, self.spec):
            results.append(
                solve(
                    "torque",
                    None,
                    0.05,
                    spec.bounds,
                    spec.protocol,
                    mesh_counts=[4, 1],
                    max_iter=1,
                )
            )
        self.assertEqual([s.cache_hit for s in results], [False, False, True])
        first, modified, repeat = results
        np.testing.assert_array_equal(first.result["x"], repeat.result["x"])
        self.assertFalse(np.allclose(first.result["x"], modified.result["x"]))
