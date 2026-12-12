"""Sparse flow-map correction for open-loop, piecewise-linear controls."""

import numpy as np
from scipy.integrate import DOP853
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve

from pullup.model import Array, BodyParameters, MotionBounds, derivative
from pullup.records import ProjectedResult, SolverResult

SCALE = np.array([1.0] * 4 + [10.0] * 4)


def propagate(local: Array, dt: Array, body: BodyParameters, caps: Array) -> Array:
    """High-order forward map and endpoint in scaled coordinates (batched intervals)."""
    state = local[:, :8] * SCALE
    left, right = local[:, 8:11] * caps, local[:, 11:14] * caps
    steps = max(1, int(np.ceil(np.max(dt) / 0.003)))
    width = dt[:, None] / steps
    for k in range(steps):
        slopes: list[Array] = []
        for j, c in enumerate(DOP853.C):
            stage = state.copy()
            for a, slope in zip(DOP853.A[j, :j], slopes):
                if a:
                    stage += width * a * slope
            slopes.append(derivative(stage, left + (right - left) * ((k + c) / steps), body))
        state = state + width * np.einsum("j,jik->ik", DOP853.B, slopes)
    return state / SCALE


def flow_jacobian(local: Array, end: Array, dt: Array, body: BodyParameters, caps: Array) -> Array:
    """Batch 14 finite differences per interval for x_left, u_left and u_right."""
    step = 1e-6
    points = local[:, None, :] + step * np.eye(14)[None, :, :]
    flow = propagate(points.reshape(-1, 14), np.repeat(dt, 14), body, caps)
    return (flow.reshape(-1, 14, 8) - end[:, None, :]).transpose(0, 2, 1) / step


def project(result: SolverResult, bounds: MotionBounds) -> ProjectedResult:
    """Correct flow defects with a minimum-norm update, keeping saturated torques fixed."""
    body, caps = bounds.problem.body, np.asarray(bounds.problem.caps)
    x, tau_act_scaled = result["x"] / SCALE, result["tau_act"] / caps
    tau_act_scaled[0] = np.asarray(bounds.initial_tau_act) / caps
    n = len(x) - 1
    dt = np.diff(result["t"])
    max_change = np.asarray(bounds.slew) * dt[:, None] / caps

    # The initial state has no columns. Each row couples adjacent states and
    # the two endpoint torques. Only the nonzero values change across updates.
    base = np.arange(n)
    cols = np.column_stack(
        ((base[:, None] - 1) * 8 + np.arange(8), 8 * n + 3 * base[:, None] + np.arange(6))
    )
    rows = 8 * base[:, None] + np.arange(8)
    r, c = np.broadcast_arrays(rows[:, :, None], cols[:, None, :])
    active = c >= 0
    indices = (np.r_[r[active], rows.ravel()], np.r_[c[active], rows.ravel()])

    # Check after each of at most eight updates. The final forward map is also
    # the reported residual, avoiding a redundant DOP853 pass on convergence.
    updates = 0
    while True:
        local = np.c_[x[:-1], tau_act_scaled[:-1], tau_act_scaled[1:]]
        end = propagate(local, dt, body, caps)
        defect = end - x[1:]
        residual = float(np.abs(defect).max())
        if residual < 3e-14 or updates == 8:
            break
        jac = flow_jacobian(local, end, dt, body, caps)
        data = np.r_[jac[active], -np.ones(8 * n)]
        matrix = coo_matrix((data, indices), shape=(8 * n, 8 * n + 3 * (n + 1))).tocsr()
        free = np.r_[np.ones(8 * n), np.where(np.abs(tau_act_scaled).ravel() < 0.99995, 0.25, 0.0)]
        free[8 * n : 8 * n + 3] = 0.0  # prescribed launch torque
        weighted = matrix.multiply(free).tocsr()
        correction = -free * (weighted.T @ spsolve((weighted @ weighted.T).tocsc(), defect.ravel()))
        x[1:] += correction[: 8 * n].reshape(n, 8)
        proposal = np.clip(tau_act_scaled + correction[8 * n :].reshape(-1, 3), -1, 1)
        for i, delta in enumerate(max_change):
            proposal[i + 1] = np.clip(proposal[i + 1], proposal[i] - delta, proposal[i] + delta)
        tau_act_scaled = proposal
        updates += 1

    # Replay checks the exact physical torque, including non-binary inputs.
    tau_act = tau_act_scaled * caps
    tau_act[0] = bounds.initial_tau_act
    corrected: SolverResult = {**result, "x": x * SCALE, "tau_act": tau_act}
    return ProjectedResult(
        **corrected,
        projection_max_Nm=float(np.abs(tau_act - result["tau_act"]).max()),
        projection_residual=residual,
    )
