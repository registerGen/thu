"""Regression checks for the self-contained course manuscript."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np

from benchmarks.cli import main
from benchmarks.research.archive import read_snapshot
from benchmarks.research.coverage.candidates import candidates
from benchmarks.research.latex import BEGIN, END, generate, replace_data
from benchmarks.research.mechanics.manuscript import joint_budget
from benchmarks.research.mechanics.motion import centre_of_mass
from benchmarks.research.objectives.manuscript import ordered_pairs
from benchmarks.research.objectives.matched import planned_trials
from benchmarks.research.optimization.bounds import single_work_bound
from benchmarks.research.optimization.manuscript import single_work_comparison
from benchmarks.research.pgfplots import plot, poses, trace
from benchmarks.research.strategy.manuscript import double_motion, entry_geometry
from benchmarks.research.tex import ARCHIVE, rows, scientific
from pullup.model import PullUpModel, dissipated_power
from pullup.model.protocol import BODY, GRIDS, settings

TEMPLATE = "作者\n" + BEGIN + "\n" + END + "\n" + r"\begin{document}正文"


class LatexTests(TestCase):
    def test_single_work_bound_matches_relaxed_crossing_geometries(self) -> None:
        bound = single_work_bound()
        protocol, limits = settings(1)
        model = PullUpModel(BODY)
        q0 = np.array(limits.problem.q0)
        l1, l2 = BODY.lengths[:2]
        # Relax elbow flexion to isolate the height term with a vertical forearm.
        q = q0.copy()
        q[1] = np.arcsin(l1 / l2)
        self.assertAlmostEqual(model.joint_positions(q).B[1], 0.0)
        rise = model.mechanical_energy(q, np.zeros(4)) - model.mechanical_energy(q0, np.zeros(4))
        self.assertAlmostEqual(bound.potential_J, rise)

        # Check the relaxed loss term with constant rates and both tilt limits active.
        q[0] = q0[0] + np.deg2rad(limits.forearm)
        q[1] = bound.upper_arm_min_rad
        q[2:] = q0[2:] + limits.problem.trunk_lean_max
        self.assertAlmostEqual(model.joint_positions(q).B[1], 0.0)
        duration = protocol.first_deadline - protocol.hold
        loss = duration * dissipated_power((q - q0) / duration, BODY).sum()
        self.assertAlmostEqual(bound.dissipation_J, loss)
        score = dict(reps=1, verified=True, positive_J=1.05 * (rise + loss))
        self.assertEqual(single_work_comparison(score)["SingleRelativeGap"], "5.00")
        with self.assertRaisesRegex(ValueError, "work bound"):
            single_work_comparison(dict(score, positive_J=rise))

    def test_siunitx_measurements_preserve_signs_and_identifiers(self) -> None:
        cells = rows([["5e920833", "2/2", "+2.30", "-0.40", scientific(0.000408)]])
        self.assertEqual(cells, r"5e920833 & 2/2 & \num{+2.30} & \num{-0.40} & \num{4.08e-04} \\")
        drawing = poses(BODY, [("W", [(1.2, np.zeros(4))])])
        self.assertIn(r"\qty{1.20}{\second}", drawing)

    def test_mass_centre_matches_weighted_midpoints_and_sixth_ascent(self) -> None:
        model = PullUpModel(BODY)
        q = np.array([[-np.pi / 2] * 4, [-1.78, -1.71, -1.92, -2.60]])
        expected = []
        for pose in q:
            o, a, b, c, d, e = model.joint_positions(pose)
            centres = np.stack((o + a, a + b, c + d, d + e)) / 2
            expected.append(np.average(centres, weights=BODY.masses, axis=0))
        np.testing.assert_allclose(centre_of_mass(q, BODY), expected, atol=1e-13)
        rise = expected[1][1] - expected[0][1]
        sixth = dict(case="work", rep=6, entry_rise_m=rise, start_U_J=-rise * BODY.g * sum(BODY.masses))
        states = [
            dict(rep=i, event=name, q=q[int(i == 6)].tolist())
            for i in range(1, 11)
            for name in ("entry", "hold_start", "hold_end")
        ]
        with TemporaryDirectory() as temp:
            source = Path(temp)
            name = "replays/work/mechanics.json"
            path = source / name
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(dict(states=states)))
            with self.assertRaisesRegex(ValueError, "Unindexed"):
                entry_geometry(source, {"files": []}, "work", sixth)
            index = {"files": [name]}
            drawing = entry_geometry(source, index, "work", sixth)
            self.assertEqual(drawing["ComRise"], f"{100 * rise:.1f}")
            self.assertIn(
                r"\coordinate (G) at (" + f"{expected[1][0]:.7f},{expected[1][1]:.7f});",
                drawing["EntryPoses"],
            )
            with self.assertRaisesRegex(ValueError, "ledger"):
                entry_geometry(source, index, "work", dict(sixth, start_U_J=0))
            path.write_text(json.dumps(dict(states=states[1:])))
            with self.assertRaisesRegex(ValueError, "unordered"):
                entry_geometry(source, index, "work", sixth)

    def test_posture_spline_agrees_with_events_and_never_extrapolates(self) -> None:
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            q = np.arange(8.0).reshape(2, 4)
            np.savez(folder / f"grid-{len(GRIDS) - 1}.npz", t=[0.0, 1.0], q=q, w=np.zeros_like(q))
            mid = dict(t=0.5, q=q.mean(axis=0))
            pose = double_motion(folder, [mid])
            np.testing.assert_allclose(pose(0.5), mid["q"])
            self.assertTrue(np.isnan(pose(1.1)).all())
            with self.assertRaisesRegex(ValueError, "disagree"):
                double_motion(folder, [dict(t=0.5, q=q[0])])

    def test_joint_budget_reverses_negative_work_only_and_excludes_subphases(self) -> None:
        pair = dict(
            pair="example", delta_squared_Nm2s=6000, delta_positive_J=6, absorption_J=-6, loss_J=6
        )
        changes = [
            dict(
                pair="example",
                phase="whole_motion",
                joint=name,
                delta_squared_Nm2s=i * 1000,
                delta_positive_J=i,
                delta_negative_J=i,
                delta_dissipated_J=i,
            )
            for i, name in enumerate(("hip", "elbow", "shoulder"), 1)
        ]
        rows = joint_budget([*changes, dict(changes[0], phase="descent_1")], pair)
        self.assertEqual(
            rows.splitlines()[0], r"肘 & \num{+2.00} & \num{+2.00} & \num{-2.00} & \num{+2.00} \\"
        )
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            joint_budget(changes[:-1], pair)
        with self.assertRaisesRegex(ValueError, "whole-motion"):
            joint_budget(changes, dict(pair, absorption_J=6))

    def test_snapshot_and_pair_coverage(self) -> None:
        archive = read_snapshot(ARCHIVE)
        old = read_snapshot(ARCHIVE.with_name("v2"))
        self.assertEqual(archive["included_sha256"], old["sha256"])
        self.assertEqual(archive["runs"][1:], old["runs"])
        laws = candidates(archive)
        self.assertEqual(len(laws), 58)
        tables = planned_trials(ARCHIVE, archive, [dict(case=c.key, verified=True) for c in laws])
        self.assertEqual(len(tables["trials"]), 24)
        self.assertEqual(len(tables["iterations"]), 14024)
        tables["decomposition"] = list(reversed(tables["matched_pairs"]))
        rows = ordered_pairs(tables)
        self.assertEqual(len(rows), 12)
        self.assertEqual([r["reps"] for r in rows], [1] * 4 + [2] * 4 + [10] * 4)
        tables["matched_pairs"][0]["complete"] = False
        with self.assertRaisesRegex(ValueError, "complete"):
            ordered_pairs(tables)

    def test_thinning_keeps_extrema_knots_and_endpoints(self) -> None:
        t = np.arange(7, dtype=float)
        y = np.array([2.0, 1.0, 9.0, 4.0, 3.0, -5.0, 2.0])
        code = trace("line", t, y, np.array([3.0]), bins=1)
        self.assertIn("(0,2) (2,9) (3,4) (5,-5) (6,2)", code)
        with self.assertRaisesRegex(ValueError, "Missing knot"):
            trace("line", t, y, np.array([2.5]))
        with self.assertRaisesRegex(ValueError, "Nonfinite"):
            plot("line", [(1.0, np.nan)])

    def test_template_preserves_prose_and_refuses_ambiguous_markers(self) -> None:
        blocks = dict(Angle="1.00", Time="3.40")
        a = replace_data(TEMPLATE, blocks)
        self.assertEqual(replace_data(a, dict(reversed(blocks.items()))), a)
        self.assertTrue(a.startswith("作者\n"))
        self.assertTrue(a.endswith(r"\begin{document}正文"))
        for bad in (TEMPLATE + END, TEMPLATE.replace(BEGIN, ""), END + BEGIN):
            with self.assertRaises(ValueError):
                replace_data(bad, blocks)

    def test_check_detects_stale_or_unverified_inputs(self) -> None:
        with TemporaryDirectory() as temp:
            root = Path(temp)
            template = root / "course.tex"
            out = root / "out.tex"
            template.write_text(TEMPLATE)
            (root / "index.json").write_text(json.dumps({"sha256": "invalid"}))
            with self.assertRaisesRegex(ValueError, "index"):
                generate(root, template, out)
            self.assertFalse(out.exists())
            args = ["research", "latex", "--source", temp, "--template", str(template)]
            mod = "benchmarks.research.latex."
            index = dict(snapshot_sha256="sample")
            with (
                patch(mod + "read_snapshot", return_value=dict(sha256="sample")),
                patch(mod + "read_evidence", return_value=(index, {})),
                patch(mod + "manuscript_blocks", return_value={"Counts": "58"}),
            ):
                with self.assertRaisesRegex(ValueError, "Stale"):
                    main([*args, "--check"])
                self.assertEqual(main([*args, "--out", str(out)]), 0)
                self.assertEqual(template.read_text(), TEMPLATE)
                generate(root, out, None)
                with self.assertRaisesRegex(ValueError, "separate"):
                    generate(root, out, out)
