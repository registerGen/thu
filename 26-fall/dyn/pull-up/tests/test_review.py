"""Boundary counterexamples from the mechanics review of commit 80a5fb4."""

import unittest

import numpy as np

from benchmarks.research.mechanics.motion import event_states, motion_diagnostics
from pullup.experiments.seeds import single_start
from pullup.model import MomentCurve, Trajectory
from pullup.model.protocol import BODY, top_name
from pullup.verification.timing import reversal_timing


def onset(duration: float, middle: float) -> float | None:
    t = np.array([0, 0.01, 0.025, 0.04, 0.055, 0.01 + duration, 0.08, 0.2])
    q = np.zeros((len(t), 4))
    q[:, 3] = np.deg2rad([0, 5, 6, middle, 6, 5, 0, 0])
    trial = Trajectory(BODY, t, q, np.zeros_like(q), np.zeros((len(t), 3)))
    return reversal_timing(trial)["hip_5deg_s"]


class MechanicsReview(unittest.TestCase):
    def test_closed_threshold_and_duration(self) -> None:
        self.assertEqual(onset(0.060, 5.0), 0.01)
        self.assertEqual(onset(0.050, 5.0), 0.01)
        self.assertIsNone(onset(0.0499, 5.0))
        self.assertIsNone(onset(0.060, 4.99))

    def test_same_guess_for_different_preparations(self) -> None:
        for a, b in zip(single_start("original"), single_start("unrestricted_reversal"), strict=True):
            np.testing.assert_array_equal(a, b)

    def test_hanging_reaction_and_smoothing_bias(self) -> None:
        times = np.array([0.0, 0.1])
        q = np.full((2, 4), -np.pi / 2)
        tau_act = np.zeros((2, 3))
        trial = Trajectory(
            BODY, times, q, np.zeros_like(q), tau_act, MomentCurve(times, tau_act), np.zeros((2, 2, 3))
        )
        # Synthetic interval for testing diagnostics alone, with no hold validation.
        states = event_states(trial, 1, {top_name(1): (0.0, 0.1)})
        result = motion_diagnostics(trial, states)
        self.assertAlmostEqual(result["sampled"]["peak_reaction_N"], sum(BODY.masses) * BODY.g)
        self.assertAlmostEqual(result["net_J"], 0.0)
        self.assertAlmostEqual(result["smooth_work_surplus_J"]["4.0"], 0.6)
