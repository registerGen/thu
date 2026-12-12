"""Analytic work bound for the standard single pull-up from a resting hang."""

from dataclasses import dataclass
from math import asin, cos, pi, radians

from pullup.model.protocol import settings


@dataclass(frozen=True)
class WorkBound:
    potential_J: float
    upper_arm_min_rad: float
    dissipation_J: float

    @property
    def total_J(self) -> float:
        return self.potential_J + self.dissipation_J


def single_work_bound() -> WorkBound:
    """Bound the energy needed by the first effective shoulder crossing."""
    protocol, bounds = settings(1)
    problem = bounds.problem
    body = problem.body
    l1, l2, l3, _ = body.lengths
    _, m2, m3, m4 = body.masses
    if problem.q0 != (-pi / 2,) * 4 or any(problem.omega0) or l3 / 2 < body.d:
        raise ValueError("The work bound assumes a resting hang with the trunk COM below the shoulder")
    # The upper arm's midpoint rises by at least half the rise of the shoulder.
    height = problem.task.height
    potential = body.g * (m2 / 2 + m3 + m4) * (l1 + l2 + height)

    # q2 is in [-125°, 90°]. At the crossing sin(q2) is positive.
    tilt = radians(bounds.forearm)
    q2_min = asin((height + l1 * cos(tilt)) / l2)
    elbow_turn = q2_min + pi / 2 - tilt
    shoulder_turn = q2_min + pi / 2 - problem.trunk_lean_max
    beta_e, beta_s, _ = body.joint_damping_Nms_rad
    ascent_limit = protocol.first_deadline - protocol.hold
    loss = (beta_e * elbow_turn**2 + beta_s * shoulder_turn**2) / ascent_limit
    return WorkBound(potential, q2_min, loss)
