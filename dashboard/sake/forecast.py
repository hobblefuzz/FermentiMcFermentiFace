"""End-of-fermentation forecasts with 90 % intervals.

Two models for "when does Baumé reach the target":

linear  Straight line through Baumé over day from `from_day` on; this is the
        spreadsheet's forecast (Monitoring Daten L4..L8). Assumes a constant
        drop per day.
decay   Baumé approaches a floor at a shrinking rate:
            Bé(t) = floor + c * exp(-k * (t - t0))
        fitted on the points from the fastest drop on. Needs 3 points, gives an
        interval from 4 on. Also reports the floor, i.e. where Baumé would end
        if the moromi were left alone. "Fermentation done": the day the drop
        c·k·exp(-k(t - t0)) falls below a rate X (°Bé/day),
            t = t0 + ln(c·k / X) / k,
        with Baumé then floor + X/k.

Backtest on two batches (fit on the first 4-5 measurements, predict the
rest): the linear forecast was 0.7-1.8 Bé too low every time, i.e. it called
the end too early. The decay forecast was off by 0.00-0.05 Bé (261107) and
0.16-0.55 Bé (260701).

ABV at the end comes from the A/B line (Baumé over ABV), also with an interval.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .analysis import DAY, Row
from .numeric import inverse_predict, linfit, t90


@dataclass
class Estimate:
    value: float
    low: float | None = None           # 90 % interval; None = cannot be given
    high: float | None = None


@dataclass
class LinearForecast:
    end_day: Estimate | None           # day (since start) Baumé reaches the target
    slope: float                       # Bé per day
    n: int
    end_abv_time: float | None         # ABV-over-day line evaluated at end_day (spreadsheet L6)
    intercept: float = 0.0             # Baumé at day 0 of the fitted line


@dataclass
class DecayForecast:
    end_day: Estimate | None           # None = target is below the floor (not reached)
    floor_be: float                    # Baumé the curve levels out at
    floor_low: float | None            # 90 % range of the floor
    floor_high: float | None
    k: float                           # per day; the drop rate halves every ln2/k days
    amplitude: float                   # Baumé above the floor at first_day
    n: int
    first_day: float                   # first point used (fastest drop)
    done_day: Estimate | None = None   # the drop falls below done_below (only when asked for)
    done_be: float | None = None       # Baumé on that day

    def baume_at(self, day: float) -> float:
        return self.floor_be + self.amplitude * math.exp(-self.k * (day - self.first_day))


@dataclass
class ABForecast:
    abv_at_target: Estimate | None     # spreadsheet Q7
    slope: float                       # Bé per % ABV (spreadsheet Q8)
    n: int
    intercept: float = 0.0             # Baumé at 0 % ABV of the fitted line
    abv_at_done: Estimate | None = None   # at the Baumé of "fermentation done"


@dataclass
class Forecast:
    target_be: float
    linear: LinearForecast | None
    decay: DecayForecast | None
    ab: ABForecast | None
    planned_press_day: float | None = None

    def deviation_vs_plan(self) -> float | None:
        """Linear end day minus planned pressing day (spreadsheet L8)."""
        if self.planned_press_day is None or not self.linear or not self.linear.end_day:
            return None
        return self.linear.end_day.value - self.planned_press_day


def target_baume(target_smv: float) -> float:
    return -target_smv / 10


# --------------------------------------------------------------------------

def _linear(days, bes, abvs, target_be) -> LinearForecast | None:
    fit = linfit(days, bes)
    if fit is None or fit.b == 0:
        return None
    x0, lo, hi = inverse_predict(fit, target_be)
    end_abv = None
    pairs = [(d, a) for d, a in zip(days, abvs) if a is not None]
    afit = linfit([d for d, _ in pairs], [a for _, a in pairs])
    if afit is not None:
        end_abv = afit(x0)
    return LinearForecast(Estimate(x0, lo, hi), fit.b, fit.n, end_abv, fit.a)


def _ab(bes, abvs, target_be, done_be=None) -> ABForecast | None:
    pairs = [(a, b) for a, b in zip(abvs, bes) if a is not None]
    fit = linfit([a for a, _ in pairs], [b for _, b in pairs])
    if fit is None or fit.b == 0:
        return None
    x0, lo, hi = inverse_predict(fit, target_be)
    done = Estimate(*inverse_predict(fit, done_be)) if done_be is not None else None
    return ABForecast(Estimate(x0, lo, hi), fit.b, fit.n, fit.a, done)


def _fit_decay_k(xs, ys, k):
    """For a fixed k, least squares for floor and amplitude. Returns (sse, floor, c)."""
    z = [math.exp(-k * (x - xs[0])) for x in xs]
    fit = linfit(z, ys)
    if fit is None:
        return None
    sse = sum((y - fit.a - fit.b * zz) ** 2 for y, zz in zip(ys, z))
    return sse, fit.a, fit.b


_K_GRID = [0.01 * 1.01 ** i for i in range(536)]   # 0.01 ... ~2 per day


def _decay(days, bes, target_be, done_below=None) -> DecayForecast | None:
    # start at the interval with the fastest drop (the moromi speeds up first)
    rates = [(bes[i - 1] - bes[i]) / (days[i] - days[i - 1]) if days[i] > days[i - 1]
             else float("-inf") for i in range(1, len(days))]
    if not rates:
        return None
    start = max(range(len(rates)), key=lambda i: rates[i])
    xs, ys = days[start:], bes[start:]
    n = len(xs)
    if n < 3:
        return None
    fits = []
    for k in _K_GRID:
        f = _fit_decay_k(xs, ys, k)
        if f and f[2] > 0:             # amplitude > 0: Baumé falls
            fits.append((k, *f))
    if not fits:
        return None
    k, sse, floor, c = min(fits, key=lambda f: f[1])
    if k == _K_GRID[0]:
        return None                    # no slowing down visible yet: use the linear model

    def end_day(floor_, c_, k_):
        ratio = (target_be - floor_) / c_
        if ratio <= 0:
            return None                # target below the floor: never reached
        return xs[0] - math.log(ratio) / k_

    def done_day(c_, k_):
        r = c_ * k_ / done_below       # drop at xs[0] over the limit
        return xs[0] + (math.log(r) / k_ if r > 1 else 0.0)

    x_end = end_day(floor, c, k)
    est = Estimate(x_end) if x_end is not None else None
    done = Estimate(done_day(c, k)) if done_below else None
    done_be = floor + min(done_below / k, c) if done_below else None
    f_lo = f_hi = None
    if n >= 4 and sse > 0:
        # profile interval over k: every k whose fit is not significantly worse
        t = t90(n - 3)
        limit = sse * (1 + t * t / (n - 3))
        ok = [f for f in fits if f[1] <= limit]
        ends = [end_day(f[2], f[3], f[0]) for f in ok]
        floors = [f[2] for f in ok]
        f_lo, f_hi = min(floors), max(floors)
        if done is not None:
            dd = [done_day(f[3], f[0]) for f in ok]
            done.low, done.high = min(dd), max(dd)
        if est is not None:
            if None in ends:
                est.low = min(e for e in ends if e is not None)
                est.high = None        # may never reach the target
            else:
                est.low, est.high = min(ends), max(ends)
    return DecayForecast(est, floor, f_lo, f_hi, k, c, n, xs[0], done, done_be)


def forecast(rows: list[Row], target_be: float, from_day: float = 10.0,
             planned_press_day: float | None = None, done_below: float | None = None) -> Forecast:
    """Forecasts from evaluated rows (see analysis.evaluate).

    Uses valid rows with a Baumé value from `from_day` on (spreadsheet
    "Regression ab Tag"); excluded rows are left out. done_below (°Bé/day):
    also forecast when the fermentation is done (decay model) and the ABV then.
    """
    use = [r for r in rows if not r.excluded and r.baume is not None and r.day >= from_day]
    days = [r.day for r in use]
    bes = [r.baume for r in use]
    abvs = [r.abv for r in use]
    decay = _decay(days, bes, target_be, done_below)
    return Forecast(
        target_be=target_be,
        linear=_linear(days, bes, abvs, target_be),
        decay=decay,
        ab=_ab(bes, abvs, target_be, decay.done_be if decay else None),
        planned_press_day=planned_press_day,
    )


def day_to_ts(start_ts: float, day: float) -> float:
    return start_ts + day * DAY
