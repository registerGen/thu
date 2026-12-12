"""Build a static Pull-Up Lab from the report's frozen v3 candidate pool."""

import argparse
import json
import shutil
from pathlib import Path

import numpy as np

from benchmarks.research.archive import read_snapshot
from benchmarks.research.coverage.candidates import candidates
from benchmarks.research.objectives.ranking import winners
from benchmarks.research.records import MODES, Row
from pullup.model import PullUpModel
from pullup.model.protocol import PROBLEM


def build(out: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    source = root / "benchmarks/results/research/v3"
    archive = read_snapshot(source)
    laws = {law.key: law for law in candidates(archive) if law.reps == 1}
    # The archive retains the verified finest-grid measurements. Use the
    # report's eligibility, deduplication and ranking rules on those scores.
    scores: list[Row] = [
        dict(case=law.key, positive_J=law.stages[0]["work_J"], squared_Nm2s=law.stages[0]["torque2"])
        for law in laws.values()
    ]
    model = PullUpModel(PROBLEM.body)
    zero = np.zeros(4)
    presets: dict[str, dict[str, object]] = {}
    data = dict(
        archive_version=source.name,
        snapshot_sha256=archive["sha256"],
        mass=model.mass_matrix(zero).tolist(),
        gravity=model.bias_terms(zero, zero)[1].tolist(),
        lengths=PROBLEM.body.lengths,
        offset=PROBLEM.body.d,
        damping=PROBLEM.body.joint_damping_Nms_rad,
        caps=PROBLEM.caps,
        initial=PROBLEM.initial.tolist(),
        deadline=PROBLEM.horizon,
        hold=PROBLEM.task.hold,
        height=PROBLEM.task.height,
        presets=presets,
    )
    for name, selected in zip(MODES, winners(scores), strict=True):
        law = laws[selected["case"]]
        curve = law.curve(source)
        score = law.stages[0]
        presets[name] = {
            "sha256": law.sha,
            "times": curve.times.tolist(),
            "nodes": curve.nodes.tolist(),
            "work": score["work_J"],
            "burden": score["torque2"],
            "finish": score["events"]["first_top"][1],
        }
    out.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "style.css", "app.mjs", "sim.mjs", "worker.mjs"):
        shutil.copyfile(root / "demo" / name, out / name)
    shutil.copyfile(root / "report.pdf", out / "report.pdf")
    (out / "data.json").write_text(json.dumps(data, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    build(parser.parse_args().out)
