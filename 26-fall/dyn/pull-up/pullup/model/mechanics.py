"""Four uniform rods in SI units. Angles are absolute, counterclockwise from +x."""

from dataclasses import dataclass
from functools import lru_cache
from typing import NamedTuple, TypeAlias

import numpy as np
from numpy.typing import ArrayLike, NDArray

Array: TypeAlias = NDArray[np.float64]


def vector(value: ArrayLike, size: int, name: str) -> Array:
    arr = np.asarray(value, dtype=float)
    if arr.shape != (size,) or not np.isfinite(arr).all():
        raise ValueError(f"{name} must contain {size} finite scalars")
    return arr


@dataclass(frozen=True, init=False)
class BodyParameters:
    masses: tuple[float, ...]
    lengths: tuple[float, ...]
    d: float
    g: float
    leg_com_m: float | None
    leg_inertia_kgm2: float | None
    joint_damping_Nms_rad: tuple[float, float, float]

    def __init__(
        self,
        masses: ArrayLike,
        lengths: ArrayLike,
        d: float,
        g: float = 9.81,
        *,
        joint_damping_Nms_rad: tuple[float, float, float],
        leg_com_m: float | None = None,
        leg_inertia_kgm2: float | None = None,
    ) -> None:
        m = vector(masses, 4, "masses")
        link_lengths = vector(lengths, 4, "lengths")
        if np.any(m <= 0) or np.any(link_lengths <= 0):
            raise ValueError("masses and lengths must be positive")
        if not 0 <= d <= link_lengths[2] or not np.isfinite(g) or g < 0:
            raise ValueError("require 0 <= d <= trunk length and finite g >= 0")
        if leg_com_m is not None and not 0 <= leg_com_m <= link_lengths[3]:
            raise ValueError("leg COM must lie on the leg")
        if leg_inertia_kgm2 is not None and not (np.isfinite(leg_inertia_kgm2) and leg_inertia_kgm2 > 0):
            raise ValueError("leg inertia must be finite and positive")
        if any(
            isinstance(b, (bool, np.bool_)) or not isinstance(b, (int, float, np.integer, np.floating))
            for b in joint_damping_Nms_rad
        ):
            raise ValueError("joint damping coefficients must be real numbers")
        damping = vector(joint_damping_Nms_rad, 3, "joint_damping_Nms_rad")
        if np.any(damping <= 0):
            raise ValueError("joint damping coefficients must be positive")
        object.__setattr__(self, "joint_damping_Nms_rad", tuple(map(float, damping)))
        object.__setattr__(self, "leg_com_m", leg_com_m)
        object.__setattr__(self, "leg_inertia_kgm2", leg_inertia_kgm2)
        object.__setattr__(self, "masses", tuple(map(float, m)))
        object.__setattr__(self, "lengths", tuple(map(float, link_lengths)))
        object.__setattr__(self, "d", float(d))
        object.__setattr__(self, "g", float(g))

    @property
    def leg_center_m(self) -> float:
        return self.lengths[3] / 2 if self.leg_com_m is None else self.leg_com_m

    @property
    def leg_centroidal_inertia(self) -> float:
        return (
            self.masses[3] * self.lengths[3] ** 2 / 12
            if self.leg_inertia_kgm2 is None
            else self.leg_inertia_kgm2
        )


class Positions(NamedTuple):
    O: Array  # noqa: E741 - fixed pin O in the course diagram
    A: Array
    B: Array
    C: Array
    D: Array
    E: Array


def generalized_forces(tau: Array) -> Array:
    """Map bilateral internal torques to absolute rod coordinates via D.T."""
    if tau.ndim == 1:
        tau_e, tau_s, tau_h = tau
        return np.array([-tau_e, tau_e - tau_s, tau_s - tau_h, tau_h])
    tau_e, tau_s, tau_h = np.moveaxis(tau, -1, 0)
    return np.stack((-tau_e, tau_e - tau_s, tau_s - tau_h, tau_h), axis=-1)


def relative_rates(omega: Array) -> Array:
    """Distal minus proximal velocity, even at the hip."""
    return omega[..., 1:] - omega[..., :-1]


def joint_power(tau_act: Array, omega: Array) -> Array:
    omega_rel = relative_rates(omega)
    return tau_act * omega_rel


def passive_moments(omega: Array, body: BodyParameters) -> Array:
    """Bilateral passive moments in elbow, shoulder and hip order."""
    omega_rel = relative_rates(omega)
    return -omega_rel * body.joint_damping_Nms_rad


def net_moments(tau_act: Array, omega: Array, body: BodyParameters) -> Array:
    tau_damp = passive_moments(omega, body)
    return tau_act + tau_damp


def dissipated_power(omega: Array, body: BodyParameters) -> Array:
    return np.square(relative_rates(omega)) * body.joint_damping_Nms_rad


class PullUpModel:
    """Planar open serial chain of four body rods pinned at the bar.

    The shoulder attaches at an offset along the trunk.

    H maps the four unit vectors to their respective link COM positions.
    S = H.T diag(m) H gives both the mass and velocity coupling terms.
    """

    def __init__(self, parameters: BodyParameters) -> None:
        self._parameters: BodyParameters = parameters
        l1, l2, l3, _ = parameters.lengths
        d = parameters.d
        masses = np.asarray(parameters.masses)
        h_com = np.array(
            [
                [l1 / 2, 0, 0, 0],
                [l1, l2 / 2, 0, 0],
                [l1, l2, l3 / 2 - d, 0],
                [l1, l2, l3 - d, parameters.leg_center_m],
            ]
        )
        self._s: Array = h_com.T @ (masses[:, None] * h_com)
        self._gravity: Array = parameters.g * (masses @ h_com)
        inertia = masses * np.square(parameters.lengths) / 12
        inertia[3] = parameters.leg_centroidal_inertia
        self._inertia: Array = np.diag(inertia)

    @property
    def parameters(self) -> BodyParameters:
        return self._parameters

    def joint_positions(self, q: ArrayLike) -> Positions:
        q = vector(q, 4, "q")
        directions = np.column_stack((np.cos(q), np.sin(q)))
        oa, ab, cd, de = directions * np.asarray(self.parameters.lengths)[:, None]
        r_b = oa + ab
        r_c = r_b - self.parameters.d * directions[2]
        r_d = r_c + cd
        return Positions(np.zeros(2), oa, r_b, r_c, r_d, r_d + de)

    def mass_matrix(self, q: ArrayLike) -> Array:
        q = vector(q, 4, "q")
        return self._mass(q[:, None] - q)

    def _mass(self, delta: Array) -> Array:
        return self._s * np.cos(delta) + self._inertia

    def bias_terms(self, q: ArrayLike, omega: ArrayLike) -> tuple[Array, Array]:
        """Velocity and gravity terms on the left of M(q) q'' + C + G = Q."""
        q = vector(q, 4, "q")
        omega = vector(omega, 4, "omega")
        return self._bias(q, omega, q[:, None] - q)

    def _bias(self, q: Array, omega: Array, delta: Array) -> tuple[Array, Array]:
        return (self._s * np.sin(delta)) @ np.square(omega), self._gravity * np.cos(q)

    def angular_acceleration(self, q: ArrayLike, omega: ArrayLike, tau_act: ArrayLike) -> Array:
        return self._acceleration(
            vector(q, 4, "q"), vector(omega, 4, "omega"), vector(tau_act, 3, "tau_act")
        )

    def _acceleration(self, q: Array, omega: Array, tau_act: Array) -> Array:
        """Integrator kernel. The caller has already validated states and controls."""
        delta = q[:, None] - q
        velocity_term, gravity = self._bias(q, omega, delta)
        tau_net = net_moments(tau_act, omega, self.parameters)
        return np.asarray(
            np.linalg.solve(
                self._mass(delta),
                generalized_forces(tau_net) - velocity_term - gravity,
            ),
            dtype=np.float64,
        )

    def mechanical_energy(self, q: ArrayLike, omega: ArrayLike) -> float:
        q = vector(q, 4, "q")
        omega = vector(omega, 4, "omega")
        return float(0.5 * omega @ self.mass_matrix(q) @ omega + self._gravity @ np.sin(q))


@lru_cache(maxsize=16)
def coefficients(body: BodyParameters) -> tuple[Array, Array]:
    model = PullUpModel(body)
    zero = np.zeros(4)
    mass, gravity = model.mass_matrix(zero), model.bias_terms(zero, zero)[1]
    mass.flags.writeable = gravity.flags.writeable = False
    return mass, gravity


def derivative(state: Array, tau_act: Array, body: BodyParameters) -> Array:
    """Batched state derivatives. Augmented states carry total or per-joint work."""
    if state.ndim != 2 or state.shape[1] not in (8, 9, 17) or tau_act.shape != (len(state), 3):
        raise ValueError("expected matching batches of states (8, 9 or 17) and torques (3)")
    coeff, gravity = coefficients(body)
    q, omega = state[:, :4], state[:, 4:8]
    diff = q[:, :, None] - q[:, None, :]
    matrix = coeff * np.cos(diff)
    tau_net = net_moments(tau_act, omega, body)
    forces = generalized_forces(tau_net)
    velocity_term = (coeff * np.sin(diff)) @ np.square(omega)[:, :, None]
    rhs = forces - gravity * np.cos(q) - velocity_term[:, :, 0]
    omega_dot = np.asarray(np.linalg.solve(matrix, rhs[:, :, None])[:, :, 0], dtype=np.float64)
    if state.shape[1] == 9:
        positive_power = np.maximum(joint_power(tau_act, omega), 0.0).sum(axis=1)
        return np.column_stack((omega, omega_dot, positive_power))
    if state.shape[1] == 17:
        power = joint_power(tau_act, omega)
        columns = (omega, omega_dot, np.maximum(power, 0.0), np.minimum(power, 0.0))
        return np.column_stack((*columns, dissipated_power(omega, body)))
    return np.column_stack((omega, omega_dot))


def anatomical_angles(q: ArrayLike) -> Array:
    """Radians. With positive elbow flexion the anatomical anterior points toward -x."""
    q = np.asarray(q)
    return np.stack(
        (
            q[..., 1] - q[..., 0],
            np.pi + q[..., 2] - q[..., 1],
            q[..., 2] - q[..., 3],
            q[..., 2] + np.pi / 2,
        ),
        axis=-1,
    )


ANATOMICAL_NAMES = ("elbow_flexion", "arm_elevation", "hip_flexion", "trunk_lean")


def arm_components(v: Array) -> Array:
    return np.column_stack((v[:, 0], v[:, 1], v[:, 1] - v[:, 0]))
