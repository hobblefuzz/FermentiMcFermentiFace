"""Setpoints of the fermenter and the points of a profile, checked before they
are stored: the ESP32 takes over what the dashboard hands out, and it heats.

The ranges are those of the device's own menu (firmware/gui.py). Apart from
this the firmware switches the heater off by itself when the chamber gets too
hot (chamber_max, not reachable from here).
"""

import math

TEMP, PCT = ((0, 80), "°C"), ((0, 100), "%")
FIELDS = {                                    # key: ((lowest, highest), unit, name on the page)
    "target": (*TEMP, "Target T"), "dt_lower": ((0.1, 5), "°C", "Δ core"), "dt_floor": ((0, 10), "°C", "Δ floor"),
    "dt_ceil": ((0.1, 10), "°C", "Δ ceiling"), "temp_upper": (*TEMP, "Cool on"), "temp_lower": (*TEMP, "Cool off"),
    "temp_pwm_f1": (*PCT, "Cooling PWM 1"), "temp_pwm_f2": (*PCT, "Cooling PWM 2"),
    "rh_upper": (*PCT, "RH high"), "rh_lower": (*PCT, "RH low"), "rh_pwm_f1": (*PCT, "Humidity PWM 1"),
    "rh_pwm_f2": (*PCT, "Humidity PWM 2"), "idle_max_idle": ((2, 60), "min", "Idle time"),
    "idle_pwm_f1": (*PCT, "Idle PWM 1"), "idle_pwm_f2": (*PCT, "Idle PWM 2"),
}
SWITCHES = ("heat_enabled", "temp_enabled", "rh_enabled", "idle_enabled")
MAX_POINTS = 200
MAX_T = 90 * 86400                            # a step at most 90 days after the start


def _num(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        x = math.nan
    if not math.isfinite(x):
        raise ValueError("a number")
    return int(x) if x == int(x) else x


def clean(d, strict=True) -> dict:
    """The setpoints named in d. An empty one is left out (it stays as it is), an
    unknown one dropped. One out of range: ValueError; not strict: left out."""
    out = {}
    for k, v in (d if isinstance(d, dict) else {}).items():
        if k in SWITCHES:
            if v is not None and v != "":
                out[k] = 0 if v in (0, "0", False) else 1
        elif k in FIELDS:
            (lo, hi), unit, name = FIELDS[k]
            try:
                x = _num(v)
                if x is not None and not lo <= x <= hi:
                    raise ValueError
            except ValueError:
                if strict:
                    raise ValueError(f"{name}: {lo} to {hi} {unit}") from None
                continue
            if x is not None:
                out[k] = x
    return out


def points(v, strict=True) -> list[dict]:
    """Profile points [{t, name, setpoints}] in order of time; ValueError as clean()."""
    if not isinstance(v, list):
        if strict:
            raise ValueError("points: a list of steps")
        return []
    if len(v) > MAX_POINTS and strict:
        raise ValueError(f"at most {MAX_POINTS} steps")
    out = []
    for i, p in enumerate(v[:MAX_POINTS]):
        try:
            if not isinstance(p, dict):
                raise ValueError("not a step")
            try:
                t = _num(p.get("t")) or 0
            except ValueError:
                raise ValueError("the time is no number") from None
            if not 0 <= t <= MAX_T:
                raise ValueError(f"time from 0 to {MAX_T // 3600} h")
            out.append({"t": t, "name": str(p.get("name") or "").strip()[:60], "setpoints": clean(p.get("setpoints"), strict)})
        except ValueError as e:
            if strict:
                raise ValueError(f"Step {i + 1}: {e}") from None
    return sorted(out, key=lambda p: p["t"])
