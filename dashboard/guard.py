"""What comes in from outside, checked once for the whole API.

A value no page can work with later (NaN, a number with 300 digits, a date in
the year 9999999) would be stored and break the pages that read it, so it is
refused here: 400 with a sentence. Errors of the API are JSON, never HTML.
What a value means (a Brix of 200) is the business of the single endpoints.
"""

import json
import math
import re

from flask import jsonify, request
from werkzeug.exceptions import HTTPException

MAX_NUM = 1e12                       # nothing in a brewery is larger; ids and Unix times stay far below
MAX_ID = 2 ** 63 - 1                 # what the database takes
MAX_TS = 4102444800                  # 2100-01-01
TIMES = {"ts", "started", "finished", "received", "opened", "t0", "t1"}       # Unix times wherever they appear
DEVICES = ("/api/poll", "/api/track", "/api/track/ping")                      # sensors: see device_body
MAX_DEPTH = 40


def _finite(name):
    raise ValueError("a number is not a number (NaN, Infinity)")


def problem(o, key=None, depth=0) -> str | None:
    """Why this JSON value cannot be stored, or None."""
    if isinstance(o, dict):
        if depth > MAX_DEPTH:
            return "the data is nested too deeply"
        return next((p for k, v in o.items() if (p := problem(v, k, depth + 1))), None)
    if isinstance(o, list):
        if depth > MAX_DEPTH:
            return "the data is nested too deeply"
        return next((p for v in o if (p := problem(v, None, depth + 1))), None)
    if key in TIMES and isinstance(o, str):
        try:
            o = float(o)
        except ValueError:
            return None                                                       # a date as text: the endpoint reads it
    if isinstance(o, bool) or not isinstance(o, (int, float)):
        return None
    if not math.isfinite(o) or abs(o) > MAX_NUM:
        return f"{key}: the number is too large" if key else "a number is too large"
    if key in TIMES and not 0 <= o <= MAX_TS:
        return f"{key}: the date is out of range"
    return None


def check():
    """before_request of the app."""
    if not request.path.startswith("/api/"):
        return None
    if any(isinstance(v, int) and v > MAX_ID for v in (request.view_args or {}).values()):
        return _error("not found", 404)
    if any(re.search(r"\d{19}", v) for k, v in request.args.items() if k != "q"):          # q: a text to search for
        return _error("a number in the address is too large")
    if request.method in ("GET", "HEAD", "OPTIONS") or request.path in DEVICES \
            or request.mimetype.startswith("multipart/"):
        return None
    raw = request.get_data(cache=True)
    if not raw.strip():
        return None
    try:
        d = json.loads(raw, parse_constant=_finite)
    except RecursionError:
        return _error("the data is nested too deeply")
    except ValueError as e:
        return _error(str(e) if str(e).startswith("a number") else "the request body is not valid JSON")
    if d is not None and not isinstance(d, dict):
        return _error("the request body must be a JSON object")
    p = problem(d)
    return _error(p) if p else None


def device_body() -> dict:
    """The body of a sensor's message. A sensor cannot react to a refusal and
    needs its answer (setpoints, interval): an unusable value counts as missing."""
    d = request.get_json(force=True, silent=True)
    if not isinstance(d, dict):
        return {}
    return {k: None if isinstance(v, (int, float)) and not isinstance(v, bool)
            and (not math.isfinite(v) or abs(v) > MAX_NUM) else v for k, v in d.items()}


def text(v, limit: int = 60) -> str:
    """A name a device sends (it needs no login): no markup, no control characters."""
    return re.sub(r"[<>\"'&\x00-\x1f]", "", str(v if isinstance(v, (str, int, float)) else ""))[:limit].strip()


def number(name: str, default=None, whole=False):
    """A number from the query string; 400 if it is none."""
    v = request.args.get(name)
    if v is None or v == "":
        return default
    try:
        x = float(v)
    except ValueError:
        x = math.nan
    if not math.isfinite(x) or abs(x) > MAX_NUM:
        raise BadNumber(f"{name}: a number")
    return int(x) if whole else x


class BadNumber(HTTPException):
    code = 400


def _error(msg, code=400):
    return jsonify({"ok": False, "error": msg}), code


def _http(e):
    if not request.path.startswith("/api/") or e.code is None or e.code < 400:
        return e
    text = {404: "not found", 405: "this method is not possible here"}.get(e.code) or e.description or e.name
    was = getattr(e, "original_exception", None)
    if was is not None and re.search(r"unhashable type|type '(list|dict)' is not supported", str(was)):
        return _error("a field holds a list or an object where a text or a number belongs")
    if e.code >= 500:
        text = "the server ran into an error; its log has the details"        # Flask has written it there
    return _error(text, e.code)


def init(app):
    app.before_request(check)
    app.register_error_handler(HTTPException, _http)
