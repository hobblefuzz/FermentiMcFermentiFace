"""Dashboard-wide view settings (System page), in data/prefs.json (part of
backups).

  devices   the Devices part (fermenter, tracker) is shown; off for a
            dashboard used for brewing only: the navigation hides it, the
            browser no longer polls the devices, their data stays

Endpoints:
  GET/PUT /api/prefs   {devices: bool}; the page reloads to apply a change
"""

from __future__ import annotations

import json
import os

from flask import Blueprint, jsonify, request

bp = Blueprint("prefs", __name__)
FILE = "prefs.json"
DEFAULTS = {"devices": True}
DATA = None


def init(data_dir: str):
    global DATA
    DATA = data_dir


def load() -> dict:
    out = dict(DEFAULTS)
    try:
        with open(os.path.join(DATA, FILE)) as f:
            saved = json.load(f)
        out.update({k: bool(saved[k]) for k in DEFAULTS if k in saved})
    except (OSError, ValueError, TypeError):
        pass
    return out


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
        p.update({k: bool(body[k]) for k in DEFAULTS if k in body})
        save(p)
    return jsonify(p)
