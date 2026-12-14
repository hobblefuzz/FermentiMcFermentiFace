"""A small linear-program solver (dense two-phase simplex, Bland's rule).

    minimise  c·x
    subject   A_ub x <= b_ub,  A_eq x = b_eq,  0 <= x <= upper

Meant for the brewing-water blends (sake/water.py): a few dozen variables
and rows. Exact up to floating point, no dependencies, easy to port.
"""

from __future__ import annotations

EPS = 1e-9


class Infeasible(Exception):
    pass


def _pivot(T: list[list[float]], basis: list[int], r: int, k: int):
    row = T[r]
    p = row[k]
    for j in range(len(row)):
        row[j] /= p
    for i, other in enumerate(T):
        if i != r:
            f = other[k]
            if abs(f) > 1e-15:
                for j in range(len(other)):
                    other[j] -= f * row[j]
    basis[r] = k


def _optimise(T, basis, cost, allowed):
    """Minimise cost·x over the tableau (rows in canonical form for basis)."""
    m = len(T)
    rhs = len(T[0]) - 1
    while True:
        # reduced costs d_j = c_j - c_B · column j; Bland: first improving column
        k = None
        for j in allowed:
            d = cost[j] - sum(cost[basis[i]] * T[i][j] for i in range(m))
            if d < -EPS:
                k = j
                break
        if k is None:
            return
        r, best = None, None
        for i in range(m):
            a = T[i][k]
            if a > EPS:
                q = T[i][rhs] / a
                if best is None or q < best - EPS or (abs(q - best) <= EPS and basis[i] < basis[r]):
                    r, best = i, q
        if r is None:
            raise ValueError("unbounded")
        _pivot(T, basis, r, k)


def solve(c, A_ub=(), b_ub=(), A_eq=(), b_eq=(), upper=None) -> tuple[list[float], float]:
    """(x, c·x) of an optimal solution; raises Infeasible."""
    n = len(c)
    rows = [(list(map(float, a)), float(b), "le") for a, b in zip(A_ub, b_ub)]
    rows += [(list(map(float, a)), float(b), "eq") for a, b in zip(A_eq, b_eq)]
    for j, u in enumerate(upper or []):
        if u is not None:
            rows.append(([1.0 if i == j else 0.0 for i in range(n)], float(u), "le"))
    m = len(rows)
    n_slack = sum(1 for _, _, kind in rows if kind == "le")
    n_cols = n + n_slack + m                      # originals, slacks, one artificial per row (used or not)
    T, basis, art = [], [], []
    s = n
    for i, (a, b, kind) in enumerate(rows):
        line = a + [0.0] * (n_cols - n) + [b]
        if kind == "le":
            line[s] = 1.0
            slack_col, s = s, s + 1
        if line[-1] < 0:                          # keep the right-hand side >= 0
            line = [-v for v in line]
        if kind == "le" and line[slack_col] > 0:  # the slack can start in the basis
            basis.append(slack_col)
        else:
            col = n + n_slack + i
            line[col] = 1.0
            basis.append(col)
            art.append(col)
        T.append(line)

    if art:                                       # phase 1: drive the artificials to zero
        cost1 = [0.0] * n_cols
        for col in art:
            cost1[col] = 1.0
        _optimise(T, basis, cost1, range(n_cols))
        if sum(T[i][-1] for i in range(m) if basis[i] in art) > 1e-7:
            raise Infeasible
        for i in range(m):                        # pivot leftover (zero) artificials out
            if basis[i] in art:
                k = next((j for j in range(n + n_slack) if abs(T[i][j]) > EPS), None)
                if k is not None:
                    _pivot(T, basis, i, k)
    allowed = range(n + n_slack)
    cost = list(map(float, c)) + [0.0] * (n_cols - n)
    _optimise(T, basis, cost, allowed)
    x = [0.0] * n_cols
    for i, b in enumerate(basis):
        x[b] = T[i][-1]
    x = [max(0.0, v) for v in x[:n]]
    return x, sum(ci * xi for ci, xi in zip(c, x))
