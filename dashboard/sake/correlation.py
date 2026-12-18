"""Correlation of two quantities over several batches (one value per batch),
for the Analysis view. Exploratory: a correlation says nothing about cause.

  ranks       average ranks, ties share their mean rank
  pearson     r of the values; spearman = pearson of the ranks
  ci          95 % interval by Fisher's z: SE 1/sqrt(n-3) for Pearson,
              sqrt(1.06/(n-3)) for Spearman (Fieller, Hartley & Pearson
              1957); one control variable takes one more degree of freedom
  p_perm      two-sided permutation test: every order of y for n <= 8, else
              random orders (seeded, so the same data give the same p);
              p = (hits + 1) / (orders + 1) for the random ones
  p_t         two-sided p from the t-distribution, t = r sqrt(df / (1 - r²)),
              df = n - 2 (as scipy's pearsonr / spearmanr): for the matrix,
              where many pairs need a fine p fast
  partial     correlation of x and y with z taken out: the residuals of x and
              y after a straight line on z (ranks first for Spearman)
  bh          Benjamini-Hochberg q-values for several tests
  strength    words after Cohen (1988): below .1 none, .3 weak, .5 moderate,
              else strong

No library beyond the standard one.
"""

from __future__ import annotations

import itertools
import math
import random

MIN_N = 5            # below this no coefficient is given
FEW_N = 10           # below this the interval is wide: say so
METHODS = ("spearman", "pearson")
EXACT_MAX = 8        # n up to this: every permutation (8! = 40320)
PERMS = 10000        # random permutations beyond EXACT_MAX
SEED = 20261218


def ranks(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    out = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        r = (i + j) / 2 + 1
        for k in range(i, j + 1):
            out[order[k]] = r
        i = j + 1
    return out


def _centre(v: list[float]) -> list[float]:
    m = sum(v) / len(v)
    return [x - m for x in v]


def pearson(x: list[float], y: list[float]) -> float | None:
    """r, or None when one of them does not vary."""
    if len(x) < 2:
        return None
    cx, cy = _centre(x), _centre(y)
    sxx, syy = sum(a * a for a in cx), sum(b * b for b in cy)
    if sxx <= 1e-12 or syy <= 1e-12:
        return None
    return max(-1.0, min(1.0, sum(a * b for a, b in zip(cx, cy)) / math.sqrt(sxx * syy)))


def spearman(x, y):
    return pearson(ranks(x), ranks(y))


def coef(x, y, method="spearman"):
    return spearman(x, y) if method == "spearman" else pearson(x, y)


def ci(r: float | None, n: int, method="spearman", controls: int = 0) -> tuple[float, float] | None:
    df = n - 3 - controls
    if r is None or df <= 0:
        return None
    z = math.atanh(max(-0.999999, min(0.999999, r)))
    se = math.sqrt((1.06 if method == "spearman" else 1.0) / df)
    return math.tanh(z - 1.959964 * se), math.tanh(z + 1.959964 * se)


def p_perm(x: list[float], y: list[float], method="spearman", perms: int = PERMS, seed: int = SEED) -> float | None:
    """Two-sided p of the coefficient by permuting y against x."""
    n = len(x)
    if method == "spearman":
        x, y = ranks(x), ranks(y)
    cx, cy = _centre(x), _centre(y)
    obs = sum(a * b for a, b in zip(cx, cy))
    if sum(a * a for a in cx) <= 1e-12 or sum(b * b for b in cy) <= 1e-12:
        return None
    tol = abs(obs) - 1e-9 * (1 + abs(obs))
    if n <= EXACT_MAX:
        hits = total = 0
        for p in itertools.permutations(cy):
            total += 1
            if abs(sum(a * b for a, b in zip(cx, p))) >= tol:
                hits += 1
        return hits / total
    rng, v, hits = random.Random(seed), list(cy), 0
    for _ in range(perms):
        rng.shuffle(v)
        if abs(sum(a * b for a, b in zip(cx, v))) >= tol:
            hits += 1
    return (hits + 1) / (perms + 1)


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction of the incomplete beta function (Lentz)."""
    tiny, c, d = 1e-300, 1.0, 1 - (a + b) * x / (a + 1)
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        for aa in (m * (b - m) * x / ((a - 1 + 2 * m) * (a + 2 * m)),
                   -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 1 + 2 * m))):
            d = 1 + aa * d
            d = 1 / (d if abs(d) > tiny else tiny)
            c = 1 + aa / c
            c = c if abs(c) > tiny else tiny
            h *= d * c
        if abs(d * c - 1) < 3e-14:
            break
    return h


def _ibeta(a: float, b: float, x: float) -> float:
    """Regularised incomplete beta I_x(a, b)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1 - math.exp(lbt) * _betacf(b, a, 1 - x) / b


def p_t(r: float | None, n: int, controls: int = 0) -> float | None:
    df = n - 2 - controls
    if r is None or df <= 0:
        return None
    if abs(r) >= 1:
        return 0.0
    return _ibeta(df / 2, 0.5, df / (df + r * r * df / (1 - r * r)))


def _resid(v: list[float], z: list[float]) -> list[float] | None:
    cz, cv = _centre(z), _centre(v)
    szz = sum(a * a for a in cz)
    if szz <= 1e-12:
        return None
    b = sum(a * c for a, c in zip(cz, cv)) / szz
    return [c - b * a for a, c in zip(cz, cv)]


def partial_parts(x, y, z, method="spearman"):
    """The residuals of x and y after z (ranks first for Spearman)."""
    if method == "spearman":
        x, y, z = ranks(x), ranks(y), ranks(z)
    return _resid(x, z), _resid(y, z)


def bh(ps: list[float | None]) -> list[float | None]:
    """Benjamini-Hochberg q for each p (None stays None)."""
    idx = sorted((i for i, p in enumerate(ps) if p is not None), key=lambda i: ps[i])
    m, out, prev = len(idx), [None] * len(ps), 1.0
    for k in range(m - 1, -1, -1):
        i = idx[k]
        prev = min(prev, ps[i] * m / (k + 1))
        out[i] = min(1.0, prev)
    return out


def strength(r: float | None) -> str:
    if r is None:
        return ""
    a = abs(r)
    word = "no" if a < 0.1 else "weak" if a < 0.3 else "moderate" if a < 0.5 else "strong"
    return word if word == "no" else f"{word} {'positive' if r > 0 else 'negative'}"


def _both(xs: dict, ys: dict, zs: dict | None = None) -> list:
    keys = [k for k in xs if xs[k] is not None and ys.get(k) is not None and (zs is None or zs.get(k) is not None)]
    return keys


def pair(xs: dict, ys: dict, method="spearman", zs: dict | None = None, perms: int = PERMS) -> dict:
    """xs, ys (, zs): {batch id: value}. The batches with all values, the
    coefficient (partial with zs), its interval and p, in words."""
    method = method if method in METHODS else "spearman"
    keys = _both(xs, ys, zs)
    n = len(keys)
    out = {"n": n, "ids": keys, "method": method, "r": None, "ci": None, "p": None, "words": "",
           "few": MIN_N <= n < FEW_N, "too_few": n < MIN_N, "flat": None, "partial": zs is not None}
    x, y = [xs[k] for k in keys], [ys[k] for k in keys]
    for name, v in (("x", x), ("y", y)) + ((("control", [zs[k] for k in keys]),) if zs is not None else ()):
        if n >= 2 and max(v) - min(v) <= 1e-12:
            out["flat"] = name                   # one value for all: nothing to correlate
            return out
    if n < MIN_N:
        return out
    if zs is not None:
        rx, ry = partial_parts(x, y, [zs[k] for k in keys], method)
        if rx is None:
            out["flat"] = "control"
            return out
        r = pearson(rx, ry)
        p = p_perm(rx, ry, "pearson", perms) if r is not None else None
    else:
        r = coef(x, y, method)
        p = p_perm(x, y, method, perms) if r is not None else None
    out.update({"r": r, "ci": ci(r, n, method, 1 if zs is not None else 0), "p": p, "words": strength(r)})
    return out


def matrix(table: dict[str, dict], keys: list[str], method="spearman") -> dict:
    """Every pair of the keys: r, n, p (t-distribution), and q (Benjamini-Hochberg over the matrix)."""
    method = method if method in METHODS else "spearman"
    cells = []
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            ids = _both(table[a], table[b])
            x, y, r, flat = [table[a][k] for k in ids], [table[b][k] for k in ids], None, None
            if len(ids) >= 2 and (max(x) - min(x) <= 1e-12 or max(y) - min(y) <= 1e-12):
                flat = "x" if max(x) - min(x) <= 1e-12 else "y"
            elif len(ids) >= MIN_N:
                r = coef(x, y, method)
            cells.append({"x": a, "y": b, "n": len(ids), "r": r, "p": p_t(r, len(ids)), "flat": flat})
    for c, q in zip(cells, bh([c["p"] for c in cells])):
        c["q"] = q
    return {"keys": keys, "method": method, "cells": cells}
