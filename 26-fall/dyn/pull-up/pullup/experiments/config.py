"""Explicit search budgets. Settings for the physical task live in pullup.model."""

import json
from dataclasses import asdict, dataclass
from math import isfinite
from pathlib import Path

STARTS = (
    "original",
    "unrestricted_reversal",
    "direct",
    "opposite_reversal",
    "elbow_first",
    "work_derived",
    "perturbed_1",
    "perturbed_2",
)


@dataclass(frozen=True)
class ExperimentConfig:
    profile: str = "default"
    starts: tuple[str, ...] = ("original", "direct", "work_derived")
    work_seed: int = 2
    coarse_s: float = 0.05
    fine_s: float = 0.025
    feasibility_iterations: int = 650
    optimization_iterations: int = 500
    ten_work_spacing_s: tuple[float, ...] = (0.05,)
    smoothing_W: tuple[float, ...] = (4.0,)
    ten_work_iterations: int = 400
    torque_sources: tuple[str, ...] = ("work", "torque")
    hip_origins: tuple[str, ...] = ("free", "minimum")
    tier_iterations: tuple[int, ...] = (320, 500, 320)
    paired_iterations: int = 0

    def __post_init__(self) -> None:
        if self.profile not in ("default", "smoke", "extended", "matched"):
            raise ValueError("unknown study profile")
        if self.profile == "matched" and (
            self.fine_s * 2 != self.coarse_s or len(self.smoothing_W) != 1
        ):
            raise ValueError("matched studies require a halved spacing and one smoothing width")
        if type(self.work_seed) is not int or self.work_seed < 0:
            raise ValueError("work_seed must be a nonnegative integer")
        for key, allowed in (
            ("starts", STARTS),
            ("torque_sources", ("work", "torque")),
            ("hip_origins", ("free", "minimum", "entry")),
        ):
            values = getattr(self, key)
            if (
                not isinstance(values, tuple)
                or not values
                or any(v not in allowed for v in values)
                or len(set(values)) != len(values)
            ):
                raise ValueError(f"invalid {key}")
        if not isinstance(self.tier_iterations, tuple) or len(self.tier_iterations) != 3:
            raise ValueError("ten torque requires two coarse and one fine tier")
        budgets = (
            self.optimization_iterations,
            self.feasibility_iterations,
            self.ten_work_iterations,
            *self.tier_iterations,
        )
        if any(type(v) is not int or v < 2 for v in budgets):
            raise ValueError("iteration budgets must be integers of at least two")
        if type(self.paired_iterations) is not int or self.paired_iterations < 0:
            raise ValueError("paired_iterations must be a nonnegative integer")
        for values in (self.ten_work_spacing_s, self.smoothing_W, (self.coarse_s, self.fine_s)):
            if (
                not isinstance(values, tuple)
                or not values
                or any(type(v) not in (float, int) or not isfinite(v) or v <= 0 for v in values)
                or len(set(values)) != len(values)
            ):
                raise ValueError("expected distinct positive spacings and smoothing widths")
        if self.fine_s > self.coarse_s:
            raise ValueError("fine spacing must be smaller than coarse spacing")


_PROFILES = {
    "default": ExperimentConfig(),
    "matched": ExperimentConfig(profile="matched", hip_origins=("free",)),
    "extended": ExperimentConfig(
        profile="extended",
        starts=STARTS,
        ten_work_spacing_s=(0.05, 0.025),
        smoothing_W=(4.0, 0.8),
        hip_origins=("free", "minimum", "entry"),
        paired_iterations=320,
    ),
    "smoke": ExperimentConfig(profile="smoke", starts=("original",), optimization_iterations=80),
}


def load_config(profile: str | Path) -> ExperimentConfig:
    """A JSON document can override any field of a named profile."""
    if str(profile) in _PROFILES:
        return _PROFILES[str(profile)]
    obj = json.loads(Path(profile).read_text())
    if not isinstance(obj, dict):
        raise ValueError("expected a configuration object")
    name = obj.get("profile", "default")
    if not isinstance(name, str) or name not in _PROFILES:
        raise ValueError("unknown base profile")
    values = asdict(_PROFILES[name])
    for key, value in obj.items():
        if key not in values:
            raise ValueError(f"unknown experiment setting {key}")
        values[key] = tuple(value) if isinstance(value, list) else value
    return ExperimentConfig(**values)
