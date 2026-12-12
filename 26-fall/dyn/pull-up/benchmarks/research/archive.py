"""Freeze self-contained controls and stage provenance without solver dependencies."""

import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

import numpy as np

from pullup.analysis import STUDIES
from pullup.analysis.compare import validate_tasks
from pullup.model.protocol import GRIDS
from pullup.storage import data, digest, fingerprint, read_control

from .records import Row

SCHEMA = "pullup-damped-v2"
FIELDS = (
    "stage",
    "reps",
    "mode",
    "origin",
    "parent",
    "parent_control_sha256",
    "guess_sha256",
    "sha256",
    "joint_damping_Nms_rad",
    "preparation",
    "nominal_seed",
    "eligible",
    "physical",
    "mesh_ok",
    "planned_ok",
    "intervention_ok",
    "reason",
    "replay_steps_s",
    "status",
    "iterations",
    "budget",
    "primal_residual",
    "dual_residual",
    "mesh",
    "spacing",
    "seed",
    "work_J",
    "torque2",
    "events",
    "durations_s",
    "continuation",
    "polish",
    "reversal",
    "trial",
    "start",
    "source_mode",
    "history_sha256",
    "parent_projected_sha256",
    "guard_mesh",
    "guard_spacing",
    "angle_guard_deg",
    "clearance_m",
    "next_clock_reserve_s",
    "accel_factor",
    "slew_factor",
    "smoothing_W",
    "work_smoothing_W",
    "limited_memory",
    "expand_graph",
    "recover_last",
    "ipopt_options",
    "transcription_cost",
    "projection_max_Nm",
    "projection_residual",
    "converged",
)


def load(path: Path) -> Row:
    return json.loads(path.read_bytes())


def classification(stage: Row) -> str:
    """Preserve every outcome, even when no law was produced."""
    if stage.get("interrupted"):
        return "interrupted"
    if stage.get("preparation"):
        return "preparation"
    if not stage.get("sha256") or not stage.get("physical"):
        return "failed"
    if (
        not all(stage.get(k) is True for k in ("eligible", "mesh_ok", "planned_ok"))
        or tuple(stage.get("replay_steps_s", ())) != GRIDS
        or not all(
            isinstance(stage.get(k), (int, float)) and np.isfinite(stage[k])
            for k in ("work_J", "torque2")
        )
    ):
        return "excluded"
    return "reconstructed" if stage["status"] == "reconstructed" else "candidate"


def check_stage(stage: Row, config: Row) -> None:
    if stage["reps"] not in [STUDIES[k] for k in config["studies"]]:
        raise ValueError(f"Inconsistent stage task: {stage['stage']}")


def history_path(root: Path, sha: str) -> Path:
    if len(sha) != 64 or set(sha) - set("0123456789abcdef"):
        raise ValueError("Invalid history digest")
    return root / "histories" / f"{sha}.json"


def history(root: Path, stage: Row) -> Row:
    path = history_path(root, stage["history_sha256"])
    if digest(path) != stage["history_sha256"]:
        raise ValueError(f"Changed history at {stage['stage']}")
    trace = load(path)
    if any(len(trace[k]) != stage["iterations"] + 1 for k in ("obj", "inf_pr", "inf_du")):
        raise ValueError("Iteration history length disagrees with stage")
    for field, k in (("primal_residual", "inf_pr"), ("dual_residual", "inf_du")):
        if stage.get(field) is not None and stage[field] != trace[k][-1]:
            raise ValueError(f"Changed final {field}")
    return trace


def capture(source: Path, dest: Path) -> Row:
    config = load(source / "config.json")
    env = load(source / "environment.json")
    if fingerprint(config) != env["config_sha256"]:
        raise ValueError(f"Changed configuration in {source}")
    validate_tasks(config)
    stages = source / "stages"
    folders = {
        f.parent for pattern in ("stage.json", "launch.json") for f in stages.glob(f"*/*/{pattern}")
    }
    if not folders:
        raise ValueError(f"No recorded stages in {source}")
    records = []
    for folder in sorted(folders):
        record = folder / "stage.json"
        complete = record.is_file()
        path = record if complete else folder / "launch.json"
        raw = load(path)
        if raw["stage"] != folder.relative_to(stages).as_posix():
            raise ValueError(f"Stage identity mismatch in {folder}")
        check_stage(raw, config)
        row = {k: raw[k] for k in FIELDS if k in raw}
        row.update(interrupted=not complete, record_sha256=digest(path))
        if complete and (sha := row.get("sha256")):
            law = folder / "controls.csv"
            if digest(law) != sha:
                raise ValueError(f"Changed control at {folder}")
            target = dest / "controls" / f"{sha}.csv"
            if not target.exists():
                target.write_bytes(law.read_bytes())
        if sha := row.get("history_sha256"):
            copyfile(folder / "iterations.json", history_path(dest, sha))
        row["outcome"] = classification(row)
        records.append(row)
    run: Row = dict(name=source.name, config=config, environment=env, stages=records)
    if (source / "summary.json").exists():
        run["elapsed_s"] = load(source / "summary.json").get("elapsed_s")
    return run


def freeze(sources: list[Path], out: Path, include_snapshot: Path | None = None) -> None:
    """Only publish a complete, validated snapshot. Never overwrite a version."""
    if out.exists():
        raise FileExistsError(out)
    if not sources or len({s.name for s in sources}) != len(sources):
        raise ValueError("Expected distinct source run names")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        root = Path(tmp) / "snapshot"
        (root / "controls").mkdir(parents=True)
        (root / "histories").mkdir()
        runs = [capture(source, root) for source in sorted(sources, key=lambda p: p.name)]
        payload: Row = dict(schema=SCHEMA, runs=runs)
        if include_snapshot:
            baseline = read_snapshot(include_snapshot)
            payload["included_sha256"] = baseline["sha256"]
            for run in baseline["runs"]:
                if any(r["name"] == run["name"] for r in runs):
                    raise ValueError("Expected distinct source run names")
                runs.append(run)
                for stage in run["stages"]:
                    if not stage["interrupted"] and (sha := stage.get("sha256")):
                        control = Path("controls") / f"{sha}.csv"
                        copyfile(include_snapshot / control, root / control)
                    if sha := stage.get("history_sha256"):
                        copyfile(history_path(include_snapshot, sha), history_path(root, sha))
        data(root / "manifest.json", dict(**payload, sha256=fingerprint(payload)))
        read_snapshot(root)
        root.rename(out)


def read_snapshot(root: Path) -> Row:
    manifest = load(root / "manifest.json")
    sha = manifest.pop("sha256")
    if manifest["schema"] != SCHEMA or fingerprint(manifest) != sha:
        raise ValueError("Invalid research manifest")
    controls: set[str] = set()
    if not manifest["runs"]:
        raise ValueError("Empty research snapshot")
    for run in manifest["runs"]:
        validate_tasks(run["config"])
        if fingerprint(run["config"]) != run["environment"]["config_sha256"]:
            raise ValueError("Snapshot configuration disagrees with run environment")
        for stage in run["stages"]:
            check_stage(stage, run["config"])
            if stage.get("history_sha256"):
                history(root, stage)
            if stage["outcome"] != classification(stage):
                raise ValueError("Changed classification")
            if not stage["interrupted"] and (key := stage.get("sha256")) and key not in controls:
                if len(key) != 64 or not set(key) <= set("0123456789abcdef"):
                    raise ValueError("Invalid control digest")
                _, actual = read_control(root / "controls" / f"{key}.csv")
                if actual != key:
                    raise ValueError(f"Control digest mismatch for {key}")
                controls.add(key)
    return dict(**manifest, sha256=sha)
