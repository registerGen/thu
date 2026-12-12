"""Independent physical checks and an end-to-end study from one frozen control."""

import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np

from benchmarks.research.archive import freeze, read_snapshot
from benchmarks.research.coverage.candidates import candidates
from benchmarks.research.credibility.checks import refinements
from benchmarks.research.mechanics.energy import balance, integrate
from benchmarks.research.mechanics.motion import event_states
from benchmarks.research.objectives.ranking import compare_objectives, representatives
from benchmarks.research.records import Row
from benchmarks.research.repetition.ascents import event_rows
from benchmarks.research.strategy.motion import bottom_metrics, posture_and_timing, swing_metrics
from pullup.analysis import METRICS, STUDIES
from pullup.analysis.compare import validate_tasks
from pullup.model import (
    Array,
    MomentCurve,
    PullUpModel,
    Trajectory,
    dissipated_power,
    joint_power,
    simulate,
)
from pullup.model.protocol import BOUNDS, settings
from pullup.storage import REFERENCE_ROOT, data, digest, fingerprint, load_references

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "benchmarks/results/research/v2"


def measured_bottom(run: Trajectory) -> Row:
    windows = dict(first_top=(0.2, 0.3), bottom=(0.5, 0.5), second_top=(0.9, 1.0))
    states = event_states(run, 2, windows)
    (bottom,) = bottom_metrics(states, event_rows("2-test", run, states))
    return bottom


class SwingTests(TestCase):
    def test_common_rotation_has_no_swing(self) -> None:
        t = np.array([0.0, 0.25, 1.0])
        q = np.tile(t[:, None], (1, 4)) - np.pi / 2
        run = Trajectory(BOUNDS.problem.body, t, q, np.ones_like(q), np.zeros((3, 3)))
        metrics = posture_and_timing(run)
        self.assertGreater(metrics["peak_tilt_deg"], 50.0)
        self.assertEqual(measured_bottom(run)["swing_deg_s"], 0.0)
        self.assertEqual(swing_metrics(run), dict(peak_swing_deg_s=0.0, rms_swing_deg_s=0.0))

    def test_relative_speed_extremum_between_samples_and_time_weighted_rms(self) -> None:
        # Signed relative rate is -4t(1-t) rad/s. Its peak magnitude is at 0.5 s.
        t = np.array([0.0, 0.25, 1.0])
        q = np.zeros((3, 4))
        omega = np.zeros_like(q)
        q[:, 2] = 2 * t**2 - 4 * t**3 / 3
        omega[:, 2] = 4 * t * (1 - t)
        run = Trajectory(BOUNDS.problem.body, t, q, omega, np.zeros((3, 3)))
        stats = swing_metrics(run)
        self.assertAlmostEqual(stats["peak_swing_deg_s"], np.rad2deg(1.0))
        self.assertAlmostEqual(stats["rms_swing_deg_s"], np.rad2deg(np.sqrt(8 / 15)))
        self.assertAlmostEqual(measured_bottom(run)["swing_deg_s"], np.rad2deg(1.0))


class SegmentTests(TestCase):
    def test_static_support_and_gravity(self) -> None:
        body = BOUNDS.problem.body
        q = np.full((1, 4), -np.pi / 2)
        state = balance(body, q, np.zeros_like(q), np.zeros((1, 3)))
        np.testing.assert_allclose(state.reactions[0, :, 1], np.cumsum(body.masses[::-1])[::-1] * body.g)
        np.testing.assert_allclose(state.reactions[0, :, 0], 0, atol=1e-10)
        np.testing.assert_array_equal(state.power, 0)

    def test_off_center_leg_and_passive_moments(self) -> None:
        body = replace(
            BOUNDS.problem.body,
            leg_com_m=0.28,
            leg_inertia_kgm2=2.7,
        )
        model = PullUpModel(body)
        q = np.array([[-1.6, -1.2, -1.5, -1.9]])
        omega = np.array([[1.3, -0.7, 0.3, 2.1]])
        tau_act = np.array([[11.0, 22.0, -17.0]])
        state = balance(body, q, omega, tau_act)
        self.assertAlmostEqual(state.energy.sum(), model.mechanical_energy(q[0], omega[0]))
        np.testing.assert_array_equal(state.reaction_power[:, 0], 0)

        def joint_positions_at(dt: float) -> Array:
            r_joint = model.joint_positions(q[0] + dt * omega[0])
            return np.stack((r_joint.O, r_joint.A, r_joint.B, r_joint.D))

        dt = 1e-6
        r_dot_joint = (joint_positions_at(dt) - joint_positions_at(-dt)) / (2 * dt)
        np.testing.assert_allclose(
            state.reaction_power, (state.reactions * r_dot_joint).sum(axis=2), atol=1e-6
        )
        np.testing.assert_allclose(
            state.active_proximal + state.active_distal, joint_power(tau_act, omega)
        )
        np.testing.assert_allclose(
            state.passive_proximal + state.passive_distal, -dissipated_power(omega, body)
        )
        self.assertAlmostEqual(
            state.power.sum(), (joint_power(tau_act, omega) - dissipated_power(omega, body)).sum()
        )
        curve = MomentCurve([0, 0.0443, 0.1], [tau_act[0], -tau_act[0], tau_act[0]])
        run = simulate(
            model,
            q[0],
            omega[0],
            np.union1d(np.linspace(0, 0.1, 201), curve.times),
            curve,
            method="DOP853",
            stop_at_knots=True,
        )
        intervals = [("before", 0.0, 0.0567), ("after", 0.0567, 0.1), ("total", 0.0, 0.1)]
        rows, diagnostics = integrate(run, intervals)
        self.assertLess(diagnostics["max_segment_residual_J"], 1e-5)
        for key in rows[-1]:
            if key.endswith("_J"):
                self.assertAlmostEqual(rows[0][key] + rows[1][key], rows[2][key])


class ResearchTests(TestCase):
    def test_snapshot_scope(self) -> None:
        manifest = read_snapshot(SNAPSHOT)
        laws = candidates(manifest)
        self.assertEqual(len(laws), 34)
        self.assertTrue(any(len(c.stages) > 1 for c in laws))
        self.assertTrue(any(s["outcome"] == "reconstructed" for c in laws for s in c.stages))
        self.assertEqual([sum(c.reps == n for c in laws) for n in (1, 2, 10)], [10, 9, 15])
        config = manifest["runs"][0]["config"]
        config["tasks"][config["studies"][0]]["problem"]["task"]["height"] += 0.001
        with self.assertRaisesRegex(ValueError, "current task"):
            validate_tasks(config)

    def test_publication_is_bound_to_snapshot_and_minima(self) -> None:
        manifest = read_snapshot(SNAPSHOT)
        metadata = json.loads((REFERENCE_ROOT / "references.json").read_bytes())
        self.assertEqual(metadata["snapshot_sha256"], manifest["sha256"])
        references = load_references()
        laws = candidates(manifest)
        for study, reps in STUDIES.items():
            pool = [law for law in laws if law.reps == reps]
            for mode, metric in METRICS.items():
                with self.subTest(study=study, mode=mode):
                    selected = references[study][mode]
                    law = min(pool, key=lambda c: (c.stages[0][metric], c.sha))
                    self.assertEqual(selected["sha256"], law.sha)
                    self.assertIn(selected["stage"], law.stages)
                    _, bounds = settings(reps)
                    self.assertEqual(selected["task_sha256"], fingerprint(bounds))

    def test_snapshot_rejects_another_body_even_with_valid_digests(self) -> None:
        manifest = read_snapshot(SNAPSHOT)
        manifest.pop("sha256")
        run = manifest["runs"][0]
        config = run["config"]
        config["tasks"]["single"]["problem"]["body"]["joint_damping_Nms_rad"][0] *= 2
        run["environment"]["config_sha256"] = fingerprint(config)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            data(root / "manifest.json", dict(**manifest, sha256=fingerprint(manifest)))
            with self.assertRaisesRegex(ValueError, "current task"):
                read_snapshot(root)

    def test_disjoint_rankings_ties_and_parent_aliases(self) -> None:
        def score(key: str, work: float, torque: float) -> Row:
            return dict(
                case="1-" + key,
                reps=1,
                verified=True,
                positive_J=work,
                min_positive_J=work - 0.1,
                max_positive_J=work + 0.1,
                squared_Nm2s=torque,
                min_squared_Nm2s=torque,
                max_squared_Nm2s=torque,
                finish_s=2.0,
                terminal_energy_J=0.0,
                peak_swing_deg_s=6.0,
                rms_swing_deg_s=3.0,
            )

        rows = [
            score("b", 4.0, 1.0),
            score("a", 2.0, 3.0),
            score("c", 2.0, 3.0),
            dict(score("x", 1.0, 0.0), verified=False),
        ]
        groups = compare_objectives(rows)
        self.assertEqual(representatives(groups), ["1-a", "1-b"])
        self.assertEqual(groups[0]["conflicts"], 2)
        self.assertEqual(groups[0]["overlap"], 1)
        self.assertEqual(groups[-1]["count"], 0)
        stage = dict(
            reps=1,
            outcome="candidate",
            sha256="b",
            parent_control_sha256="a",
        )
        links = refinements(rows, [stage, stage])
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["delta_positive_J"], 2.0)

    def test_freeze_replay_and_render_without_optimizer(self) -> None:
        with TemporaryDirectory() as temp:
            root = Path(temp)
            run = read_snapshot(SNAPSHOT)["runs"][0]
            stage = next(s for s in run["stages"] if s["stage"] == "single_work/work")
            raw = root / "raw"
            folder = raw / "stages" / stage["stage"]
            folder.mkdir(parents=True)
            for k in ("config", "environment"):
                data(raw / f"{k}.json", run[k])
            data(folder / "stage.json", stage)
            control = stage["sha256"] + ".csv"
            copyfile(SNAPSHOT / "controls" / control, folder / "controls.csv")
            source = root / "snapshot"
            freeze([raw], source)
            with self.assertRaises(FileExistsError):
                freeze([raw], source)
            script = root / "isolated.py"
            script.write_text("""
import sys
for m in ("casadi","pullup.ocp","pullup.solver","pullup.experiments"):
    sys.modules[m]=None
from benchmarks.cli import main
if __name__=="__main__":
    main(["research","analyze","--source","snapshot","--out","study","--jobs","1"])
    for dest in ("first","second"):
        main(["research","report","--source","study","--out",dest])
""")
            subprocess.run(
                [sys.executable, str(script)],
                cwd=root,
                check=True,
                env=dict(os.environ, PYTHONPATH=str(ROOT), MPLCONFIGDIR=str(root / "mpl")),
            )
            study = root / "study"
            scores = json.loads((study / "scores.json").read_bytes())
            self.assertTrue(scores[0]["verified"])
            self.assertAlmostEqual(scores[0]["positive_J"], stage["work_J"])
            self.assertAlmostEqual(scores[0]["squared_Nm2s"], stage["torque2"])
            self.assertAlmostEqual(scores[0]["finish_s"], stage["events"]["first_top"][1])
            self.assertEqual(len(json.loads((study / "grids.json").read_bytes())), 3)
            self.assertFalse((study / "references").exists())
            first = root / "first"
            report = (first / "report.md").read_text()
            self.assertIn("no verified control", report)
            self.assertIn("How well optimized are the motions?", report)
            self.assertIn("No verified pair", report)
            self.assertIn("No alternative controls", report)
            evidence = first / "evidence"
            self.assertEqual(json.loads((evidence / "optimization_pairs.json").read_bytes()), [])
            (endpoint,) = json.loads((evidence / "endpoints.json").read_bytes())
            self.assertEqual(endpoint["dual_residual"], stage["dual_residual"])
            self.assertTrue(endpoint["selected_work"] and endpoint["selected_torque"])
            self.assertEqual(len(list((first / "figures").glob("*.svg"))), 7)
            for path in first.rglob("*"):
                if path.is_file():
                    self.assertEqual(digest(path), digest(root / "second" / path.relative_to(first)))
            from benchmarks.research.evidence import read_evidence

            (study / "scores.json").write_text("[]")
            with self.assertRaisesRegex(ValueError, "Changed evidence"):
                read_evidence(study)
            target = source / "controls" / control
            target.write_bytes(target.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "digest"):
                read_snapshot(source)
