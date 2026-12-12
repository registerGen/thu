"""Mesh and numerical margins, separate from the physical replay limits."""

from dataclasses import dataclass

import numpy as np

from pullup.model.protocol import RepProtocol
from pullup.records import PhaseGuess, SolveMode


@dataclass(frozen=True)
class MeshSpec:
    """The guard resolution may differ from the actual interval width limit."""

    counts: tuple[int, ...]
    spacing: float
    guard_mesh: bool = False
    reserve_clock: bool = False
    width_limit_s: float | None = None
    polish: bool = False

    @classmethod
    def resolve(
        cls,
        protocol: RepProtocol,
        guess: PhaseGuess | None,
        spacing: float,
        mesh_counts: list[int] | None = None,
        *,
        guard_mesh: bool = False,
        reserve_clock: bool = False,
        width_limit_s: float | None = None,
        polish: bool = False,
    ) -> MeshSpec:
        if not np.isfinite(spacing) or spacing <= 0:
            raise ValueError("expected positive finite mesh spacing")
        if mesh_counts is None:
            if protocol.repetitions == 1:
                mesh_counts = [
                    int(np.ceil((protocol.first_deadline - protocol.hold) / spacing)),
                    int(np.ceil(protocol.hold / (0.01 if spacing <= 0.025 else 0.02))),
                ]
            elif guess is not None:
                mesh_counts = protocol.mesh(guess.durations, spacing)
            else:
                raise ValueError("missing continuous warm start")
        if len(mesh_counts) != len(protocol.layout) or any(
            isinstance(k, bool) or not isinstance(k, (int, np.integer)) or k < 1 for k in mesh_counts
        ):
            raise ValueError("expected a positive integer interval count per phase")
        if width_limit_s is not None and (not np.isfinite(width_limit_s) or width_limit_s <= 0):
            raise ValueError("invalid mesh width limit")
        if polish and protocol.repetitions != 1:
            raise ValueError("polish guards are defined only for a single ascent")
        return cls(
            tuple(map(int, mesh_counts)), spacing, guard_mesh, reserve_clock, width_limit_s, polish
        )

    @property
    def single(self) -> bool:
        return len(self.counts) == 2

    @property
    def fine(self) -> bool:
        return self.spacing <= 0.025

    def smoothing(self, override: float | None) -> float:
        if override is not None:
            if not np.isfinite(override) or override <= 0:
                raise ValueError("work smoothing must be positive")
            return override
        return 0.12 if self.polish else (0.8 if self.fine else 4.0)

    @property
    def angle_guard(self) -> float:
        if self.polish:
            return 0.012
        return 0.08 if self.fine else (0.35 if self.single else 0.23)

    def clearance(self, mode: SolveMode) -> float:
        if mode == "feasible":
            return 0.004 if self.single else 0.002
        if self.single:
            return 0.00004 if self.polish else (0.00015 if self.fine else 0.0006)
        return 0.0002 if self.fine else 0.00065

    @property
    def accel_factor(self) -> float:
        return 0.999 if self.polish else 0.995

    @property
    def slew_factor(self) -> float:
        return 0.9999 if self.polish else 0.999

    def clock_reserve(self, mode: SolveMode) -> float:
        """Next-completion reserve in seconds. The first deadline has no reserve."""
        if self.single or (mode == "feasible" and not self.fine and not self.reserve_clock):
            return 0.0
        return 0.025
