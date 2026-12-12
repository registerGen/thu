"""Write complete analysis tables and validate them before rendering."""

import json
import platform
from pathlib import Path
from shutil import copyfile

import numpy as np
import scipy

from pullup.analysis.results import table
from pullup.model.protocol import BODY
from pullup.storage import data, digest, fingerprint

from .archive import load
from .records import Row, Tables

# This order also defines the evidence links in the report.
TABLES = (
    "trial_changes",
    "margins",
    "mesh_exclusions",
    "expanded_rankings",
    "trials",
    "matched_pairs",
    "iterations",
    "decomposition",
    "joint_changes",
    "ascent_changes",
    "stability",
    "event_states",
    "ascents",
    "attempts",
    "scores",
    "grids",
    "bottoms",
    "phases",
    "comparisons",
    "refinements",
    "endpoints",
    "optimization_pairs",
    "omissions",
    "sensitivity",
    "findings",
)


def write_evidence(out: Path, manifest: Row, tables: Tables) -> None:
    if tables.keys() != set(TABLES):
        raise ValueError(f"Unexpected or missing evidence tables: {tables.keys() ^ set(TABLES)}")
    for name, rows in tables.items():
        data(out / f"{name}.json", rows)
        if name != "findings":
            # Incomplete trials can lack fields present in later rows.
            fields = dict.fromkeys(k for row in rows for k in row)
            table(out / f"{name}.csv", [{k: row.get(k) for k in fields} for row in rows])

    files = {
        p.relative_to(out).as_posix(): digest(p)
        for p in sorted(out.rglob("*"))
        if p.is_file() and p != out / "index.json"
    }
    payload = dict(
        snapshot_sha256=manifest["sha256"],
        runs=[
            dict(
                name=r["name"],
                jobs=r["config"].get("jobs"),
                profile=r["config"].get("experiment", {}).get("profile"),
                elapsed_s=r.get("elapsed_s"),
            )
            for r in manifest["runs"]
        ],
        joint_damping_Nms_rad=BODY.joint_damping_Nms_rad,
        files=files,
        versions=dict(python=platform.python_version(), numpy=np.__version__, scipy=scipy.__version__),
    )
    data(out / "index.json", dict(**payload, sha256=fingerprint(payload)))


def read_evidence(source: Path) -> tuple[Row, Tables]:
    index = load(source / "index.json")
    signature = index.pop("sha256")
    if signature != fingerprint(index):
        raise ValueError("Invalid analysis index")
    for name, expected in index["files"].items():
        path = source / name
        if not path.resolve().is_relative_to(source.resolve()) or digest(path) != expected:
            raise ValueError(f"Changed evidence in {name}")
    if any(f"{table}.json" not in index["files"] for table in TABLES):
        raise ValueError("Missing evidence table")
    tables = {k: json.loads((source / f"{k}.json").read_bytes()) for k in TABLES}
    return index, tables


def copy_evidence(source: Path, out: Path, index: Row) -> None:
    evidence = out / "evidence"
    evidence.mkdir()
    for name in (*index["files"], "index.json"):
        if "/" not in name and name.endswith((".json", ".csv")):
            copyfile(source / name, evidence / name)
