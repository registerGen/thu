"""Search policy, provenance and scheduling contracts. No IPOPT calls required."""

import unittest
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import numpy as np

from pullup.analysis import STUDIES
from pullup.experiments import ExperimentConfig, load_config, run
from pullup.experiments.matched import trial_pass
from pullup.experiments.routes import Route, best, continuation_parent, resized_counts
from pullup.experiments.runner import Job, Outcome, plan, schedule
from pullup.experiments.seeds import controlled_descent, expand, single_start
from pullup.experiments.stages import Pass, Stage
from pullup.model.protocol import GRIDS, settings
from pullup.ocp import MeshSpec
from pullup.storage import data, fingerprint, load_references


class MatchedDesignTests(unittest.TestCase):
    def test_complete_design_and_filters(self) -> None:
        cfg = load_config("matched")
        self.assertEqual(load_config(Path(__file__).resolve().parents[1] / "configs/matched.json"), cfg)
        jobs = plan(cfg, tuple(STUDIES), ("work", "torque"))
        self.assertEqual(len(set(j.name for j in jobs)), 24)
        self.assertEqual([j.operation for j in jobs], ["baseline"] * 12 + ["budget"] * 6 + ["mesh"] * 6)
        self.assertEqual(len(plan(cfg, ("double",), ("work", "torque"))), 8)
        with self.assertRaisesRegex(ValueError, "both objectives"):
            plan(cfg, ("ten",), ("torque",))
        with self.assertRaises(ValueError):
            replace(cfg, fine_s=0.03)

    def test_frozen_mesh_and_guards(self) -> None:
        cfg = load_config("matched")
        for study, n in STUDIES.items():
            protocol, _ = settings(n)
            meshes = [
                protocol.mesh(np.array(ref["stage"]["durations_s"]), cfg.coarse_s)
                for ref in load_references()[study].values()
            ]
            counts = list(map(max, zip(*meshes, strict=True)))
            self.assertEqual(sum(counts), {1: 63, 2: 123, 10: 581}[n])
            base = trial_pass(cfg, n, "work", "baseline")
            fine = trial_pass(cfg, n, "work", "mesh")
            self.assertEqual(fine.budget, base.budget)
            self.assertEqual(trial_pass(cfg, n, "torque", "budget").budget, 2 * base.budget)
            self.assertEqual(base.continuation, n == 10)
            for spec in (base, fine):
                mesh = MeshSpec.resolve(
                    protocol,
                    None,
                    cfg.coarse_s,
                    counts,
                    guard_mesh=True,
                    reserve_clock=spec.continuation,
                    width_limit_s=spec.spacing,
                )
                self.assertEqual(spec.guard_spacing, base.spacing)
                self.assertTrue(spec.guard_mesh)
                self.assertEqual(spec.settings(mesh)["work_smoothing_W"], 4.0)
                self.assertEqual(mesh.clearance("work"), mesh.clearance("torque"))


class Profiles(unittest.TestCase):
    def test_serializable_frozen_profiles(self) -> None:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            for profile in ("smoke", "default", "extended"):
                cfg = load_config(profile)
                data(path, asdict(cfg))
                self.assertEqual(load_config(path), cfg)
                self.assertEqual(fingerprint(cfg), fingerprint(load_config(path)))
            data(path, {"profile": "extended", "paired_iterations": 0})
            self.assertEqual(load_config(path), replace(cfg, paired_iterations=0))
            for invalid in (
                {"bad_key": 1},
                {"joint_damping_Nms_rad": [0.25, 1.0, 3.5]},
                {"starts": []},
                {"starts": ["direct", "direct"]},
                {"smoothing_W": [-0.1]},
                {"tier_iterations": [80]},
                {"coarse_s": 0.002},
                {"optimization_iterations": True},
            ):
                data(path, invalid)
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    load_config(path)

    def test_full_graph_prerequisites_and_variants(self) -> None:
        args = (("single", "double", "ten"), ("work", "torque"))
        for name, starts, torque, work in (("default", 3, 4, 1), ("extended", 8, 6, 4)):
            graph = plan(load_config(name), *args)
            self.assertEqual(graph[0].name, "double_torque")
            seen = {}
            for job in graph:
                self.assertTrue(all(parent in seen for parent in job.parents))
                self.assertNotIn(job.name, seen)
                seen[job.name] = job
            self.assertEqual(len(seen["double_work_best"].parents), starts)
            self.assertEqual(seen["single_work_derived"].parents, ("single_work",))
            self.assertEqual(sum(j.operation == "torque" for j in graph), torque)
            self.assertEqual(sum(j.operation == "work" for j in graph), work)

    def test_ten_work_uses_projected_seed_only(self) -> None:
        graph = plan(load_config("default"), ("ten",), ("work",))
        self.assertEqual([j.operation for j in graph], ["double", "seed", "seed", "work"])
        self.assertEqual(graph[-1].parents, ("ten_seed_torque",))
        self.assertEqual(graph[-1].work_pair, (0.05, 4.0))

    def test_guard_and_resolution_are_independent(self) -> None:
        trial = Pass(10, "work", 0.025, 400, continuation=True, guard_spacing=0.05, smoothing_W=0.8)
        assert trial.guard_spacing is not None
        mesh = MeshSpec((4,) * 29, trial.guard_spacing, True, True, 0.025)
        info = trial.settings(mesh)
        self.assertEqual(info["angle_guard_deg"], 0.23)
        self.assertEqual(info["work_smoothing_W"], 0.8)
        self.assertEqual(info["spacing"], 0.025)
        self.assertEqual(resized_counts([9, 5], 0.05, 0.025), [18, 10])
        self.assertEqual(resized_counts([18, 10], 0.025, 0.025), [18, 10])


class Seeds(unittest.TestCase):
    def test_analytic_single_starts(self) -> None:
        # Reference q4 radians at 20% of ascent from the reviewed multistart generator.
        q4 = dict(
            original=-1.3439035240356338,
            unrestricted_reversal=-1.3439035240356338,
            opposite_reversal=-1.7976891295541595,
            direct=-1.579872038905267,
            elbow_first=-1.5617206146845262,
            perturbed_1=-1.5768010054625077,
            perturbed_2=-1.5861315654385575,
        )
        for start, expected in q4.items():
            guess = single_start(start)
            self.assertAlmostEqual(guess.x[12, 3], expected, places=12)
            np.testing.assert_array_equal(guess.tau_act, 0.0)
            np.testing.assert_array_equal(guess.x, single_start(start).x)

    def test_expand_preserves_prefix_and_blends_last_cycle(self) -> None:
        double = controlled_descent()
        self.assertAlmostEqual(double.t[-1], 5.29)
        self.assertEqual(len(double.t), 531)
        ten = expand(double)
        self.assertEqual(len(ten.durations), 29)
        self.assertEqual(len(ten.t), 2851)
        self.assertAlmostEqual(ten.t[-1], 28.41)
        self.assertTrue(np.all(np.diff(ten.t) > 0.0))
        np.testing.assert_array_equal(ten.x[: len(double.x)], double.x)
        np.testing.assert_array_equal(ten.x[-1], double.x[-1])
        np.testing.assert_allclose(ten.x[-207, [0, 5]], [-1.3177235852557188, -2.555660690420268])


def candidate(name: str, work: float = 300.0, torque: float = 8000.0, **extra: object) -> Stage:
    row = dict(
        stage=name,
        work_J=work,
        torque2=torque,
        sha256=name,
        eligible=True,
        physical=True,
        mesh_ok=True,
        planned_ok=True,
        replay_steps_s=GRIDS,
        status="Maximum_Iterations_Exceeded",
    )
    return Stage(Path(name), {**row, **extra})


class Selection(unittest.TestCase):
    def test_measured_not_transcribed_and_all_gates_required(self) -> None:
        first = candidate("a", intervention_ok=False)
        cheaper = candidate("b", 200.0)
        for key, value in (
            ("physical", False),
            ("mesh_ok", False),
            ("planned_ok", False),
            ("eligible", False),
            ("replay_steps_s", GRIDS[:2]),
            ("work_J", np.nan),
            ("torque2", None),
        ):
            with self.subTest(gate=key):
                other = Stage(cheaper.path, {**cheaper.row, key: value})
                self.assertIs(best([other, first], "work"), first)
        self.assertIs(best([first, cheaper], "work"), cheaper)
        self.assertIs(best([first, cheaper], "torque"), first)

    def test_constrained_parent_and_unrestricted_ranking_differ(self) -> None:
        loose = candidate("a", torque=10.0)
        tight = candidate("b", torque=11.0)

        def peak(report: dict[str, float], origin: str) -> float:
            return report[origin]

        loose.hip = Mock(return_value={"minimum": 2.1})
        tight.hip = Mock(return_value={"minimum": 1.9})
        with patch("pullup.experiments.routes.measured_peak", side_effect=peak):
            self.assertIs(continuation_parent([loose, tight], "minimum"), tight)
            self.assertIs(continuation_parent([loose, tight], "free"), loose)
            self.assertIs(continuation_parent([loose, tight], "minimum", 1.0), tight)

    def test_retry_only_overwide_and_uses_remaining_budget(self) -> None:
        route = Route(Path("unused"), ExperimentConfig(), False)
        wide = candidate(
            "wide",
            screen_ok=False,
            mesh_ok=False,
            iterations=70,
            mesh=[2, 5, 2, 2, 5],
            widths_s=[1.0, 0.02, 1.0, 1.0, 0.02],
        )
        wide.guess = Mock(return_value=controlled_descent())
        second = candidate("retry", screen_ok=True)
        route.attempt = Mock(side_effect=[wide, second])
        result = route.adaptive("prepare", Pass(2, "feasible", 0.05, 100), controlled_descent(), None)
        self.assertIs(result, second)
        a, b = route.attempt.call_args_list
        self.assertEqual(a.args[1].budget, 80)
        self.assertEqual(b.args[1].budget, 30)
        self.assertTrue(b.args[1].guard_mesh)
        self.assertGreater(b.kwargs["mesh"][0], 2)
        self.assertIs(b.args[3], wide)

    def test_smoke_preparation_is_not_a_candidate(self) -> None:
        route = Route(Path("unused"), load_config("smoke"), False)
        prepare = candidate("prepare", eligible=False, screen_ok=True, screen_torque2=100.0)
        prepare.guess = Mock(return_value=single_start("original"))
        coarse = candidate("coarse", screen_ok=True, screen_torque2=110.0)
        with patch("pullup.experiments.routes.execute", side_effect=[prepare, coarse]) as calls:
            self.assertIs(route.single("original", None), coarse)
            first, second = calls.call_args_list
            self.assertTrue(first.args[1].reversal)
            self.assertFalse(second.args[1].reversal)
            self.assertEqual([c.args[1].budget for c in calls.call_args_list], [80, 80])

    def test_requested_families_only_and_complete_failure(self) -> None:
        def scheduled(graph: list[Job], root: Path, *args: object) -> dict[str, Outcome]:
            outcomes = {}
            for job in graph:
                if job.name == "single_work":
                    winner = candidate(job.name, torque=1.0)
                elif job.name == "single_direct":
                    winner = candidate(job.name)
                else:
                    outcomes[job.name] = Outcome(None, [], "blocked")
                    continue
                winner.path = root / job.name
                outcomes[job.name] = Outcome(winner, [winner])
            return outcomes

        with (
            TemporaryDirectory() as folder,
            patch("pullup.experiments.runner.schedule", side_effect=scheduled),
        ):
            out = Path(folder)
            chosen = run(
                ExperimentConfig(), out=out, studies=("single",), objectives=("torque",), jobs=1
            )
            self.assertEqual(chosen["single"]["torque"], out / "stages" / "single_direct")
            with self.assertRaisesRegex(RuntimeError, "No eligible controls"):
                run(
                    ExperimentConfig(starts=("work_derived",)),
                    out=out / "failed",
                    studies=("single",),
                    objectives=("torque",),
                    jobs=1,
                )

    def test_spawn_workers_report_blocked_dependencies(self) -> None:
        graph = [Job("a", "unavailable"), Job("b", "unavailable"), Job("c", "work", ("a", "b"))]
        with TemporaryDirectory() as folder:
            results = schedule(graph, Path(folder), ExperimentConfig(), 2, False)
            self.assertIn("unavailable parents", results["c"].reason)
            self.assertTrue((Path(folder) / "c" / "route.json").is_file())
