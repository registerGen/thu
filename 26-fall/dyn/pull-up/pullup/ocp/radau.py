"""Radau basis, symbolic dynamics and Bernstein motion bounds."""

from functools import lru_cache
from math import comb

import casadi as ca
import numpy as np

from pullup.model import BodyParameters, MotionBounds, coefficients

DEGREE = 4
STAGES = ca.collocation_points(DEGREE, "radau")
C, _, B = ca.collocation_coeff(STAGES)
BERNSTEIN = np.linalg.inv(
    [
        [comb(DEGREE, k) * c**k * (1 - c) ** (DEGREE - k) for k in range(DEGREE + 1)]
        for c in [0.0, *STAGES]
    ]
)


@lru_cache(maxsize=4)
def dynamics(body: BodyParameters) -> ca.Function:
    x = ca.SX.sym("x", 8)
    tau_act = ca.SX.sym("tau_act", 3)
    q, omega = x[:4], x[4:]
    mass, gravity = coefficients(body)
    delta = ca.repmat(q, 1, 4) - ca.repmat(q.T, 4, 1)
    omega_rel = omega[1:] - omega[:-1]
    tau_net = tau_act - ca.DM(body.joint_damping_Nms_rad) * omega_rel
    rhs = ca.vertcat(-tau_net[0], tau_net[0] - tau_net[1], tau_net[1] - tau_net[2], tau_net[2])
    rhs -= (ca.DM(mass) * ca.sin(delta)) @ (omega * omega) + ca.DM(gravity) * ca.cos(q)
    return ca.Function(
        "dynamics", [x, tau_act], [ca.vertcat(omega, ca.solve(ca.DM(mass) * ca.cos(delta), rhs))]
    )


def bound_polynomial(
    opt: ca.Opti,
    bounds: MotionBounds,
    stages: list[ca.MX],
    left: ca.MX,
    width: ca.MX,
    start_time: ca.MX,
    count: int,
    angle_guard: float,
    refine: bool,
) -> None:
    angle_limits = bounds.angles_deg
    speed, accel = np.asarray(bounds.speed), np.asarray(bounds.acceleration)
    # Convex hull of the polynomial in Bernstein form also bounds interior extrema.
    transform = BERNSTEIN
    prev = left[4:6, :]
    for k in range(1, DEGREE + 1):
        coeff = sum(
            (float(weight) * v for weight, v in zip(transform[k, 1:], stages)),
            float(transform[k, 0]) * left,
        )
        if refine:
            # Bernstein coefficients of the velocity derivative cover interior acceleration peaks.
            delta_omega = DEGREE * (coeff[4:6, :] - prev)
            prev = coeff[4:6, :]
            da = ca.vertcat(delta_omega, delta_omega[1, :] - delta_omega[0, :])
            accel_width = ca.DM(np.deg2rad(accel * 0.998)) @ width
            opt.subject_to(ca.vec(accel_width - da) >= 0)
            opt.subject_to(ca.vec(accel_width + da) >= 0)
        angles = ca.vertcat(
            coeff[1, :] - coeff[0, :],
            np.pi + coeff[2, :] - coeff[1, :],
            coeff[2, :] - coeff[3, :],
            coeff[2, :] + np.pi / 2,
        )
        opt.subject_to(
            opt.bounded(
                -np.deg2rad(bounds.forearm - angle_guard),
                coeff[0, :] + np.pi / 2,
                np.deg2rad(bounds.forearm - angle_guard),
            )
        )
        speeds = ca.vertcat(coeff[4, :], coeff[5, :], coeff[5, :] - coeff[4, :])
        speed_cap = ca.repmat(ca.DM(np.deg2rad(speed - angle_guard)), 1, count)
        opt.subject_to(opt.bounded(-ca.vec(speed_cap), ca.vec(speeds), ca.vec(speed_cap)))
        inset = np.deg2rad(angle_guard) * (1 - ca.exp(-((start_time / 0.065) ** 2)))
        gap_low = (
            angles - ca.repmat(ca.DM(np.deg2rad(angle_limits[:, 0])), 1, count) - ca.repmat(inset, 4, 1)
        )
        gap_high = (
            ca.repmat(ca.DM(np.deg2rad(angle_limits[:, 1])), 1, count) - angles - ca.repmat(inset, 4, 1)
        )
        # At launch the exact pose has zero first and second derivatives. Check the
        # first interval at the Radau points to avoid artificial strict interior barriers.
        first = 1 if refine and k <= 2 else 0
        if bounds.problem.trunk_lean_min is None:
            gap_low = gap_low[:3, :]
        if bounds.problem.trunk_lean_max is None:
            gap_high = gap_high[:3, :]
        opt.subject_to(ca.vec(gap_low[:, first:]) >= 0)
        opt.subject_to(ca.vec(gap_high[:, first:]) >= 0)


def interval_equation(
    opt: ca.Opti, left: ca.MX, stages: list[ca.MX], j: int, width: ca.MX, rate: ca.MX
) -> None:
    """Match the stage derivative to the dynamics on each physical time interval."""
    polynomial = C[0, j] * left + sum(C[k + 1, j] * v for k, v in enumerate(stages))
    opt.subject_to(polynomial == ca.repmat(width, 8, 1) * rate)


def quadrature(j: int, width: ca.MX, values: ca.MX) -> ca.MX:
    """Integrate the sum of the rows at one Radau stage across all intervals."""
    return B[j] * ca.sum2(width * ca.sum1(values))


def constrain_reversal(opt: ca.Opti, stages: list[ca.MX], n: int) -> None:
    for x in stages:
        hip, elbow = x[2, :] - x[3, :], x[1, :] - x[0, :]
        trough, recovery = round(0.20 * n), round(0.36 * n)
        opt.subject_to(elbow[:, : recovery + 1] <= np.deg2rad(3.5))
        opt.subject_to(hip[:, trough] <= np.deg2rad(-10.0))
        opt.subject_to(hip[:, recovery] >= np.deg2rad(-4.0))
