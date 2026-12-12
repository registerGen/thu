"""Structures exchanged between collocation, projection and continuous replay."""

from collections.abc import Callable
from typing import Any, Literal, NamedTuple, NotRequired, TypedDict

from pullup.model import Array, Trajectory

type SolveMode = Literal["feasible", "work", "torque"]


class PhaseGuess(NamedTuple):
    durations: Array
    t: Array
    x: Array
    tau_act: Array

    def storage_arrays(self) -> dict[str, Array]:
        """Keep the original NPZ keys and per-array provenance hashes."""
        return dict(durations=self.durations, t=self.t, x=self.x, u=self.tau_act)


class ControlGuess(TypedDict):
    t: Array
    x: Array
    tau_act: Array
    ascent: float


class SolverResult(ControlGuess):
    iterations: int
    status: str
    transcription_cost: float
    primal_residual: float
    dual_residual: float
    max_step: float


class ProjectedResult(SolverResult):
    projection_max_Nm: float
    projection_residual: float


class Extremum(TypedDict):
    unit: str
    minimum: float
    maximum: float
    minimum_time_s: float
    maximum_time_s: float
    lower_margin: float
    upper_margin: float


type Extrema = dict[str, Extremum]
type CompletionRule = Callable[[Trajectory], tuple[float | None, float] | None]


class ReplayStatus(TypedDict):
    step_s: float
    feasible: bool
    reason: str


class CostMetrics(TypedDict):
    completion_s: float
    hold_start_s: float | None
    work_J: float
    torque2: float


class MeasuredReplay(ReplayStatus, CostMetrics):
    prefix_extrema: Extrema
    saved_control_extrema: Extrema
    per_joint_positive_J: list[float]
    per_joint_negative_J: list[float]
    energy_change_J: float
    dissipated_J: float
    per_joint_dissipated_J: list[float]
    energy_residual_J: float
    peak_Nm: list[float]
    torque_margin_Nm: list[float]
    extrema_deg: dict[str, list[float]]
    margins_deg: dict[str, list[float]]
    min_angle_margin_deg: float


type Replay = MeasuredReplay | ReplayStatus


class VerificationStatus(ReplayStatus):
    verified: bool
    grids: list[Replay]


class MeasuredVerification(MeasuredReplay):
    verified: bool
    grids: list[Replay]


type Verification = MeasuredVerification | VerificationStatus


class ControlGrid(TypedDict):
    step_s: float
    events: dict[str, tuple[float, float]]
    physical: bool
    reason: str
    work_J: float | None
    torque2: float | None
    dissipated_J: NotRequired[float | None]
    energy_residual_J: NotRequired[float | None]


class FrozenReference(TypedDict):
    task_sha256: str
    stage: dict[str, Any]
    reference: str
    sha256: str
    grids: list[ControlGrid]


class Measurement(TypedDict):
    task_sha256: str
    repetitions: int
    sha256: str
    physical: bool
    reason: str
    grids: list[ControlGrid]
    verification_s: float
    export_s: NotRequired[float]
    pose_sha256: NotRequired[str]


class GridCheck(TypedDict):
    step_s: float
    passed: bool
    event_error_s: float
    cost_delta: dict[str, float]


class Comparison(TypedDict):
    baseline: float
    candidate: float
    delta_pct: float
    exact_controls: bool
    grids: list[GridCheck]
    rod_angle_errors_deg: list[float]
    common_end_s: float
    strict: bool
    quality: bool


class ComparisonReport(TypedDict):
    gate: str
    studies: dict[str, Comparison]
    passed: bool
