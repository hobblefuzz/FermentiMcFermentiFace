"""Dashboard-wide view settings (System page), in data/prefs.json (part of
backups).

  devices        the Devices part (fermenter, tracker) is shown; off for a
                 dashboard used for brewing only: the navigation hides it,
                 the browser no longer polls the devices, their data stays
  brewing        the Brewing part is shown (batches, templates, lab, …); off
                 for tasting only: the navigation keeps the Inventory (for
                 the sake cellar) and the Home page shows no batches
  sensory        the Sensory part is shown (sakes, tastings, cellar on Home)
                 At least one of the three stays on.
  mode           "normal" | "pro": pro shows traceability (trace back and
                 forward, recall reports, CSV for an ERP)
  lots_required  pro mode: every input of a batch needs a lot (from the
                 inventory or its number) before an entry is saved
  theme          "dark" | "light" | "auto" (follows the system): the colours
                 for every browser that has not picked its own (◐ in the header,
                 kept in that browser)
  units          "auto" | "small" | "large": the amounts that grow with the
                 batch in g/ml, kg/L, or kg/L from 10 kg of rice (sake/units.py)

Endpoints:
  GET/PUT /api/prefs   {devices, brewing, sensory, mode, lots_required, theme, units}; the page reloads
                       to apply a change; 400 if devices, brewing and sensory would all be off
"""

from __future__ import annotations

import json
import os

from flask import Blueprint, jsonify, request

bp = Blueprint("prefs", __name__)
FILE = "prefs.json"
DEFAULTS = {"devices": True, "brewing": True, "sensory": True, "mode": "normal", "lots_required": False, "theme": "dark",
            "units": "auto"}
PARTS = ("devices", "brewing", "sensory")
MODES = ("normal", "pro")
THEMES = ("dark", "light", "auto")
UNITS = ("auto", "small", "large")           # sake/units.py PREFS
DATA = None


def init(data_dir: str, devices: bool = True):
    """devices: the Devices part at first (off in the desktop app)."""
    global DATA
    DATA = data_dir
    DEFAULTS["devices"] = devices


def load() -> dict:
    out = dict(DEFAULTS)
    try:
        with open(os.path.join(DATA, FILE)) as f:
            saved = json.load(f)
        out.update(_clean(saved))
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return out


def _clean(d: dict) -> dict:
    out = {k: bool(d[k]) for k in PARTS + ("lots_required",) if k in d}
    if d.get("mode") in MODES:
        out["mode"] = d["mode"]
    if d.get("theme") in THEMES:
        out["theme"] = d["theme"]
    if d.get("units") in UNITS:
        out["units"] = d["units"]
    return out


def lots_required() -> bool:
    """Pro mode with lots required for every input."""
    p = load()
    return p["mode"] == "pro" and p["lots_required"]


def save(p: dict):
    path = os.path.join(DATA, FILE)
    with open(path + ".tmp", "w") as f:
        json.dump(p, f, indent=1)
    os.replace(path + ".tmp", path)


@bp.route("/api/prefs", methods=["GET", "PUT"])
def prefs():
    p = load()
    if request.method == "PUT":
        body = request.get_json(force=True, silent=True) or {}
        new = {**p, **_clean(body if isinstance(body, dict) else {})}
        if not any(new[k] for k in PARTS):
            return jsonify({"error": "keep at least one part on: devices, brewing or sensory"}), 400
        p = new
        save(p)
    return jsonify(p)
