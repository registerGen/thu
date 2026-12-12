"""Mechanical invariants and independent replay checks for viscous joints."""

import unittest
from dataclasses import replace

import numpy as np

from pullup.model import (
    Array,
    MomentCurve,
    PullUpModel,
    derivative,
    dissipated_power,
    generalized_forces,
    joint_power,
    passive_moments,
    simulate,
    simulate_pair,
)
from pullup.model.events import OrderedEvents
from pullup.model.metrics import phase_rows
from pullup.model.protocol import BODY, BOUNDS, DAMPING, PROTOCOL, settings
from pullup.verification import forward_replay, measure, replay_interval
from pullup.verification.extrema import jerk
from pullup.verification.replay import physical_prefix


class DampingPhysicsTests(unittest.TestCase):
    def test_studies_share_one_body(self) -> None:
        for reps in (1, 2, 10):
            self.assertIs(settings(reps)[1].problem.body, BODY)
        self.assertEqual(BODY.joint_damping_Nms_rad, DAMPING)

    def test_body_requires_positive_finite_damping(self) -> None:
        for value in (0.0, -1.0, np.inf, np.nan, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                replace(BODY, joint_damping_Nms_rad=(value, *DAMPING[1:]))

    def test_independent_joint_signs_and_internal_power(self) -> None:
        omega = np.array([1.0, -2.0, 2.0, 0.5])
        tau_damp = passive_moments(omega, BODY)
        np.testing.assert_array_equal(tau_damp, -np.diff(omega) * DAMPING)
        forces = generalized_forces(tau_damp)
        self.assertAlmostEqual(forces.sum(), 0.0)
        self.assertLess(forces @ omega, 0)
        self.assertAlmostEqual(-forces @ omega, dissipated_power(omega, BODY).sum())
        np.testing.assert_array_equal(passive_moments(np.full(4, 0.7), BODY), np.zeros(3))

    def test_prescribed_motion_compensation_and_actuator_power(self) -> None:
        rng = np.random.default_rng(314)
        x = rng.uniform(-2, 2, (16, 8))
        omega = x[:, 4:]
        nominal = rng.uniform(-10, 10, (16, 3))
        loss = np.diff(omega, axis=1) ** 2 * DAMPING
        tau_act = nominal + np.diff(omega, axis=1) * DAMPING
        p = joint_power(tau_act, omega)
        np.testing.assert_allclose(p - joint_power(nominal, omega), loss, atol=1e-13)
        rates = derivative(np.pad(x, ((0, 0), (0, 9))), tau_act, BODY)
        np.testing.assert_array_equal(rates[:, 8:11], np.maximum(p, 0))
        np.testing.assert_array_equal(rates[:, 11:14], np.minimum(p, 0))
        np.testing.assert_allclose(rates[:, 14:], loss)
        model = PullUpModel(BODY)
        for state, torque, rate in zip(x, tau_act, rates, strict=True):
            q, omega = state[:4], state[4:]
            a = model.angular_acceleration(q, omega, torque)
            np.testing.assert_allclose(a, rate[4:8], atol=1e-10)
            c, g = model.bias_terms(q, omega)
            expected = generalized_forces(torque - DAMPING * np.diff(omega))
            np.testing.assert_allclose(model.mass_matrix(q) @ a + c + g, expected, atol=1e-10)

    def test_jerk_matches_acceleration_difference_on_each_side(self) -> None:
        x = np.array([[-1.1, -0.4, -1.5, -1.4, 0.3, -1.1, 1.6, 0.2]])
        tau_act = np.array([[3.0, -2.0, 1.0]])
        dx = derivative(x, tau_act, BODY)
        for slope in (tau_act * 10, tau_act * -20):
            actual = jerk(x[:, :4], x[:, 4:], dx[:, 4:], slope, BODY)

            def acceleration(dt: float) -> Array:
                return derivative(x + dx * dt, tau_act + slope * dt, BODY)[:, 4:]

            h = 1e-6
            expected = (acceleration(h) - acceleration(-h)) / (2 * h)
            np.testing.assert_allclose(actual, expected, rtol=1e-7, atol=1e-7)

    def test_unforced_energy_loss(self) -> None:
        run = simulate(
            PullUpModel(BODY),
            BOUNDS.problem.q0,
            [0.8, -1.7, 0.3, 0.9],
            np.linspace(0, 0.3, 51),
            np.zeros(3),
            method="DOP853",
        )
        loss = run.cumulative_dissipation
        assert loss is not None
        energy = run.mechanical_energy
        self.assertTrue(np.all(np.diff(energy) < 0))
        self.assertTrue(np.all(loss >= 0))
        np.testing.assert_array_equal(run.cumulative_work, 0.0)
        np.testing.assert_array_equal(run.tau_net, run.tau_damp)
        np.testing.assert_allclose(energy[0] - energy, loss.sum(axis=1), atol=1e-9)


class DampingReplayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.curve = MomentCurve([0, 0.1, 0.2], [[0, 0, 0], [3, 0, 0], [0, 0, 0]])

    def test_off_grid_endpoint_and_phase_balance(self) -> None:
        end = 0.12345
        p = BOUNDS.problem
        row, run = replay_interval(
            self.curve,
            0.002,
            BOUNDS,
            interval=(0.0, 0.2),
            q0=p.q0,
            omega0=p.omega0,
            completion=lambda _: (end - 0.1, end),
        )
        assert run is not None and "dissipated_J" in row
        self.assertTrue(row["feasible"], row["reason"])
        self.assertGreater(row["dissipated_J"], 1e-3)
        self.assertLess(abs(row["energy_residual_J"]), 1e-6)
        self.assertAlmostEqual(row["torque2"], self.curve.squared_torque(0, end).sum())
        self.assertEqual(run.times[-1], end)
        np.testing.assert_array_equal(run.omega_rel, np.diff(run.omega, axis=1))
        np.testing.assert_array_equal(run.tau_act, self.curve.at(run.times))
        np.testing.assert_array_equal(run.tau_damp, -run.omega_rel * DAMPING)
        np.testing.assert_array_equal(run.tau_net, run.tau_act + run.tau_damp)
        np.testing.assert_array_equal(run.joint_power, run.tau_act * run.omega_rel)
        assert run.cumulative_dissipation is not None
        np.testing.assert_array_equal(run.cumulative_dissipation[-1], row["per_joint_dissipated_J"])
        events = OrderedEvents({"first_top": (end - 0.1, end)})
        self.assertEqual(physical_prefix(PROTOCOL, events, 1, run, row, BOUNDS, self.curve, False), 1)
        phases = phase_rows(run, self.curve, [("a", 0, 0.051), ("b", 0.051, end)])
        self.assertAlmostEqual(sum(float(r["dissipated_J"]) for r in phases), row["dissipated_J"])
        for phase in phases:
            self.assertLess(abs(float(phase["energy_residual_J"])), 1e-6)
            self.assertAlmostEqual(
                float(phase["work_minus_energy_J"]), float(phase["dissipated_J"]), places=6
            )

    def test_shared_tail_preserves_dissipation(self) -> None:
        p = BOUNDS.problem
        model = PullUpModel(BODY)
        first = np.r_[0.0, 0.075, 0.1, 0.135, 0.173]
        second = np.linspace(0, 0.2, 21)
        opts = dict(rtol=2e-11, atol=2e-13, max_step=0.002)
        runs = simulate_pair(model, p.q0, p.omega0, self.curve, first, second, **opts)
        for run in runs:
            separate = simulate(
                model,
                p.q0,
                p.omega0,
                run.times,
                self.curve,
                method="DOP853",
                stop_at_knots=True,
                **opts,
            )
            assert run.cumulative_dissipation is not None
            np.testing.assert_array_equal(run.cumulative_dissipation, separate.cumulative_dissipation)
            np.testing.assert_array_equal(run.cumulative_work, separate.cumulative_work)

    def test_replay_cache_rejects_model_change(self) -> None:
        curve = MomentCurve([0, 3], np.zeros((2, 3)))
        nominal = forward_replay(curve, 0.05, BOUNDS)
        self.assertIsNotNone(nominal.cumulative_dissipation)
        altered = replace(
            BOUNDS, problem=replace(BOUNDS.problem, body=replace(BODY, leg_inertia_kgm2=2.7))
        )
        with self.assertRaisesRegex(ValueError, "cached replay"):
            measure(curve, 1, 0.05, 3.0, motion_bounds=altered, run=nominal)
