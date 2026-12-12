"""Optimization evidence must stay attached to the correct task, law and stage."""

from collections import Counter
from pathlib import Path
from unittest import TestCase

from benchmarks.research.archive import read_snapshot
from benchmarks.research.objectives.ranking import compare_objectives
from benchmarks.research.optimization.quality import endpoint_pairs, endpoints, omit_winners
from benchmarks.research.optimization.report import optimization_finding
from benchmarks.research.records import MEASURES, Row


def score(sha: str, work: float, torque: float, peak: float, reps: int = 1) -> Row:
    r: Row = dict(
        case=f"{reps}-{sha}",
        sha256=sha,
        reps=reps,
        verified=True,
        positive_J=work,
        squared_Nm2s=torque,
        finish_s=1.0,
        peak_swing_deg_s=peak,
        rms_swing_deg_s=peak / 2,
        terminal_energy_J=0.0,
    )
    for field in MEASURES:
        r["min_" + field] = r[field] - 0.01
        r["max_" + field] = r[field] + 0.01
    return r


class OptimizationTests(TestCase):
    def setUp(self) -> None:
        self.scores = [score("a", 1, 10, 1), score("b", 2, 9, 4), score("c", 3, 5, 3)]
        self.a: Row = dict(
            run="r",
            stage="first",
            sha256="a",
            reps=1,
            outcome="candidate",
            mode="torque",
            origin="free",
            seed=0,
            continuation=False,
            polish=False,
            reversal=False,
            status="Maximum_Iterations_Exceeded",
            iterations=20,
            budget=20,
            mesh=[5, 2],
            spacing=0.05,
            guess_sha256=dict(t="t", x="x", u="u", durations="d"),
        )
        self.b = dict(self.a, stage="next", sha256="b", budget=40, iterations=30, dual_residual=0.1)

    def test_budget_requires_full_guess_same_task_and_schedule(self) -> None:
        (match,) = endpoint_pairs(self.scores, [self.b, self.a, dict(self.a, stage="copy")])
        self.assertEqual(match["kind"], "budget")
        self.assertEqual(match["b_iterations"], 30)
        self.assertEqual(match["percent_squared_Nm2s"], -10.0)
        self.assertEqual(match["delta_rms_swing_deg_s"], 1.5)
        self.assertIsNone(match["a_dual_residual"])
        self.assertTrue(match["overlap_finish_s"])
        for change in (
            dict(guess_sha256=None),
            dict(guess_sha256={"u": "u"}),
            dict(guess_sha256=dict(self.a["guess_sha256"], x="other")),
            dict(mesh=[4, 3]),
            dict(spacing=0.025),
            dict(polish=True),
            dict(origin="minimum"),
            dict(run="other"),
            dict(mode="work"),
            dict(outcome="reconstructed"),
            dict(outcome="failed"),
        ):
            with self.subTest(change=change):
                self.assertFalse(endpoint_pairs(self.scores, [self.a, dict(self.b, **change)]))
        self.scores[1]["verified"] = False
        self.assertFalse(endpoint_pairs(self.scores, [self.a, self.b]))

    def test_solver_diagnostics_belong_to_stage(self) -> None:
        groups = compare_objectives(self.scores)
        seed = dict(self.a, mode="feasible", sha256="c")
        alias = dict(seed, stage="copy", outcome="reconstructed", status="reconstructed")
        rows = endpoints(groups, self.scores, [seed, alias, self.b, dict(seed, outcome="failed")])
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["mode"], "feasible")
        self.assertTrue(rows[0]["selected_torque"])
        self.assertEqual(rows[1]["status"], "reconstructed")
        self.assertIsNone(rows[1]["primal_residual"])
        self.assertEqual(rows[2]["above_best_pct_torque"], 80.0)

    def test_omit_distinct_winners_and_check_replay_overlap(self) -> None:
        scores = self.scores + [dict(score("bad", 0, 0, 9), verified=False), score("x", 0, 0, 8, 2)]
        groups = compare_objectives(scores)
        rows = omit_winners(groups, scores)
        self.assertEqual([r["excluded"] for r in rows], ["1-a", "1-c", "2-x"])
        self.assertEqual(rows[0]["delta_peak_swing_deg_s"], -1.0)
        self.assertEqual(rows[1]["delta_peak_swing_deg_s"], 3.0)
        self.assertEqual(rows[2]["remaining"], 0)
        self.assertNotIn("work", rows[2])
        self.assertEqual(optimization_finding(groups[0], [], rows)["faster_after_omission"], 1)
        scores[0]["max_peak_swing_deg_s"] = scores[1]["min_peak_swing_deg_s"]
        rows = omit_winners(groups, scores)
        self.assertEqual(optimization_finding(groups[0], [], rows)["faster_after_omission"], 0)

    def test_frozen_pair_coverage(self) -> None:
        path = Path(__file__).resolve().parents[1] / "benchmarks/results/research/v2"
        (run,) = read_snapshot(path)["runs"]
        stages = [dict(run=run["name"], **s) for s in run["stages"]]
        # Use recorded costs and placeholder motion metrics to test the matching logic.
        scores = [
            score(s["sha256"], s["work_J"], s["torque2"], 0, s["reps"])
            for s in stages
            if s["outcome"] == "candidate"
        ]
        matched = endpoint_pairs(scores, stages)
        self.assertEqual(Counter(p["kind"] for p in matched), dict(budget=1, mesh=2, start=9))
        self.assertEqual({p["mode"] for p in matched}, {"torque"})
        budget = matched[0]
        self.assertEqual((budget["a_budget"], budget["b_budget"]), (320, 500))
        self.assertFalse(budget["b_intervention_ok"])
        self.assertAlmostEqual(budget["percent_squared_Nm2s"], -0.07054, places=5)
