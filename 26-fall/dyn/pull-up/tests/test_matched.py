"""Contracts for fixed-input solves, trace provenance and independent accounting."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from benchmarks.research.archive import freeze, load, read_snapshot
from benchmarks.research.mechanics.accounting import decompose
from benchmarks.research.objectives.matched import discrepancy, planned_trials, stability
from benchmarks.research.records import Row
from benchmarks.research.repetition.ascents import ascent_rows, repeated_metrics
from pullup.storage import data, digest

SNAPSHOT = Path(__file__).resolve().parents[1] / "benchmarks/results/research/v2"


def stage(mode: str) -> Row:
    return dict(
        stage="stage/" + mode,
        reps=1,
        trial="baseline",
        start="work",
        source_mode="work",
        parent="archive/work",
        parent_control_sha256="source",
        parent_projected_sha256="guess",
        guess_sha256=dict(t="t", u="u", x="x", durations="d"),
        mode=mode,
        sha256="a",
        outcome="candidate",
        seed=2,
        origin="free",
        reversal=False,
        polish=False,
        guard_mesh=True,
        guard_spacing=0.05,
        angle_guard_deg=0.35,
        clearance_m=0.0006,
        next_clock_reserve_s=0.0,
        accel_factor=0.995,
        slew_factor=0.995,
        smoothing_W=4.0,
        work_smoothing_W=4.0 if mode == "work" else None,
        limited_memory=False,
        expand_graph=True,
        recover_last=False,
        continuation=False,
        mesh=[58, 5],
        spacing=0.05,
        budget=500,
        ipopt_options=dict(max_iter=500, tol=2e-7),
    )


class PairTests(TestCase):
    def test_claims_use_all_grids_and_exclude_pooled_selections(self) -> None:
        from benchmarks.research.mechanics.report import braking
        from benchmarks.research.objectives.report import conclusions

        row = dict(
            kind="objective",
            reps=2,
            min_delta_positive_J=2,
            max_delta_squared_Nm2s=-4,
            min_delta_peak_swing_deg_s=3,
            min_delta_rms_swing_deg_s=1,
            max_intensity_Nm2s=-5,
            min_duration_Nm2s=-2,
            max_duration_Nm2s=1,
        )
        for joint in ("elbow", "shoulder", "hip"):
            row[f"min_{joint}_descent_absorption_J"] = 1
            row[f"max_{joint}_descent_absorption_J"] = 2
        pool = dict(row, kind="pool", max_elbow_descent_absorption_J=100)
        other = dict(row, min_delta_positive_J=-1, min_shoulder_descent_absorption_J=-3)
        self.assertEqual(conclusions([pool]), [])
        self.assertIn("In 1 of 2", conclusions([row, other, pool])[0])
        self.assertIn("In 2 of 2", conclusions([row, other, pool])[0])
        text = braking([row, other, pool])[0]
        self.assertIn("+1.00 to +2.00 J at the elbow", text)
        self.assertIn("-3.00 to +2.00 J at the shoulder", text)

    def test_incomplete_pairs_identical_laws_and_missing_history(self) -> None:
        stages = [stage("work")]
        manifest = dict(
            runs=[
                dict(
                    name="run",
                    stages=stages,
                    config=dict(experiment=dict(profile="matched"), studies=["single"]),
                )
            ]
        )
        scores = [dict(case="1-a", verified=True)]
        result = planned_trials(Path(), manifest, scores)
        self.assertEqual(len(result["trials"]), 8)
        self.assertEqual(len({row["pair"] for row in result["matched_pairs"]}), 10)
        self.assertFalse(result["matched_pairs"][0]["complete"])
        missing = stability([], result["matched_pairs"])
        self.assertTrue(missing)
        self.assertTrue(all(r["verdict"] == "unresolved" for r in missing))
        self.assertEqual(result["iterations"], [])
        stages.append(stage("torque"))
        result = planned_trials(Path(), manifest, scores)
        pair = result["matched_pairs"][0]
        self.assertTrue(pair["complete"])
        self.assertEqual(pair["a_case"], pair["b_case"])
        scores[0]["verified"] = False
        self.assertFalse(planned_trials(Path(), manifest, scores)["matched_pairs"][0]["complete"])

    def test_only_target_factor_may_change(self) -> None:
        a, b = (dict(stage(mode), run="r") for mode in ("work", "torque"))
        for override in (
            dict(seed=3),
            dict(origin="minimum"),
            dict(guess_sha256={}),
            dict(clearance_m=0),
            dict(mesh=[57, 6]),
            dict(ipopt_options={"max_iter": 500, "tol": 1e-4}),
        ):
            self.assertTrue(discrepancy(a, dict(b, **override), "objective"))
        fine = dict(a, mesh=[116, 10], spacing=0.025)
        self.assertEqual(discrepancy(a, fine, "mesh"), "")
        self.assertTrue(discrepancy(a, dict(fine, work_smoothing_W=0.8), "mesh"))
        self.assertTrue(discrepancy(a, dict(a, budget=1000), "budget"))

    def test_stability_requires_all_settings_and_distinct_replay_direction(self) -> None:
        def effect(label: str, delta: float) -> Row:
            return dict(
                run="r",
                reps=2,
                kind="objective",
                label=label,
                delta_positive_J=delta,
                min_delta_positive_J=delta - 0.1,
                max_delta_positive_J=delta + 0.1,
            )

        rows = [effect("baseline-work", 2), effect("baseline-torque", 3), effect("mesh-work", 2)]
        self.assertEqual(stability(rows)[0]["verdict"], "unresolved")
        rows.append(effect("budget-work", 1))
        self.assertEqual(stability(rows)[0]["verdict"], "consistently higher")
        rows[-1] = effect("budget-work", -1)
        self.assertIn("reversal", stability(rows)[0]["verdict"])
        rows[-1] = effect("budget-work", 0)
        self.assertEqual(stability(rows)[0]["verdict"], "unresolved")

    def test_freeze_validates_history_and_includes_snapshot(self) -> None:
        baseline = read_snapshot(SNAPSHOT)["runs"][0]
        with TemporaryDirectory() as temp:
            folder = Path(temp) / "new"
            path = folder / "stages/stage/work"
            s = stage("work")
            data(folder / "config.json", baseline["config"])
            data(folder / "environment.json", baseline["environment"])
            trace = path / "iterations.json"
            data(trace, dict(obj=[2.0, 1.0], inf_pr=[0.1, 0.01], inf_du=[0.3, 0.1]))
            s.update(history_sha256=digest(trace), iterations=1, physical=False)
            s.pop("sha256")
            data(path / "stage.json", s)
            out = Path(temp) / "merged"
            freeze([folder], out, SNAPSHOT)
            manifest = read_snapshot(out)
            self.assertEqual(len(manifest["runs"]), 2)
            self.assertEqual(manifest["included_sha256"], load(SNAPSHOT / "manifest.json")["sha256"])
            archived = out / "histories" / (s["history_sha256"] + ".json")
            self.assertEqual(trace.read_bytes(), archived.read_bytes())
            archived.write_text("[]")
            with self.assertRaisesRegex(ValueError, "history"):
                read_snapshot(out)


class AccountingTests(TestCase):
    def test_work_and_torque_close(self) -> None:
        a = dict(
            positive_J=10,
            negative_J=-3,
            delta_K_J=3,
            delta_U_J=2,
            dissipated_J=2,
            squared_Nm2s=20,
            finish_s=2,
            peak_swing_deg_s=4,
            rms_swing_deg_s=3,
        )
        b = dict(
            a, positive_J=12, negative_J=-6, delta_K_J=1, dissipated_J=3, squared_Nm2s=30, finish_s=1
        )
        r = decompose(a, b)
        self.assertEqual(r["duration_Nm2s"], -20)
        self.assertEqual(r["intensity_Nm2s"], 30)
        self.assertEqual(r["absorption_J"], 3)
        self.assertEqual(r["work_residual_J"], 0)
        self.assertEqual(r["torque_residual_Nm2s"], 0)
        self.assertEqual(decompose(a, a)["delta_positive_J"], 0)

    def test_moving_entry_and_different_ascent_end(self) -> None:
        states = [
            dict(K_J=k, U_J=u, com_rise_m=u / 10)
            for k, u in ((0, 0), (1, 8), (0, 8), (3, 2), (2, 9), (1, 9))
        ]
        phases = [
            dict(case="x", phase=name, positive_J=cost, negative_J=neg, dissipated_J=1)
            for name, cost, neg in (
                ("ascent_1", 10, 0),
                ("hold_1", 2, 0),
                ("descent_1", 3, -4),
                ("ascent_2", 8, -1),
                ("hold_2", 1, 0),
            )
        ]
        first, last = ascent_rows(states, phases)
        self.assertEqual(first["delta_positive_J"], 0)
        self.assertEqual(last["delta_positive_J"], -2)
        self.assertEqual(last["start_K_J"], -3)
        self.assertEqual(last["end_U_J"], 1)
        self.assertEqual(last["preceding_descent_J"], 3)
        self.assertEqual(last["residual_J"], 0)

    def test_bottom_mean_excludes_launch_and_hold(self) -> None:
        states = [dict(K_J=k, U_J=2 * k) for k in (0, 9, 9, 1, 8, 8, 5, 10, 11)]
        costs = [dict(phase="ascent_" + str(i), positive_J=j) for i, j in enumerate((10.0, 7.0, 5.0), 1)]
        self.assertEqual(repeated_metrics(states[:3], costs[:1]), {})
        measured = repeated_metrics(states, costs)
        self.assertEqual(measured["mean_bottom_K_J"], 3)
        self.assertEqual(measured["mean_bottom_U_J"], 6)
        self.assertEqual(measured["mean_later_work_J"], 6)
