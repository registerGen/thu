"""Exercise a cold solve, independent verification, and export through the CLI."""

import csv
import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from pullup.model.protocol import GRIDS
from pullup.storage import digest, fingerprint


class Smoke(unittest.TestCase):
    def test_cold_single_torque(self) -> None:
        with TemporaryDirectory() as temp:
            root = Path(temp)
            proc = subprocess.run(
                [sys.executable, "-m", "pullup", "smoke", "--data-only", "--out", temp],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads((root / "summary.json").read_text())
            self.assertTrue(report["passed"])
            self.assertEqual(report["stage_count"], 2)
            self.assertFalse((root / "report.md").exists())
            self.assertEqual(
                report["config_sha256"], fingerprint(json.loads((root / "config.json").read_text()))
            )
            row = report["studies"]["single_torque"]
            stage = json.loads((root / row["stage"] / "stage.json").read_text())
            self.assertTrue(row["physical"] and row["mesh_ok"] and row["planned_ok"])
            self.assertEqual(stage["ipopt_options"]["max_iter"], 80)
            self.assertEqual(
                row["converged"], row["status"] in {"Solve_Succeeded", "Solved_To_Acceptable_Level"}
            )
            self.assertLessEqual(row["completion_s"], 3.0)
            case = root / "single/torque"
            self.assertEqual(digest(case / "controls.csv"), stage["sha256"])
            grids = json.loads((case / "measurement.json").read_text())["grids"]
            self.assertEqual(tuple(g["step_s"] for g in grids), GRIDS)
            self.assertTrue(all(g["physical"] for g in grids))
            with (case / "phases.csv").open() as f:
                whole = list(csv.DictReader(f))[-1]
            self.assertEqual(whole["phase"], "whole_motion")
            self.assertAlmostEqual(float(whole["squared_Nm2s"]), row["torque2"])
            self.assertAlmostEqual(float(whole["positive_J"]), row["work_J"])
            with np.load(case / "pose.npz") as pose:
                self.assertAlmostEqual(float(pose["t"][-1]), row["completion_s"])
                self.assertAlmostEqual(float(pose["work"][-1, 0].sum()), row["work_J"])
