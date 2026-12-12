"""Build a static Pull-Up Lab from the published single-repetition controls."""

import argparse
import json
import shutil
from pathlib import Path

import numpy as np

from pullup.model import PullUpModel
from pullup.model.protocol import PROBLEM
from pullup.storage import read_control


def build(out: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    references = root / "references"
    archive = json.loads((references / "references.json").read_text())
    model = PullUpModel(PROBLEM.body)
    zero = np.zeros(4)
    presets: dict[str, dict[str, object]] = {}
    data = dict(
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
    for name, record in archive["studies"]["single"].items():
        curve, digest = read_control(references / record["reference"])
        if digest != record["sha256"]:
            raise ValueError(f"Published control changed for {name}")
        score = record["grids"][-1]
        presets[name] = {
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
