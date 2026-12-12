"""Regression checks for the course report's numerical and physical diagnostics."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from benchmarks.research.archive import read_snapshot
from benchmarks.research.coverage.screening import expanded_rankings, mesh_exclusions
from benchmarks.research.optimization.manuscript import settings_table
from benchmarks.research.optimization.trials import trial_changes
from benchmarks.research.records import Row
from benchmarks.research.sensitivity.margins import margins
from benchmarks.research.tex import ARCHIVE
from pullup.storage import data


def score(case: str, work: float, torque: float) -> Row:
    row: Row = dict(case=case, reps=int(case.split("-")[0]), verified=True)
    for field, value in (("positive_J", work), ("squared_Nm2s", torque), ("finish_s", 2.0)):
        row[field] = value
        row["min_" + field] = value - 0.01
        row["max_" + field] = value + 0.01
    return row


class DiagnosticTests(TestCase):
    def test_source_identity_scaling_and_incomplete_evidence(self) -> None:
        trial: Row = dict(
            run="x",
            reps=1,
            start="work",
            trial="budget",
            mode="work",
            parent_control_sha256="abcdef012",
            case="1-end",
            outcome="candidate",
            durations_s=[2.0, 0.1],
            transcription_cost=1.5,
            work_smoothing_W=4.0,
        )
        scores = [
            score("2-abcdef012", 10, 100),
            score("1-abcdef013", 30, 100),
            score("1-abcdef012", 100, 200),
            score("1-end", 125, 200.01),
        ]
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "1-end").mkdir()
            data(root / "1-end/mechanics.json", dict(smooth_work_surplus_J={"4.0": 24.5}))
            work, torque, absent, failed = trial_changes(
                [
                    trial,
                    dict(trial, mode="torque", transcription_cost=0.02),
                    dict(trial, parent_control_sha256="missing"),
                    dict(trial, outcome="failed"),
                ],
                scores,
                root,
            )
        self.assertEqual(work["primary_change_pct"], 25)
        self.assertEqual(work["delta_positive_J"], 25)
        self.assertEqual(work["discrete_minus_replay"], 25)
        self.assertAlmostEqual(work["finish_minus_plan_s"], -0.1)
        self.assertEqual(work["smooth_surplus_J"], 24.5)
        self.assertFalse(work["overlap_positive_J"])
        self.assertTrue(torque["overlap_squared_Nm2s"])
        self.assertEqual(torque["discrete_cost"], 200)
        self.assertNotIn("smooth_surplus_J", torque)
        self.assertFalse(absent["source_verified"])
        self.assertEqual(absent["replay_cost"], 125)
        self.assertFalse(failed["result_verified"])
        for row in (absent, failed):
            self.assertNotIn("primary_change_pct", row)

    def test_margins_at_transitions_and_deadline_from_previous_completion(self) -> None:
        events = dict(first_top=(1.9, 2.0), bottom=(3.0, 3.0), second_top=(4.8, 4.9))
        bounds = dict(unit="deg", minimum=0.0, maximum=1.0, lower_margin=0.0, upper_margin=2.0)
        extrema = dict(
            a=dict(bounds, minimum_time_s=0.0, maximum_time_s=1.9),
            b=dict(bounds, minimum_time_s=2.0, maximum_time_s=3.0),
        )
        grid = dict(events=dict(windows=events), measured=dict(prefix_extrema=extrema))
        checks = margins(grid, 2)
        self.assertEqual(
            [r["phase"] for r in checks],
            ["ascent_1", "hold_1", "hold_1", "descent_1", "hold_1", "hold_2"],
        )
        self.assertEqual(sum(r["initial_equality"] for r in checks), 1)
        self.assertAlmostEqual(checks[-1]["margin"], 0.1)
        self.assertEqual(checks[1]["margin"], 2.0)

    def test_supplement_does_not_replace_official_laws_or_count_failed_replay(self) -> None:
        pool = [score("2-a", 1, 2), score("2-b", 2, 1)]
        extra = [score("2-c", 3, 0.5), dict(score("2-d", 0, 0), verified=False)]
        (expanded,) = expanded_rankings(pool, extra)
        self.assertEqual((expanded["count"], expanded["conflicts"], expanded["pairs"]), (3, 3, 3))
        self.assertEqual(expanded["torque"], "2-c")
        self.assertEqual([r["case"] for r in pool], ["2-a", "2-b"])
        failed = dict(outcome="failed", sha256="a", reps=2, mesh_ok=False)
        with patch("benchmarks.research.coverage.screening.verify") as verify:
            self.assertEqual(
                mesh_exclusions(Path(), [failed, dict(failed, sha256="z", mesh_ok=True)], pool), []
            )
            verify.assert_not_called()

    def test_guards_are_shared_across_matching_mesh_variants(self) -> None:
        runs = read_snapshot(ARCHIVE)["runs"]
        trials = [s for run in runs for s in run["stages"] if s.get("trial")]
        guards = settings_table(trials)
        self.assertIn(r"单次 & \num{0.60} & 0 & \num{0.35}", guards)
        self.assertIn(r"双次、十次 & \num{0.65} & 25 & \num{0.23}", guards)
        for t in trials:
            self.assertEqual(t["spacing"], 0.025 if t["trial"] == "mesh" else 0.05)
            self.assertEqual(t["guard_spacing"], 0.05)
            if t["mode"] == "work":
                self.assertEqual(t["work_smoothing_W"], 4.0)
        with self.assertRaises(ValueError):
            settings_table([*trials, dict(trials[0], angle_guard_deg=1.0)])
