"""Koji runs: a koji lot linked to its stretch of the fermenter log.

A run is a stretch of the telemetry log without a long gap (the server finds
them, see server.py _ferm_runs). A koji lot stores the link as
data.run = {"t0": start, "t1": end or None}; None = the run was still going
when it was linked and ends where its stretch of the log ends.

  runs    [{t0, t1, ongoing, steps: [{ts, name}]}]   newest last
  series  [(ts, core, chamber, rh, heater share 0..1)]  bucket averages
"""

from __future__ import annotations

HOUR = 3600.0
SUGGEST_BEFORE = 1 * 86400.0     # a run may start up to a day before the lot's date …
SUGGEST_AFTER = 3 * 86400.0      # … or up to three days after it


def link(data) -> dict | None:
    """The cleaned run link of a koji lot, or None."""
    if not isinstance(data, dict):
        return None
    try:
        t0 = float(data.get("t0"))
    except (TypeError, ValueError):
        return None
    t1 = data.get("t1")
    try:
        t1 = None if t1 in (None, "") else float(t1)
    except (TypeError, ValueError):
        t1 = None
    if t1 is not None and t1 <= t0:
        t1 = None
    return {"t0": t0, "t1": t1}


def containing(runs: list[dict], ts: float) -> dict | None:
    """The detected run that contains ts (or starts within a minute after it)."""
    return next((r for r in runs if r["t0"] - 60 <= ts <= r["t1"]), None)


def resolve(lnk: dict, runs: list[dict], now: float) -> tuple[float, float, bool]:
    """(t0, t1, ongoing) of a stored link; an open end follows the log."""
    if lnk["t1"] is not None:
        return lnk["t0"], lnk["t1"], False
    r = containing(runs, lnk["t0"])
    if r:
        return lnk["t0"], r["t1"], bool(r.get("ongoing"))
    return lnk["t0"], now, False


def suggest(lot_ts: float, runs: list[dict], taken: set) -> dict | None:
    """The detected run that most likely belongs to a koji lot made at lot_ts."""
    near = [r for r in runs if r["t0"] not in taken
            and lot_ts - SUGGEST_BEFORE <= r["t0"] <= lot_ts + SUGGEST_AFTER]
    return min(near, key=lambda r: abs(r["t0"] - lot_ts), default=None)


def stats(series: list, t0: float, t1: float) -> dict:
    """Key figures of a run from its bucket averages (robust against single spikes)."""
    core = [(t, c) for t, c, *_ in series if c is not None]
    mean = lambda i: (lambda v: round(sum(v) / len(v), 2) if v else None)([s[i] for s in series if s[i] is not None])
    out = {"hours": round((t1 - t0) / HOUR, 2), "core_max": None, "core_max_h": None,
           "core_mean": mean(1), "chamber_mean": mean(2), "rh_mean": mean(3),
           "heater_pct": None}
    if core:
        t, c = max(core, key=lambda p: p[1])
        out["core_max"], out["core_max_h"] = round(c, 2), round((t - t0) / HOUR, 2)
    h = mean(4)
    if h is not None:
        out["heater_pct"] = round(100 * h, 1)
    return out
