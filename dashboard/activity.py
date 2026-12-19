"""Activity log: every action through the API with who made it, for the
traceability and the documentation of changes (table activity in brewing.db,
schema 16; append-only, part of backups).

Logged after each request that may change something (POST / PUT / DELETE),
whether it was done or refused: when, who (auth.py: the login, "<login>
(token <name>)"), how (session, token, open), the address, method, path,
endpoint, HTTP status and the request (JSON, passwords, tokens and keys
left out; large uploads only by size). Logins, also failed ones, are logged;
so are the backup downloads. Not logged: reading, the requests of the ESP32
and the tracker nodes, computations that change nothing. Each change of a
record is also in the audit log of brewing.py, with its old and new values;
this log adds what lies outside the database (settings, device commands,
accounts) and who tried what.

Endpoints (admin):
  GET /api/activity   newest first; ?who= (login, also its tokens; "-": none),
                      ?since= &until= (unix time), ?q= (text in path, action,
                      request or who), ?before= (id, for paging), ?limit=
                      (200, at most 5000)
  The file export: changelog.py (/api/activity.<csv|xlsx>).
"""

from __future__ import annotations

import json
import re
import time

from flask import Blueprint, g, has_request_context, jsonify, request

import auth

bp = Blueprint("activity", __name__)
MAX_DETAIL = 4000                  # characters of the request kept
MAX_BODY = 64 * 1024               # bigger requests (uploads, imports): only their size
SECRET = re.compile(r"pass|token|secret|api_?key|^pw$", re.I)
SECRET_AUTH = re.compile(r"^(current|new)$")          # the password change {current, new}
LOG_GET = {"backup.download"}                         # reads worth logging: all data leaves the device
SKIP = {"auth.status", "auth.whoami", "mcp.endpoint"}  # MCP: each tool's API request is logged itself


def init(app):
    app.after_request(_after)
    app.register_blueprint(bp)


def _clean(x, auth_path=False, depth=0):
    if depth > 6:
        return "…"
    if isinstance(x, dict):
        return {k: "•••" if SECRET.search(str(k)) or (auth_path and SECRET_AUTH.match(str(k)))
                else _clean(v, auth_path, depth + 1) for k, v in list(x.items())[:100]}
    if isinstance(x, list):
        return [_clean(v, auth_path, depth + 1) for v in x[:100]] + (["…"] if len(x) > 100 else [])
    return x


def _detail() -> str | None:
    out = {}
    auth_path = request.path.startswith(("/api/auth/", "/api/users"))
    if request.args:
        out["args"] = _clean(request.args.to_dict(), auth_path)
    n = request.content_length or 0
    if n > MAX_BODY:
        out["body"] = {"bytes": n, "type": request.mimetype}
    elif request.files:
        out["body"] = {"files": [f.filename for f in request.files.values()], "bytes": n}
    elif n:
        b = request.get_json(silent=True)
        out["body"] = _clean(b, auth_path) if b is not None else {"bytes": n, "type": request.mimetype}
    if not out:
        return None
    s = json.dumps(out, ensure_ascii=False, default=str)
    return s if len(s) <= MAX_DETAIL else json.dumps({"truncated": s[:MAX_DETAIL]}, ensure_ascii=False)


def _wanted() -> bool:
    if request.environ.get(auth.INTERNAL) or g.get("via") == "device" or request.path.startswith("/static/"):
        return False
    ep = request.endpoint or ""
    if request.method in auth.READ:
        return ep in LOG_GET
    if ep in SKIP or ep in auth.COMPUTE:
        return False
    if ep == "auth.login":
        return True
    return bool(g.get("who")) or not auth.accounts()       # with accounts: not who never logged in


def _write(row: dict):
    import brewing
    if not brewing.DB or brewing.READONLY:
        return
    with brewing._conn() as c:
        c.execute(f"INSERT INTO activity ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))


def _after(resp):
    try:
        if _wanted():
            _write({"ts": time.time(), "who": g.get("who"), "via": g.get("via"), "ip": request.remote_addr,
                    "method": request.method, "path": request.path[:300], "endpoint": request.endpoint,
                    "status": resp.status_code, "action": None, "detail": _detail()})
    except Exception as e:                           # noqa: BLE001 - the log must never break a response
        print("[activity]", e, flush=True)
    return resp


def note(action: str, detail=None, who=None):
    """An entry for what happened without a request of its own (a password
    set on the command line taken over, a restore applied at start-up)."""
    req = has_request_context()
    _write({"ts": time.time(), "who": who or (g.get("who") if req else None) or "system",
            "via": g.get("via") if req else "system",
            "ip": request.remote_addr if req else None, "method": None, "path": None, "endpoint": None, "status": None,
            "action": action, "detail": json.dumps(detail, ensure_ascii=False, default=str) if detail is not None else None})


def _row(r) -> dict:
    d = r["detail"]
    try:
        d = json.loads(d) if d else None
    except ValueError:
        pass
    return {k: r[k] for k in ("id", "ts", "who", "via", "ip", "method", "path", "endpoint", "status", "action")} | {
        "detail": d}


def query(a, limit_max: int = 5000):
    """(sql, args) of the activity rows for the filters in a (request.args); ValueError: not a number."""
    where, args = [], []
    who = (a.get("who") or "").strip()
    if who == "-":
        where.append("who IS NULL")
    elif who:
        where.append("(who=? OR who LIKE ?)")
        args += [who, who + " (token %"]
    for k, op in (("since", ">="), ("until", "<"), ("before", "<")):
        if a.get(k):
            where.append(f"{'id' if k == 'before' else 'ts'} {op} ?")
            args.append(float(a[k]))
    if a.get("q"):
        where.append("(path LIKE ? OR action LIKE ? OR detail LIKE ? OR endpoint LIKE ? OR who LIKE ?)")
        args += [f"%{a['q']}%"] * 5
    limit = max(1, min(int(a.get("limit") or 200), limit_max))
    sql = "SELECT * FROM activity" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?"
    return sql, (*args, limit)


@bp.route("/api/activity")
def activity():
    """The activity log, newest first (filters: who, since, until, q, before, limit)."""
    import brewing
    try:
        sql, args = query(request.args)
    except ValueError:
        return jsonify({"error": "since, until, before and limit are numbers"}), 400
    with brewing._conn() as c:
        rows = c.execute(sql, args).fetchall()
    return jsonify([_row(r) for r in rows])
