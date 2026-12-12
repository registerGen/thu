"""Integration tests across control storage, verification, scoring and comparison."""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from scipy.interpolate import CubicHermiteSpline

from pullup.analysis.compare import angle_errors, compare_case, compare_grids, read_motion
from pullup.analysis.results import measure, summarize
from pullup.storage import (
    REFERENCE_ROOT,
    data,
    digest,
    fingerprint,
    load_references,
    read_control,
    write_control,
)


class Outputs(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.frozen = load_references()["single"]["work"]
        self.path = REFERENCE_ROOT / self.frozen["reference"]

    def test_atomic(self) -> None:
        path = self.tmp / "config.json"
        value = dict(b=np.array([1.0, 2.0]), a=0)
        data(path, value)
        with self.assertRaises(ValueError):
            data(path, dict(a=float("nan")))
        self.assertEqual(fingerprint(json.loads(path.read_text())), fingerprint(value))
        self.assertEqual(fingerprint(value), fingerprint(dict(a=0, b=[1.0, 2.0])))

    def test_multi_rep_measurements_require_the_current_rule(self) -> None:
        record = dict(physical=True, repetitions=2)
        for extra in ({}, {"task_sha256": "wrong"}):
            data(self.tmp / "measurement.json", record | extra)
            with self.assertRaisesRegex(ValueError, "physical task"):
                read_motion(self.tmp, 2)

    def test_external_manifest_cannot_supply_its_own_checksum(self) -> None:
        raw = b'{"studies": {}}'
        (self.tmp / "references.json").write_bytes(raw)
        (self.tmp / "references.sha256").write_text(digest(self.tmp / "references.json"))
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            load_references(self.tmp)

    def test_roundtrip(self) -> None:
        curve, key = read_control(self.path)
        self.assertEqual(key, write_control(self.tmp / "controls.csv", curve))
        self.assertEqual(key, self.frozen["sha256"])
        bad = self.tmp / "bad.csv"
        bad.write_text("time,a,b,c\n0,0,0,0\n1,1,1,1\n")
        with self.assertRaises(ValueError):
            read_control(bad)

    def test_cubic_interior_extrema(self) -> None:
        t = [0.0, 1.0]
        y = np.zeros((2, 4))
        d = np.ones_like(y)
        d[1] *= -1.0
        a = CubicHermiteSpline(t, y, y)
        b = CubicHermiteSpline(t, y, d)
        np.testing.assert_allclose(angle_errors(a, b), np.rad2deg(0.25))

    def test_strict_grid_comparison(self) -> None:
        old = self.frozen["grids"]
        new = deepcopy(old)
        work = new[1]["work_J"]
        assert work is not None
        new[1]["work_J"] = work * 1.002
        start, end = new[2]["events"]["first_top"]
        new[2]["events"]["first_top"] = (start + 0.003, end)
        self.assertEqual([True, False, False], [r["passed"] for r in compare_grids(old, new, 1)])
        with self.assertRaises(ValueError):
            compare_grids(old, old[:-1], 1)
        new[0]["torque2"] = float("nan")
        with self.assertRaises(ValueError):
            compare_grids(old, new, 1)

    def test_single_replay_and_comparison(self) -> None:
        row = measure(self.path, 1, self.tmp, expected_hash=self.frozen["sha256"])
        self.assertTrue(summarize(row, self.frozen)["passed"])
        result = compare_case(self.tmp, self.tmp, 1, "work")
        self.assertTrue(result["strict"] and result["quality"])
        with np.load(self.tmp / "pose.npz") as p:
            self.assertAlmostEqual(p["work"][-1, 0].sum(), row["grids"][-1]["work_J"])
            self.assertEqual(p["q"].shape, (len(p["t"]), 4))
        (self.tmp / "controls.csv").write_text("changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            compare_case(self.tmp, self.tmp, 1, "work")


if __name__ == "__main__":
    unittest.main()
