"""Tie the browser presets to the course report and independent forward replay."""

import json
import shutil
import subprocess
import unittest
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from benchmarks.research.archive import read_snapshot
from benchmarks.research.coverage.candidates import candidates
from benchmarks.research.credibility.checks import check_aliases
from demo.build import build
from pullup.storage import read_control
from pullup.verification import verify

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "benchmarks/results/research/v3"
# The report's single-repetition selections (StudyResiduals), resolved to
# their full frozen control identities. In particular, 2618ab96 is v2 only
# as a winner.
WINNERS = {
    "work": "0648202dbd283cf1877d25f054d893f2c20fe3a6477acf94cebfd6a224c16d36",
    "torque": "0d4f1616cfe4447fcfde2263b44266a11bac1ff01a94a9c7bc88da43a6e1a3d2",
}


class DemoTest(unittest.TestCase):
    def test_report_presets_and_independent_replay(self) -> None:
        snapshot = read_snapshot(SOURCE)
        laws = {law.sha: law for law in candidates(snapshot) if law.reps == 1}
        with TemporaryDirectory() as temp:
            out = Path(temp)
            build(out)
            path = out / "data.json"
            model = json.loads(path.read_text())
            self.assertEqual(model["archive_version"], "v3")
            self.assertEqual(model["snapshot_sha256"], snapshot["sha256"])
            self.assertEqual(set(model["presets"]), set(WINNERS))
            python_scores = {}
            for mode, sha in WINNERS.items():
                with self.subTest(mode=mode):
                    preset = model["presets"][mode]
                    self.assertEqual(preset["sha256"], sha)
                    curve, digest = read_control(SOURCE / "controls" / f"{sha}.csv")
                    self.assertEqual(digest, sha)
                    np.testing.assert_array_equal(preset["times"], curve.times)
                    np.testing.assert_array_equal(preset["nodes"], curve.nodes)
                    stage = laws[sha].stages[0]
                    self.assertEqual(preset["work"], stage["work_J"])
                    self.assertEqual(preset["burden"], stage["torque2"])
                    self.assertEqual(preset["finish"], stage["events"]["first_top"][1])

                    audit, _ = verify(curve, 1)
                    self.assertTrue(audit.verified, audit.reason)
                    grid = audit.grids[-1]
                    check_aliases(laws[sha].key, laws[sha].stages, asdict(grid))
                    python_scores[mode] = {
                        "work": grid.measured["work_J"],
                        "burden": grid.measured["torque2"],
                        "finish": grid.measured["completion_s"],
                    }

            # The browser uses a separate integrator. Compare directly to the
            # independently measured Python scores when Node is installed.
            if shutil.which("node"):
                output = subprocess.check_output(
                    [
                        "node",
                        "--input-type=module",
                        "-e",
                        """
import {readFileSync} from 'node:fs';
import {simulate} from './demo/sim.mjs';
const model = JSON.parse(readFileSync(process.argv[1], 'utf8'));
const neutral = [100, 100, 100];
const scores = {};
for (const mode of Object.keys(model.presets)) {
  const {work, burden, finish} = simulate(model, mode, neutral, neutral);
  scores[mode] = {work, burden, finish};
}
console.log(JSON.stringify(scores));
""",
                        str(path),
                    ],
                    cwd=ROOT,
                    text=True,
                )
                browser = json.loads(output)
                for mode, score in python_scores.items():
                    with self.subTest(browser=mode):
                        self.assertIsNotNone(browser[mode]["finish"])
                        self.assertLessEqual(abs(browser[mode]["finish"] - score["finish"]), 0.002)
                        for key in ("work", "burden"):
                            self.assertLessEqual(abs(browser[mode][key] / score[key] - 1), 0.005)
