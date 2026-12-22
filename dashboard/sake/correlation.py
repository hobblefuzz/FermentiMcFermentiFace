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
  rank        one quantity against every other one: r, interval, p (t), q over
              the tests; pairs linked by construction (same source, or one a
              straight line of the other) apart and without q
  strength    words after Cohen (1988): below .1 none, .3 weak, .5 moderate,
              else strong
  within      days within batches: each batch centred on its own means
              (Spearman: on its own ranks first), pooled; neighbouring days
              are not independent, so the interval and p use the effective
              number n_eff = n (1 - r1x r1y) / (1 + r1x r1y) from the lag-1
              autocorrelations of x and y (Bretherton et al. 1999), and one
              degree of freedom more for each batch beyond the first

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


def _lag1(series: list[list[tuple[int, float]]]) -> float | None:
    """Lag-1 autocorrelation over the batches: neighbouring days of the same
    batch (centred values) against all centred values."""
    num = sum(a * b for s in series for (d0, a), (d1, b) in zip(s, s[1:]) if d1 - d0 == 1)
    den = sum(a * a for s in series for _, a in s)
    pairs = sum(1 for s in series for (d0, _), (d1, _) in zip(s, s[1:]) if d1 - d0 == 1)
    return num / den if den > 1e-12 and pairs >= 2 else None


def within(groups: dict, method="spearman") -> dict:
    """groups: {batch id: [(day, x, y)]} -> the pooled within-batch coefficient
    with n_eff; per point the centred values (cx, cy) as used."""
    method = method if method in METHODS else "spearman"
    used = {k: sorted(v) for k, v in groups.items() if len(v) >= 2}
    n, k = sum(len(v) for v in used.values()), len(used)
    out = {"n": n, "batches": k, "ids": list(used), "method": method, "r": None, "ci": None, "p": None, "words": "",
           "n_eff": None, "r1x": None, "r1y": None, "flat": None, "too_few": True, "few": False, "points": []}
    sx, sy = [], []
    for bid, v in used.items():
        xs, ys = [p[1] for p in v], [p[2] for p in v]
        if method == "spearman":
            xs, ys = ranks(xs), ranks(ys)
        cx, cy = _centre(xs), _centre(ys)
        sx.append([(p[0], a) for p, a in zip(v, cx)])
        sy.append([(p[0], b) for p, b in zip(v, cy)])
        out["points"] += [{"id": bid, "day": p[0], "x": p[1], "y": p[2], "cx": a, "cy": b} for p, a, b in zip(v, cx, cy)]
    allx, ally = [a for s in sx for _, a in s], [b for s in sy for _, b in s]
    for name, v in (("x", allx), ("y", ally)):
        if n >= 2 and max(v) - min(v) <= 1e-12:
            out["flat"] = name
            return out
    r1x, r1y = _lag1(sx), _lag1(sy)
    prod = (r1x or 0.0) * (r1y or 0.0)
    n_eff = n * (1 - prod) / (1 + prod) if prod > 0 else float(n)
    out.update(r1x=r1x, r1y=r1y, n_eff=n_eff)
    left = n_eff - (k - 1)                  # what the centring leaves
    out["too_few"], out["few"] = left < MIN_N, MIN_N <= left < FEW_N
    if out["too_few"] or n < 3:
        return out
    r = pearson(allx, ally)
    out.update(r=r, ci=ci(r, n_eff, method, k - 1), p=p_t(r, n_eff, k - 1), words=strength(r))
    return out


SAME_R = 0.9999      # |Pearson r| from this on: one is a straight line of the other (computed from it)


def rank(table: dict[str, dict], y: str, keys: list[str], method="spearman", linked=lambda k: None) -> dict:
    """Every key against y over the batches: rows {key, n, r, ci, p, q, words, linked} by p, those linked to y
    (linked(key) -> a reason, or "same": a straight line of y) last and without q. Counts of the keys left out:
    too_few (1 to MIN_N - 1 batches with both values), flat (one value in all of them); none with both: not counted."""
    method = method if method in METHODS else "spearman"
    rows, too_few, flat = [], 0, 0
    for k in keys:
        if k == y or k not in table:
            continue
        ids = _both(table[k], table[y])
        x, v = [table[k][i] for i in ids], [table[y][i] for i in ids]
        if len(ids) < MIN_N:
            too_few += 1 if ids else 0
            continue
        r = coef(x, v, method)
        if r is None:
            flat += 1
            continue
        link = linked(k)
        if not link and abs(pearson(x, v) or 0.0) >= SAME_R:
            link = "same"
        n = len(ids)
        rows.append({"key": k, "n": n, "r": r, "ci": ci(r, n, method), "p": p_t(r, n), "q": None,
                     "words": strength(r), "linked": link})
    free = [r for r in rows if not r["linked"]]
    for row, q in zip(free, bh([r["p"] for r in free])):
        row["q"] = q
    rows.sort(key=lambda r: (bool(r["linked"]), r["p"] if r["p"] is not None else 2.0, -abs(r["r"])))
    return {"y": y, "method": method, "rows": rows, "tests": len(free), "too_few": too_few, "flat": flat,
            "min_n": MIN_N, "few_n": FEW_N}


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
