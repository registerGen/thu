"""Atomic run artifacts and a stable control interchange format."""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import mkstemp
from typing import TYPE_CHECKING, BinaryIO

import numpy as np

if TYPE_CHECKING:
    from pullup.model import Array, MomentCurve
    from pullup.records import FrozenReference

REFERENCE_ROOT = Path(__file__).resolve().parents[2] / "references"
CONTROL_HEADER = "time_s,elbow_Nm,shoulder_Nm,hip_Nm"


def _encode(value: object) -> object:
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, Path):
        return str(value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        from pullup.model import MotionBounds

        record = dataclasses.asdict(value)
        if isinstance(value, MotionBounds):
            # Preserve the task schema included in every published control digest.
            record["initial_moments"] = record.pop("initial_tau_act")
            problem = record["problem"]
            problem["theta0"] = problem.pop("q0")
        return record
    raise TypeError(f"Cannot serialize {type(value)}")


def fingerprint(obj: object) -> str:
    blob = json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":"), default=_encode)
    return hashlib.sha256(blob.encode()).hexdigest()


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_references(base: Path = REFERENCE_ROOT) -> dict[str, dict[str, FrozenReference]]:
    """Check even externally supplied references against the packaged checksum."""
    raw = (base / "references.json").read_bytes()
    expected = (REFERENCE_ROOT / "references.sha256").read_text().strip()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Frozen reference manifest digest mismatch")
    return json.loads(raw)["studies"]


@contextmanager
def atomic(path: Path) -> Iterator[BinaryIO]:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = mkstemp(dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            yield stream
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def data(path: Path, obj: object) -> None:
    text = json.dumps(obj, indent=2, default=_encode, allow_nan=False) + "\n"
    with atomic(path) as stream:
        stream.write(text.encode())


def save_npz(path: Path, **arrays: Array) -> None:
    with atomic(path) as stream:
        np.savez(stream, allow_pickle=False, **arrays)


def write_control(path: Path, curve: MomentCurve) -> str:
    with atomic(path) as stream:
        np.savetxt(
            stream,
            np.column_stack((curve.times, curve.nodes)),
            delimiter=",",
            comments="",
            header=CONTROL_HEADER,
        )
    return digest(path)


def read_control(path: Path) -> tuple[MomentCurve, str]:
    from pullup.model import MomentCurve

    content = path.read_bytes()
    source = io.BytesIO(content)
    if source.readline().strip() != CONTROL_HEADER.encode():
        raise ValueError(f"Invalid torque columns in {path}")
    rows = np.loadtxt(source, delimiter=",", ndmin=2)
    if rows.shape[1] != 4 or len(rows) < 2 or not np.isfinite(rows).all():
        raise ValueError(f"Expected finite time and three torques in {path}")
    return MomentCurve(rows[:, 0], rows[:, 1:]), hashlib.sha256(content).hexdigest()
