"""Canonical course constants, phase layout and measured event rules for any N."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy.interpolate import CubicHermiteSpline

from .events import OrderedEvents, Threshold, Window, ordered_windows
from .mechanics import Array, BodyParameters
from .simulation import Trajectory
from .specs import ModelSpec, MotionBounds, MovingBottom, TaskSpec

# Keep the original expressions so the nominal parameters round identically.
# GB/T 17245-2004 Table 6 shares and GB/T 10000-2023 Table 1 lengths.
SHARES = np.array([2 * (1.25 + 0.64), 2 * 2.43, 8.62 + 16.82 + 27.23, 2 * (14.19 + 3.67 + 1.48)])
DAMPING = (0.146, 0.84, 4.8)  # Elbow, shoulder, hip in N·m·s/rad.
BODY = BodyParameters(
    62 * SHARES / SHARES.sum(),
    (1.037 - 0.750, 0.318, 1.687 - (0.445 + 0.469), 0.469 + 0.374),
    1.687 - 1.373,
    joint_damping_Nms_rad=DAMPING,
)
CAPS = (125.0, 160.0, 140.0)
SLEW = (600.0, 800.0, 600.0)
SPEED = (150.0, 240.0, 240.0)
ACCEL = (1500.0, 2400.0, 2400.0)
FOREARM = 35.0
DEADLINE = 3.0
HOLD = 0.10
RISE = 0.02
ELBOW = float(np.deg2rad(5.0))
GRIDS = (0.002, 0.001, 0.0005)
WINDOW = 0.30
DEPTH_ALLOWANCE_M = 1e-7

type Phase = Literal["ascent", "hold", "descent"]


def phase_end_time(durations: Iterable[float]) -> float:
    """Use the scheduled phase durations for the endpoint of a window replay."""
    return sum((float(duration) for duration in durations), 0.0)


def phases(repetitions: int) -> tuple[Phase, ...]:
    if isinstance(repetitions, bool) or not isinstance(repetitions, int) or repetitions < 1:
        raise ValueError("at least one integer repetition required")
    return ("ascent", "hold") + ("descent", "ascent", "hold") * (repetitions - 1)


def top_name(rep: int) -> str:
    return ("first_top", "second_top", "third_top")[rep - 1] if rep <= 3 else f"top_{rep}"


def bottom_name(rep: int) -> str:
    return "bottom" if rep == 1 else f"bottom_{rep}"


@dataclass(frozen=True)
class RepProtocol:
    repetitions: int
    first_deadline: float
    next_deadline: float
    hold: float

    def __post_init__(self) -> None:
        phases(self.repetitions)
        limits = (self.first_deadline, self.next_deadline, self.hold)
        if not np.isfinite(limits).all() or min(limits) <= 0 or self.hold >= min(limits[:2]):
            raise ValueError("each finite positive deadline must exceed the hold")

    @property
    def layout(self) -> tuple[Phase, ...]:
        return phases(self.repetitions)

    def limit(self, rep: int) -> float:
        """Seconds from launch or the preceding hold, using one-based repetition numbers."""
        return self.first_deadline if rep == 1 else self.next_deadline

    def phase_limit(self, index: int) -> float:
        """The descent after a hold belongs to the next repetition."""
        return self.limit(1 + (index + 1) // 3)

    def late(self, rep: int, previous: float, end: float) -> bool:
        deadline = previous + self.limit(rep)
        return bool(end > deadline + 4 * np.spacing(abs(deadline)))

    def check_deadlines(self, sequence: OrderedEvents, *, begin: float = 0.0) -> OrderedEvents:
        previous = begin
        for rep in range(1, self.repetitions + 1):
            key = top_name(rep)
            if key not in sequence.windows:
                break
            completion = sequence.windows[key][1]
            if self.late(rep, previous, completion):
                limit = self.limit(rep)
                reason = (
                    f"first hold completed after {limit:g} s"
                    if rep == 1
                    else f"{key} completed more than {limit:g} s after the previous hold"
                )
                return OrderedEvents(sequence.windows, reason)
            previous = completion
        return sequence

    def scan(
        self, top: Threshold, bottom: tuple[Threshold, ...], begin: float, end: float
    ) -> OrderedEvents:
        windows = []
        for rep in range(1, self.repetitions + 1):
            if rep > 1:
                windows.append(Window(bottom_name(rep - 1), bottom))
            windows.append(Window(top_name(rep), (top,), self.hold))
        return self.check_deadlines(ordered_windows(windows, begin, end), begin=begin)

    def measured_events(
        self,
        run: Trajectory,
        *,
        bottom: MovingBottom,
        height: float = TaskSpec.height,
    ) -> OrderedEvents:
        times, q = run.times, run.q
        y_b, y_dot_b = run.shoulder_height, run.shoulder_vertical_velocity
        bottom_height = -sum(run.parameters.lengths[:2]) + bottom.max_rise_above_hang
        top = Threshold(CubicHermiteSpline(times, y_b - height, y_dot_b), strict=True)
        low = Threshold(CubicHermiteSpline(times, bottom_height - y_b, -y_dot_b))
        elbow = Threshold(
            CubicHermiteSpline(times, bottom.elbow_tolerance - (q[:, 1] - q[:, 0]), -run.omega_rel[:, 0])
        )
        return self.scan(top, (elbow, low), float(times[0]), float(times[-1]))

    def _check_durations(self, durations: Array) -> None:
        if (
            durations.shape != (len(self.layout),)
            or not np.isfinite(durations).all()
            or np.any(durations <= 0.0)
        ):
            raise ValueError("expected positive finite durations for each phase")

    def planned_clocks_fit(self, durations: Array) -> bool:
        self._check_durations(durations)
        holds = [i for i, p in enumerate(self.layout) if p == "hold"]
        if not np.allclose(durations[holds], self.hold, rtol=0.0, atol=1e-12):
            return False
        begin = 0
        for index, end in enumerate(holds):
            limit = self.limit(index + 1)
            if sum(durations[begin : end + 1]) > limit + 1e-12:
                return False
            begin = end + 1
        return True

    def mesh(self, durations: Array, spacing: float) -> list[int]:
        self._check_durations(durations)
        if not np.isfinite(spacing) or spacing <= 0.0:
            raise ValueError("expected positive finite mesh spacing")
        hold_step = 0.01 if spacing <= 0.025 else 0.02
        return [
            int(np.ceil(self.hold / hold_step))
            if p == "hold"
            else int(
                np.ceil(
                    min(
                        float(d) * 1.20 + 0.03,
                        self.phase_limit(i) - self.hold,
                    )
                    / spacing
                )
            )
            for i, (d, p) in enumerate(zip(durations, self.layout, strict=True))
        ]

    def assess_mesh(
        self, t: Array, durations: Array, counts: list[int], spacing: float
    ) -> tuple[bool, Array]:
        self._check_durations(durations)
        if (
            len(counts) != len(self.layout)
            or min(counts) < 1
            or len(t) != 1 + sum(counts)
            or not np.isfinite(spacing)
            or spacing <= 0.0
        ):
            raise ValueError("phase mesh and saved knots disagree")
        dt = np.diff(t)
        if t[0] != 0.0 or not np.isfinite(t).all() or np.any(dt <= 0.0):
            raise ValueError("invalid physical knot times")
        edges = np.r_[0, np.cumsum(counts)]
        if not np.allclose(np.diff(t[edges]), durations, rtol=0.0, atol=1e-12):
            raise ValueError("phase durations disagree with saved knots")
        maximum = np.array([max(dt[a:b]) for a, b in zip(edges[:-1], edges[1:], strict=True)])
        limits = np.array(
            [(0.01 if spacing <= 0.025 else 0.02) if p == "hold" else spacing for p in self.layout]
        )
        return bool(np.all(maximum <= limits + 1e-12)), maximum

    def grow(self, durations: Array, counts: list[int], maximum: Array, spacing: float) -> list[int]:
        sized = self.mesh(durations, spacing)
        return [
            max(sized[i], k) if p != "hold" and maximum[i] > spacing + 1e-12 else k
            for i, (k, p) in enumerate(zip(counts, self.layout, strict=True))
        ]

    def measured_phases(
        self, events: dict[str, tuple[float, float]], begin: float = 0.0
    ) -> list[tuple[str, float, float]]:
        rows = []
        previous = begin
        for rep in range(1, self.repetitions + 1):
            if rep > 1:
                bottom = events[bottom_name(rep - 1)][1]
                label = "descent_to_first_bottom" if rep == 2 else f"descent_to_bottom_{rep - 1}"
                rows.append((label, previous, bottom))
                previous = bottom
            top = events[top_name(rep)][1]
            label = (
                ("first_ascent_and_hold", "second_ascent_and_hold")[rep - 1]
                if rep <= 2
                else f"ascent_{rep}_and_hold"
            )
            rows.append((label, previous, top))
            previous = top
        rows.append(("whole_motion", begin, previous))
        return rows


def settings(repetitions: int) -> tuple[RepProtocol, MotionBounds]:
    """Use one definition of the moving bottom and deadlines for all studies."""
    protocol = RepProtocol(repetitions, DEADLINE, DEADLINE, HOLD)
    bottom = MovingBottom(RISE, ELBOW)
    task = TaskSpec(repetitions, HOLD, bottom)
    problem = ModelSpec(
        BODY,
        task,
        CAPS,
        DEADLINE * repetitions,
        low=tuple(np.deg2rad([0, -165, -45])),
        high=tuple(np.deg2rad([145, 0, 18])),
        trunk_lean_min=-np.deg2rad(25),
        trunk_lean_max=np.deg2rad(25),
    )
    return protocol, MotionBounds(problem, SLEW, SPEED, ACCEL, FOREARM)


PROTOCOL, BOUNDS = settings(1)
PROBLEM = BOUNDS.problem
HORIZON = PROBLEM.horizon
