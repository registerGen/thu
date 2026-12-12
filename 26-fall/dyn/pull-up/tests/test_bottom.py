"""A moving bottom requires simultaneous shoulder and elbow margins."""

import unittest

import casadi as ca
import numpy as np

from pullup.experiments.seeds import controlled_descent, expand
from pullup.model import Trajectory
from pullup.model.events import OrderedEvents
from pullup.model.protocol import settings
from pullup.ocp import build_problem, hip_constraints


def scan(
    trunk: float | list[float], leg: float | list[float], *, elbow: float = 0.0, rise: float = 0.0
) -> OrderedEvents:
    protocol, bounds = settings(2)
    body = bounds.problem.body
    t = np.array([0, 0.2, 0.6, 1.0, 1.4, 1.6])
    q = np.zeros((len(t), 4))
    q[:, :2] = 0.25
    q[2:4, :2] = np.arccos(1 - rise / sum(body.lengths[:2])) - np.pi / 2
    q[:, 1] += np.deg2rad(elbow)
    q[:, 2:] = -np.pi / 2
    q[2:4, 2] += np.deg2rad(trunk)
    q[2:4, 3] += np.deg2rad(leg)
    # Hold these angles outside the two central samples too.
    q[:2, 2:] = q[2, 2:]
    q[4:, 2:] = q[3, 2:]
    motion = Trajectory(body, t, q, np.zeros_like(q), np.zeros((len(t), 3)))
    return protocol.measured_events(motion, bottom=bounds.problem.task.bottom)


class TestBottom(unittest.TestCase):
    def test_bottom_is_independent_of_segment_tilt(self) -> None:
        for sign in (-1, 1):
            event = scan(sign * 20, sign * 30)
            self.assertFalse(event.reason)
            start, stop = event.windows["bottom"]
            self.assertEqual(start, stop)
            self.assertEqual(event.windows, scan(0, 0).windows)
        self.assertFalse(scan(12, 25, elbow=5).reason)
        self.assertEqual(scan(0, 0, elbow=5.1).reason, "bottom not reached")
        self.assertEqual(scan(0, 0, rise=0.021).reason, "bottom not reached")

    def test_radau_has_no_segment_alignment_band_at_bottom(self) -> None:
        for reps, guess in [(2, controlled_descent()), (10, expand(controlled_descent()))]:
            protocol, bounds = settings(reps)
            mesh = [2] * len(protocol.layout)
            problem = build_problem("work", guess, 0.05, bounds, protocol, mesh_counts=mesh)
            opt = problem.opt
            lower, upper = (opt.debug.value(v, opt.initial()) for v in (opt.lbg, opt.ubg))
            width = np.deg2rad(4.9)
            rows = np.isclose(lower, -np.pi / 2 - width) & np.isclose(upper, -np.pi / 2 + width)
            self.assertFalse(np.any(rows))
            self.assertEqual(np.count_nonzero(np.isclose(upper, width)), reps - 1)

    def test_hip_entry_uses_last_intersecting_margin(self) -> None:
        t = ca.MX(ca.DM([[0.0, 1.0]]))
        first = hip_constraints.entry_time(t, [t - 0.6, 0.7 - t], ca.MX(1.0))
        self.assertAlmostEqual(float(ca.evalf(first)), 0.6)
