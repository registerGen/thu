"""Shared evidence contracts across the research questions."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from benchmarks.research.coverage.candidates import distinct_laws
from benchmarks.research.credibility.checks import check_aliases, replay_spread
from benchmarks.research.evidence import TABLES, read_evidence, write_evidence
from benchmarks.research.mechanics.accounting import compare_pairs
from benchmarks.research.records import JOINTS, MEASURES, Row, Tables, differences, ranges
from pullup.storage import data, fingerprint


class ResearchEvidenceTests(TestCase):
    def test_aliases_share_one_replay_only_within_the_same_task(self) -> None:
        stage = dict(reps=1, sha256="abc", work_J=5, torque2=10, events={"first_top": [0.5, 0.6]})
        alias = dict(stage, stage="copy")
        first, second = distinct_laws([stage, dict(stage, reps=2), alias])
        self.assertEqual([first.key, second.key], ["1-abc", "2-abc"])
        self.assertEqual(first.stages, [stage, alias])
        grid = dict(measured=dict(work_J=5, torque2=10), events=dict(windows=stage["events"]))
        check_aliases(first.key, first.stages, grid)
        for change in [dict(work_J=6), dict(torque2=11), dict(events={"first_top": [0.5, 0.7]})]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "Changed"):
                check_aliases(first.key, [stage, dict(alias, **change)], grid)

    def test_spread_uses_both_event_endpoints_and_keeps_finest_score(self) -> None:
        grids = [
            dict(events=dict(windows=dict(first_top=window)))
            for window in [(0.2, 0.5), (0.25, 0.8), (0.2, 0.6)]
        ]
        scores: list[Row] = [dict.fromkeys(MEASURES, value) for value in (4, 1, 2)]
        spread = replay_spread(grids, scores)
        self.assertAlmostEqual(spread["max_event_spread_s"], 0.3)
        self.assertEqual(spread["min_positive_J"], 1)
        self.assertEqual(spread["max_positive_J"], 4)
        self.assertEqual(spread["peak_swing_deg_s"], 2)

    def test_touching_ranges_and_zero_baseline(self) -> None:
        fields = ("positive_J", "finish_s")
        a = dict(positive_J=0, finish_s=1)
        b = dict(positive_J=2, finish_s=3)
        low = dict(a, **ranges([a, dict(positive_J=1, finish_s=1.5)], fields))
        high = dict(b, **ranges([b, dict(positive_J=1, finish_s=2)], fields))
        self.assertEqual(
            differences(low, high, fields, percentages=True),
            dict(
                delta_positive_J=2,
                overlap_positive_J=True,
                percent_positive_J=None,
                delta_finish_s=2,
                overlap_finish_s=False,
            ),
        )

    def test_pair_changes_align_grids_and_keep_identical_arms(self) -> None:
        def grid(case: str, work: float) -> Row:
            return dict(
                case=case,
                positive_J=work,
                negative_J=0,
                delta_K_J=0,
                delta_U_J=work,
                dissipated_J=0,
                finish_s=1,
                squared_Nm2s=10,
                peak_swing_deg_s=2,
                rms_swing_deg_s=1,
            )

        grids = [grid("a", 5), grid("b", 7), grid("a", 10), grid("b", 9)]
        fields = ("positive_J", "negative_J", "dissipated_J", "reaction_J", "squared_Nm2s")
        joint_totals = {f"{joint}_{field}": 0 for joint in JOINTS for field in fields}
        ascent = dict(
            rep=1, entry_K_J=0, entry_U_J=0, positive_J=1, absorbed_J=0, dissipated_J=0, hold_J=0
        )
        tables: Tables = dict(
            grids=grids,
            phases=[dict(case=c, phase="ascent_1", duration_s=1, **joint_totals) for c in ("a", "b")],
            ascents=[dict(case=c, **ascent) for c in ("a", "b")],
        )
        pairs = [dict(pair="two", a_case="a", b_case="b"), dict(pair="same", a_case="a", b_case="a")]
        result = compare_pairs(pairs, tables)
        different, same = result["decomposition"]
        self.assertEqual(different["delta_positive_J"], -1)
        self.assertEqual(different["min_delta_positive_J"], -1)
        self.assertEqual(different["max_delta_positive_J"], 2)
        self.assertEqual(same["delta_positive_J"], 0)
        self.assertEqual(len(result["joint_changes"]), 6)
        self.assertEqual([r["pair"] for r in result["ascent_changes"]], ["two", "same"])

    def test_evidence_preserves_sparse_columns_and_requires_every_table(self) -> None:
        tables: Tables = {name: [] for name in TABLES}
        tables["trials"] = [dict(stage="missing"), dict(stage="found", budget=10)]
        tables["findings"] = [dict(topic="coverage")]
        with TemporaryDirectory() as temp:
            out = Path(temp)
            write_evidence(out, dict(sha256="test", runs=[]), tables)
            index, loaded = read_evidence(out)
            self.assertEqual(loaded, tables)
            self.assertEqual(
                (out / "trials.csv").read_text().splitlines(), ["stage,budget", "missing,", "found,10"]
            )
            self.assertFalse((out / "findings.csv").exists())
            del index["files"]["scores.json"]
            data(out / "index.json", dict(**index, sha256=fingerprint(index)))
            with self.assertRaisesRegex(ValueError, "Missing evidence"):
                read_evidence(out)
