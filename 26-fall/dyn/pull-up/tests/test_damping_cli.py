"""Verify fixed-body replay, recorded provenance and energy exports."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from pullup.analysis.compare import compare_runs
from pullup.cli import main
from pullup.model.protocol import DAMPING
from pullup.storage import data


class DampingCLI(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_published_and_source_replay(self) -> None:
        args = ["replay", "--study", "single", "--objective", "work", "--data-only"]
        first, second = self.root / "probe", self.root / "repeat"
        self.assertEqual(main([*args, "--out", str(first)]), 0)
        summary = json.loads((first / "summary.json").read_bytes())
        config = json.loads((first / "config.json").read_bytes())
        body = config["tasks"]["single"]["problem"]["body"]
        self.assertEqual(body["joint_damping_Nms_rad"], list(DAMPING))
        row = summary["studies"]["single_work"]
        self.assertTrue(row["exact_reference"])
        self.assertGreater(row["dissipated_J"], 0)
        self.assertLess(abs(row["energy_residual_J"]), 1e-4)
        with np.load(first / "single/work/pose.npz") as pose:
            passive = -np.diff(pose["w"], axis=1) * DAMPING
            np.testing.assert_allclose(pose["passive_Nm"], passive, atol=1e-15)
            np.testing.assert_allclose(pose["net_Nm"], pose["u"] + passive)
            self.assertAlmostEqual(pose["dissipated_J"][-1].sum(), row["dissipated_J"], places=12)
        self.assertEqual(main([*args, "--source", str(first), "--out", str(second)]), 0)
        self.assertTrue(compare_runs(first, second, ("single",), ("work",), "strict")["passed"])
        body["joint_damping_Nms_rad"][0] *= 2
        data(first / "config.json", config)
        with self.assertRaisesRegex(ValueError, "current task"):
            compare_runs(first, second, ("single",), ("work",), "strict")
