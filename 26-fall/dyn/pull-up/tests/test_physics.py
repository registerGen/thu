"""Physical invariants and exact objective checks, independent of the optimizer."""

import unittest

import numpy as np
from scipy.interpolate import CubicHermiteSpline, PPoly

from pullup.model import (
    MomentCurve,
    PullUpModel,
    Trajectory,
    anatomical_angles,
    derivative,
    generalized_forces,
    joint_power,
    simulate,
)
from pullup.model.events import OrderedEvents, Threshold, Window
from pullup.model.metrics import phase_rows
from pullup.model.protocol import BODY, BOUNDS, RepProtocol, settings
from pullup.verification import (
    actuator_extrema,
    first_hold,
    forward_replay,
    horizon_curve,
    measure,
    verify,
)
from pullup.verification.hip_windows import measure_windows


class MechanicsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.model = PullUpModel(BODY)

    def test_rod_lengths_offset_and_potential(self) -> None:
        q = np.array([-1.3, -0.4, -1.1, -1.6])
        o, a, b, c, d, e = self.model.joint_positions(q)
        rods = np.array([a - o, b - a, d - c, e - d])
        np.testing.assert_allclose(np.linalg.norm(rods, axis=1), [0.287, 0.318, 0.773, 0.843])
        np.testing.assert_allclose(b - c, 0.314 * rods[2] / 0.773)
        self.assertAlmostEqual(sum(BODY.masses), 62.0)
        centers = np.array([o + a, a + b, c + d, d + e]) / 2
        potential = 9.81 * np.dot(BODY.masses, centers[:, 1])
        self.assertAlmostEqual(self.model.mechanical_energy(q, np.zeros(4)), potential)

    def test_generalized_force_virtual_power_and_hip_sign(self) -> None:
        tau_act = np.array([1.0, 3.0, 7.0])
        omega = np.array([1.0, 5.0, 2.0, 3.0])
        force = generalized_forces(tau_act)
        np.testing.assert_array_equal(force, [-1.0, -2.0, -4.0, 7.0])
        self.assertEqual(force.sum(), 0.0)
        power = joint_power(tau_act, omega)
        np.testing.assert_array_equal(power, [4.0, -9.0, 7.0])
        self.assertEqual(force @ omega, power.sum())
        self.assertAlmostEqual(power[2], -tau_act[2] * anatomical_angles(omega)[2])
        # Adjacent joints with opposite signs cannot cancel each other's positive work.
        x = np.r_[np.zeros(4), omega]
        state = np.r_[x, np.zeros(9)][None, :]
        rates = derivative(state, tau_act[None, :], BODY)[0]
        np.testing.assert_array_equal(rates[8:14], [4.0, 0.0, 7.0, 0.0, -9.0, 0.0])
        self.assertEqual(derivative(state[:, :9], tau_act[None, :], BODY)[0, 8], 11.0)

    def test_dynamic_residual_mass_definiteness_and_scalar_batch_parity(self) -> None:
        rng = np.random.default_rng(123)
        x = rng.uniform(-2, 2, (64, 8))
        tau_act = rng.uniform(-100, 100, (64, 3))
        dx = derivative(x, tau_act, BODY)
        np.testing.assert_array_equal(dx[:, :4], x[:, 4:])
        for state, torque, rate in zip(x, tau_act, dx, strict=True):
            q, omega = state[:4], state[4:]
            mass = self.model.mass_matrix(q)
            np.testing.assert_allclose(mass, mass.T, atol=1e-14)
            self.assertGreater(np.linalg.eigvalsh(mass).min(), 0.0)
            c, g = self.model.bias_terms(q, omega)
            a = self.model.angular_acceleration(q, omega, torque)
            np.testing.assert_allclose(
                mass @ a + c + g,
                generalized_forces(torque - np.diff(omega) * BODY.joint_damping_Nms_rad),
                atol=1e-10,
            )
            np.testing.assert_allclose(a, rate[4:], atol=1e-10)

    def test_hang_equilibrium_and_simulated_energy_balance(self) -> None:
        q = np.full(4, -np.pi / 2)
        omega = np.zeros(4)
        np.testing.assert_allclose(
            self.model.angular_acceleration(q, omega, np.zeros(3)), 0.0, atol=1e-12
        )
        law = MomentCurve([0.0, 0.027, 0.051, 0.10], [[0, 0, 0], [2, 4, -1], [-2, 1, 3], [0, 0, 0]])
        run = simulate(
            self.model,
            q,
            omega,
            np.linspace(0.0, 0.10, 11),
            law,
            method="DOP853",
            rtol=2e-11,
            atol=2e-13,
            max_step=0.002,
            stop_at_knots=True,
        )
        assert run.cumulative_work is not None
        energy = run.mechanical_energy
        assert run.cumulative_dissipation is not None
        np.testing.assert_allclose(
            run.cumulative_work.sum(axis=(1, 2)),
            energy - energy[0] + run.cumulative_dissipation.sum(axis=1),
            atol=1e-9,
        )
        self.assertAlmostEqual(run.shoulder_height[0], -0.605)


class MetricTests(unittest.TestCase):
    def test_interpolation_and_exact_squared_torque_truncated_on_both_sides(self) -> None:
        # For tau_act=(t, -2t, 1), the integral over [.5, 1.5] is (13/12, 13/3, 1).
        curve = MomentCurve([0.0, 1.0, 2.0], [[0, 0, 1], [1, -2, 1], [2, -4, 1]])
        np.testing.assert_allclose(curve.squared_torque(0.5, 1.5), [13 / 12, 13 / 3, 1])
        self.assertEqual(curve.squared_torque(0.5, 0.5).sum(), 0.0)
        with self.assertRaises(ValueError):
            curve.squared_torque(2.0, 1.0)

    def test_fast_segment_control_matches_original_interpolation_at_knots(self) -> None:
        rng = np.random.default_rng(42)
        curve = MomentCurve([0.0, 0.1, 0.101, 0.4], rng.normal(size=(4, 3)))
        for a, b in zip(curve.times[:-1], curve.times[1:], strict=True):
            segment = curve.segment(a, b)
            times = np.linspace(a, b, 19)
            values = np.stack([segment(t, np.zeros(4), np.zeros(4)) for t in times])
            np.testing.assert_array_equal(values, curve.at(times))
        with self.assertRaises(ValueError):
            curve.segment(0.0, 0.3)

    def test_descent_counts_and_phase_totals_match_measured_prefix(self) -> None:
        # Analytic trajectory with positive and negative linear power at once.
        t = np.array([0.0, 1.0, 2.0])
        omega = np.tile([0.0, 1.0, 0.0, 0.0], (3, 1))
        q = t[:, None] * omega
        tau_act = np.column_stack((t, t, 0 * t))
        curve = MomentCurve(t, tau_act)
        work = np.zeros((3, 2, 3))
        work[:, 0, 0] = t**2 / 2
        work[:, 1, 1] = -(t**2) / 2
        loss = t[:, None] * np.diff(omega) ** 2 * BODY.joint_damping_Nms_rad
        motion = Trajectory(BODY, t, q, omega, tau_act, curve, work, loss)
        protocol, _ = settings(2)
        events = dict(first_top=(0.3, 0.4), bottom=(0.8, 0.8), second_top=(1.4, 1.5))
        rows = phase_rows(motion, curve, protocol.measured_phases(events))
        self.assertEqual(len(rows), 4)
        self.assertAlmostEqual(float(rows[1]["positive_J"]), (0.8**2 - 0.4**2) / 2)
        for key, total in [
            ("positive_J", 1.125),
            ("negative_J", -1.125),
            ("net_J", 0.0),
            ("absolute_J", 2.25),
            ("squared_Nm2s", 2.25),
        ]:
            self.assertAlmostEqual(float(rows[-1][key]), total)
            self.assertAlmostEqual(sum(float(row[key]) for row in rows[:-1]), total)


class PhysicalAcceptanceTests(unittest.TestCase):
    def test_top_strict_at_end_and_interior_tangent_breaks_hold(self) -> None:
        h = PPoly([[-1.0], [0.1]], [0.0, 0.1])
        self.assertIsNone(Window("hold", (Threshold(h, strict=True),), 0.1).first(0.0, 0.1))
        # h = (t - .0625)^2. An isolated zero restarts a strict hold.
        h = PPoly([[1.0], [-0.125], [0.0625**2]], [0.0, 0.25])
        window = Window("hold", (Threshold(h, strict=True),), 0.1)
        self.assertEqual(window.first(0.0, 0.25), (0.0625, 0.1625))
        self.assertEqual(
            first_hold(
                h.x, np.asarray(h(h.x), dtype=float), np.asarray(h(h.x, 1), dtype=float), 0.1, 0.25
            ),
            (0.0625, 0.1625),
        )

    def test_simultaneous_bottom_and_relative_deadlines(self) -> None:
        t = np.arange(5.0, 10.0)
        h = np.array([-1.0, 1.0, -1.0, 1.0, -1.0])
        top = Threshold(PPoly(np.stack([np.diff(h), h[:-1]]), t), strict=True)
        bottom = tuple(Threshold(PPoly(np.stack([-np.diff(h), -h[:-1] - v]), t)) for v in (0.6, 0.8))
        protocol = RepProtocol(2, 0.6, 2.0, 0.1)
        events = protocol.scan(top, bottom, 5.0, 9.0)
        self.assertEqual(events.reason, "")
        np.testing.assert_allclose(list(events.windows.values()), [[5.5, 5.6], [6.9, 6.9], [7.5, 7.6]])
        late = OrderedEvents({**events.windows, "second_top": (7.501, 7.601)})
        self.assertIn("previous hold", protocol.check_deadlines(late, begin=5.0).reason)

    def test_slew_checked_on_saved_tail_and_incomplete_grids_rejected(self) -> None:
        curve = horizon_curve(
            np.array([0.0, 2.9]), np.array([[0.0, 0.0, 0.0], [120.0, 0.0, 0.0]]), BOUNDS
        )
        self.assertEqual(curve.times[-1], 3.0)
        self.assertAlmostEqual(curve.nodes[-1, 0], 60.0)
        self.assertAlmostEqual(actuator_extrema(curve, 3.0, BOUNDS)["elbow_slew"]["minimum"], -600.0)
        with self.assertRaises(ValueError):
            verify(curve, 2)
        with self.assertRaises(ValueError):
            verify(curve, 1, steps=(0.001, 0.002))

    def test_replay_reuse_preserves_screen_and_rejects_stale_data(self) -> None:
        law = MomentCurve([0.0, 3.0], np.zeros((2, 3)))
        run = forward_replay(law, 0.05, BOUNDS)
        cached, _ = measure(law, 1, 0.05, 3.0, run=run)
        fresh, _ = measure(law, 1, 0.05, 3.0)
        self.assertEqual(cached, fresh)
        self.assertEqual(cached.reason, "first_top not reached")
        for curve, dt in ((law, 0.01), (MomentCurve([0.0, 3.0], np.ones((2, 3))), 0.05)):
            with self.assertRaises(ValueError):
                measure(curve, 1, dt, 3.0, run=run)

    def test_hip_measurement_captures_interior_extremum(self) -> None:
        hip = CubicHermiteSpline([0.0, 0.2], [-8.0, -8.0], [-42.0, 42.0])
        height = CubicHermiteSpline([0.0, 0.2], [-1.0, 1.0], [0.0, 0.0])
        (row,) = measure_windows(height, hip, {"first_top": (0.1, 0.2)})
        self.assertAlmostEqual(row["minimum_peak_s"], 0.1)
        self.assertAlmostEqual(row["minimum_peak_deg"], 2.1)
        self.assertAlmostEqual(row["minimum_end_s"], 0.2)

    def test_protocol_constants_and_mesh_across_studies(self) -> None:
        for n in (1, 2, 10):
            protocol, bounds = settings(n)
            self.assertEqual(bounds.problem.body, BODY)
            np.testing.assert_allclose(bounds.angles_deg, [[0, 145], [15, 180], [-18, 45], [-25, 25]])
            self.assertEqual(bounds.problem.horizon, 3 * n)
            ds = np.array([0.1 if kind == "hold" else 1.0 for kind in protocol.layout])
            counts = protocol.mesh(ds, 0.05)
            knots = np.r_[
                0.0,
                np.concatenate(
                    [
                        sum(ds[:i]) + np.linspace(0.0, d, k + 1)[1:]
                        for i, (d, k) in enumerate(zip(ds, counts, strict=True))
                    ]
                ),
            ]
            self.assertTrue(protocol.planned_clocks_fit(ds))
            self.assertTrue(protocol.assess_mesh(knots, ds, counts, 0.05)[0])
            ds[-2] = 3.0
            self.assertFalse(protocol.planned_clocks_fit(ds))
