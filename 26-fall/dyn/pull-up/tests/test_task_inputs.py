"""Exercise the published laws independently of the optimizer."""

import unittest
from dataclasses import replace

import numpy as np

from pullup.experiments.seeds import screen_single
from pullup.model import MomentCurve
from pullup.model.protocol import BOUNDS, GRIDS, settings
from pullup.storage import REFERENCE_ROOT, load_references, read_control
from pullup.verification import verify


class TestInputs(unittest.TestCase):
    def test_height_and_launch(self) -> None:
        curve, _ = read_control(REFERENCE_ROOT / "single/work/controls.csv")
        impossible = replace(
            BOUNDS, problem=replace(BOUNDS.problem, task=replace(BOUNDS.problem.task, height=0.700))
        )
        self.assertFalse(verify(curve, 1, motion_bounds=impossible, steps=GRIDS[:1])[0].verified)
        nodes = curve.nodes.copy()
        nodes[0] = (0.001, -0.002, 0.001)
        law = MomentCurve(curve.times, nodes)
        for height, expected in [(0.700, False), (0.0001, True)]:
            bounds = replace(
                BOUNDS,
                problem=replace(BOUNDS.problem, task=replace(BOUNDS.problem.task, height=height)),
                initial_tau_act=tuple(nodes[0]),
            )
            check, _, _ = screen_single(law, bounds)
            audit, _ = verify(law, 1, motion_bounds=bounds)
            self.assertEqual(check["verified"], expected, check["reason"])
            self.assertEqual(audit.verified, expected, audit.reason)
            if expected:
                self.assertAlmostEqual(
                    audit.grids[-1].events.windows["first_top"][1], check["completion_s"], places=6
                )
        bad, _ = verify(law, 1, steps=GRIDS[:1])
        self.assertFalse(bad.verified)
        self.assertIn("initial torque", bad.reason)
        self.assertFalse(screen_single(law)[0]["verified"])

    def test_horizon_does_not_redistribute_deadlines(self) -> None:
        protocol, bounds = settings(2)
        self.assertEqual((protocol.limit(1), protocol.limit(2)), (3.0, 3.0))
        curve, _ = read_control(REFERENCE_ROOT / "double/work/controls.csv")
        for horizon in (bounds.problem.horizon, 5.5):
            times = np.r_[curve.times[curve.times < horizon], horizon]
            short = MomentCurve(times, curve.at(times))
            actual = replace(bounds, problem=replace(bounds.problem, horizon=horizon))
            audit, _ = verify(short, 2, motion_bounds=actual, steps=(0.001,))
            self.assertTrue(audit.verified, audit.reason)
            grid = audit.grids[0]
            self.assertEqual(grid.physical_prefix_reps, 2)
            self.assertAlmostEqual(grid.events.windows["first_top"][1], 2.996290, places=5)
            self.assertAlmostEqual(grid.events.windows["second_top"][1], 5.322825, places=5)

    def test_published_replays(self) -> None:
        references = load_references()
        for study, reps in (("single", 1), ("double", 2), ("ten", 10)):
            for objective in ("work", "torque"):
                with self.subTest(study=study, objective=objective):
                    saved = references[study][objective]
                    curve, identity = read_control(REFERENCE_ROOT / saved["reference"])
                    self.assertEqual(saved["sha256"], identity)
                    audit, _ = verify(curve, reps)
                    self.assertTrue(audit.verified, audit.reason)
                    for grid, old in zip(audit.grids, saved["grids"], strict=True):
                        self.assertEqual(grid.events.windows.keys(), old["events"].keys())
                        for key, times in old["events"].items():
                            np.testing.assert_allclose(
                                grid.events.windows[key], times, rtol=0, atol=1e-7
                            )
                        assert "work_J" in grid.measured
                        for name in ("work_J", "torque2"):
                            expected = old[name]
                            assert expected is not None
                            np.testing.assert_allclose(grid.measured[name], expected, rtol=1e-7)
