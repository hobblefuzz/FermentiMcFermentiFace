"""Small numeric helpers: spreadsheet-compatible rounding and least squares."""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP


def xround(x: float, digits: int = 0) -> float:
    """Round like a spreadsheet ROUND(): halves away from zero.

    Python's round() rounds halves to even and works on the binary value, so
    round(0.125, 2) gives 0.12 where the spreadsheet gives 0.13. The value is
    first reduced to 15 significant digits, as spreadsheets do.
    """
    if not math.isfinite(x) or abs(x) >= 1e15:          # nothing behind the decimal point to round
        return float(x)
    d = Decimal(format(x, ".15g"))
    return float(d.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


# Two-sided 90 % quantiles of Student's t (one-sided 95 %), by degrees of freedom.
_T90 = {1: 6.314, 2: 2.920, 3: 2.353, 4: 2.132, 5: 2.015, 6: 1.943, 7: 1.895,
        8: 1.860, 9: 1.833, 10: 1.812, 11: 1.796, 12: 1.782, 13: 1.771,
        14: 1.761, 15: 1.753, 16: 1.746, 17: 1.740, 18: 1.734, 19: 1.729,
        20: 1.725, 21: 1.721, 22: 1.717, 23: 1.714, 24: 1.711, 25: 1.708,
        26: 1.706, 27: 1.703, 28: 1.701, 29: 1.699, 30: 1.697, 40: 1.684,
        60: 1.671, 120: 1.658}

LEVEL = 0.90   # confidence level of every interval this package reports


def t90(df: int) -> float:
    """t quantile for a two-sided 90 % interval (table lookup, conservative)."""
    if df < 1:
        raise ValueError("need at least one degree of freedom")
    if df in _T90:
        return _T90[df]
    for k in (40, 60, 120):          # between table rows: use the next smaller df
        if df < k:
            return _T90[{40: 30, 60: 40, 120: 60}[k]]
    return _T90[120]


@dataclass
class LinFit:
    """Ordinary least squares y = a + b*x."""
    a: float
    b: float
    n: int
    mx: float
    sxx: float
    s2: float | None     # residual variance, None when n < 3

    def __call__(self, x: float) -> float:
        return self.a + self.b * x


def linfit(xs: list[float], ys: list[float]) -> LinFit | None:
    """Least-squares line; None when fewer than two distinct x values.

    Matches the spreadsheet functions SLOPE() and INTERCEPT().
    """
    n = len(xs)
    if n < 2:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    a = my - b * mx
    s2 = None
    if n > 2:
        s2 = sum((y - a - b * x) ** 2 for x, y in zip(xs, ys)) / (n - 2)
    return LinFit(a, b, n, mx, sxx, s2)


def inverse_predict(fit: LinFit, y0: float) -> tuple[float, float | None, float | None] | None:
    """x at which the fitted line reaches y0, with a 90 % interval (Fieller).

    Returns (x, low, high). low/high are None when the interval cannot be
    given: fewer than 3 points, or a slope that is not clearly different
    from zero (the interval would be unbounded). None when the slope is 0.
    """
    if fit.b == 0:
        return None
    x0 = (y0 - fit.a) / fit.b
    if fit.s2 is None:
        return x0, None, None
    t = t90(fit.n - 2)
    s = math.sqrt(fit.s2)
    g = (t * s / fit.b) ** 2 / fit.sxx
    if g >= 1:
        return x0, None, None
    d = x0 - fit.mx
    centre = fit.mx + d / (1 - g)
    half = t * s / abs(fit.b) * math.sqrt(d * d / fit.sxx + (1 - g) / fit.n) / (1 - g)
    return x0, centre - half, centre + half
