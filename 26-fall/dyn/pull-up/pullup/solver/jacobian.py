"""Build CasADi's constraint function in local and cross-interval row blocks."""

from hashlib import sha256

import casadi as ca
import numpy as np


def constraint_function(opt: ca.Opti) -> ca.Function:
    """Canonical inputs remove Opti's per-instance variable names from the key."""
    x = ca.MX.sym("x", opt.nx)
    p = ca.MX.sym("p", opt.np)
    original = ca.Function("constraints", [opt.x, opt.p], [opt.g])
    outputs = original.call([x, p], True, False)
    return ca.Function("constraints", [x, p], outputs)


def block_jacobian(constraints: ca.Function) -> ca.Function:
    """Keep long event rows from increasing AD work on all Radau constraints.

    Differentiate the same scalar expressions in the original forward mode.
    Restore row order before IPOPT sees the constraint values and Jacobian.
    """
    x, p = constraints.sx_in()
    g = constraints(x, p)
    pointers, _ = ca.jacobian_sparsity(g, x).get_crs()
    # Sparse coloring needs at least as many directions as the widest row.
    # Each local row touches only a few dozen variables. Event rows can span
    # thousands. The threshold affects construction cost only.
    wide = np.diff(pointers) > 64
    groups = [np.flatnonzero(mask) for mask in (~wide, wide) if mask.any()]
    parts = [ca.jacobian(g[rows], x, {"allow_reverse": False}) for rows in groups]
    order = np.argsort(np.concatenate(groups))
    jac = ca.vertcat(*parts)[order, :]
    return ca.Function("nlp_jac_g", [x, p], [g, jac], ["x", "p"], ["g", "jac_g_x"])


class ConstraintCache:
    """At most one derivative function, retaining no optimizer or prior solution."""

    def __init__(self) -> None:
        self._key: bytes | None = None
        self._function: ca.Function | None = None

    def get(self, opt: ca.Opti) -> ca.Function:
        constraints = constraint_function(opt)
        key = sha256(constraints.serialize().encode()).digest()
        if self._function is None or self._key != key:
            self._function = None
            self._function = block_jacobian(constraints)
            self._key = key
        return self._function
