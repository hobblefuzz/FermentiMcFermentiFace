"""Access: API tokens, optional dashboard password.

Off by default: as before, everyone in the network may use the dashboard.
"Protect the dashboard" on: every request needs a token or, in the browser,
a login with the dashboard password.  Always allowed: the static files, the
login, and the devices' own requests (ESP32 POST /api/poll, tracker POST
/api/track and /api/track/ping - the firmware sends no token).

Tokens (System page): name + scope "read" or "write"; shown once, stored as
a SHA-256 hash.  Sent as "Authorization: Bearer <token>"; for GET requests
also as ?token=<token> (e.g. a calendar subscription that sends no header).
A token is checked whenever one is sent, also with protection off: a read
token may only read (GET, and the POST endpoints that only compute), an
unknown token is refused.  Tokens cannot manage access (/api/auth/...).
Changes made with a token carry "token:<name>" as created_by / updated_by.

Stored in data/auth.json (not part of backups); the session key in
data/session.key.  Forgot the password: in dashboard/,
  venv/bin/python auth.py off
switches the protection off (password and tokens stay).

Endpoints:
  GET  /api/auth/status          protection on, password set, logged in
  GET  /api/auth/whoami          how this request is authorised (also for tokens)
  POST /api/auth/login · logout  {password}: browser session
  PUT  /api/auth/password        {current, new}
  PUT  /api/auth/settings        {protect}
  GET/POST /api/auth/tokens      list · {name, scope} -> the token (shown once)
  DELETE /api/auth/tokens/<id>
"""

import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time

from flask import Blueprint, g, jsonify, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash

bp = Blueprint("auth", __name__)

FILE = "auth.json"
KEY_FILE = "session.key"
PREFIX = "fmc_"
SCOPES = ("read", "write")
MIN_PASSWORD = 8
SESSION_DAYS = 30
TOUCH_EVERY = 600                  # write last_used at most every 10 min per token
FAIL_DELAY = 1.0                   # s, after a wrong password
MAX_FAILS = 10                     # wrong logins per address and 10 min
DEVICE = {("POST", "/api/poll"), ("POST", "/api/track"), ("POST", "/api/track/ping")}
PUBLIC = {"/api/auth/login", "/api/auth/status", "/favicon.ico"}
TOKEN_OK = {"/api/auth/whoami", "/api/auth/status"}      # the only /api/auth paths a token may use
READ = {"GET", "HEAD", "OPTIONS"}
# POST endpoints allowed for read tokens too: they only compute, or (MCP) check
# every step on its own as a call to the API with the same token
COMPUTE = {"brewing.calc", "brewing.rice_preview", "brewing.preview", "brewing.water_calc", "mcp.endpoint"}
# set by the dashboard's own background jobs (integrations.py) on their calls to
# the API (Flask test client); a WSGI key, which no HTTP request can carry
INTERNAL = "fermenti.internal"

DATA = None
_lock = threading.Lock()
_cache = {"mtime": None, "cfg": None}
_touched = {}                      # token id -> last time written
_fails = {}                        # ip -> [times of failed logins]


def _path():
    return os.path.join(DATA, FILE)


def init(app, data_dir: str):
    """Session key, request check and endpoints on the app."""
    global DATA
    DATA = data_dir
    kp = os.path.join(DATA, KEY_FILE)
    if not os.path.exists(kp):
        with open(kp, "w") as f:
            f.write(secrets.token_hex(32))
        os.chmod(kp, 0o600)
    with open(kp) as f:
        app.secret_key = f.read().strip()
    app.config.update(SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
                      PERMANENT_SESSION_LIFETIME=SESSION_DAYS * 86400)
    app.before_request(check)
    app.register_blueprint(bp)


# ------------------------------------------------------------------ config file
def load() -> dict:
    try:
        m = os.path.getmtime(_path())
    except OSError:
        m = None
    if m is not None and m == _cache["mtime"] and _cache["cfg"] is not None:
        return _cache["cfg"]
    d = {}
    if m is not None:
        try:
            with open(_path()) as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
    d = d if isinstance(d, dict) else {}
    cfg = {"protect": bool(d.get("protect")), "password": d.get("password") or None,
           "session_v": int(d.get("session_v") or 1),
           "tokens": [t for t in d.get("tokens") or [] if isinstance(t, dict) and t.get("hash")]}
    if not cfg["password"]:
        cfg["protect"] = False                     # never locked out without a password
    _cache.update(mtime=m, cfg=cfg)
    return cfg


def save(cfg: dict):
    with _lock:
        tmp = _path() + ".tmp"
        with open(tmp, "w") as f:
            json.dump(cfg, f, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, _path())
        _cache.update(mtime=None, cfg=None)


def _hash(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


def find_token(tok: str):
    h = _hash(tok)
    for t in load()["tokens"]:
        if hmac.compare_digest(t["hash"], h):
            return t
    return None


def _touch(t):
    now = time.time()
    if now - _touched.get(t["id"], 0) < TOUCH_EVERY:
        return
    _touched[t["id"]] = now
    cfg = load()
    for x in cfg["tokens"]:
        if x["id"] == t["id"]:
            x["last_used"] = now
    save(cfg)


def _public(t: dict) -> dict:
    return {k: t.get(k) for k in ("id", "name", "scope", "prefix", "created", "last_used")}


# ------------------------------------------------------------------ the check
def _sent_token():
    h = request.headers.get("Authorization", "")
    if h[:7].lower() == "bearer ":
        return h[7:].strip()
    if request.method in READ and request.args.get("token"):
        return request.args["token"]
    return None


def _session_ok(cfg) -> bool:
    return bool(cfg["password"]) and session.get("v") == cfg["session_v"]


def login_page(code=200):
    """The login page; ?v= = the style sheet's age, so a browser never keeps an old one."""
    try:
        v = int(os.path.getmtime(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "style.css")))
    except OSError:
        v = 0
    return render_template("login.html", v=v), code


def check():
    """before_request of the app: who is asking, and may they?"""
    g.who, g.via, g.scope = None, "open", "full"
    p, m = request.path, request.method
    if request.environ.get(INTERNAL) and m in READ:
        g.via = "internal"
        return None
    if (m, p) in DEVICE or p.startswith("/static/") or p in PUBLIC:
        return None
    cfg = load()
    tok = _sent_token()
    if tok is not None:
        t = find_token(tok)
        if not t:
            return jsonify({"error": "invalid token"}), 401
        if p.startswith("/api/auth/") and p not in TOKEN_OK:
            return jsonify({"error": "a token cannot manage access"}), 403
        if m not in READ and t["scope"] != "write" and request.endpoint not in COMPUTE:
            return jsonify({"error": f'token "{t["name"]}" may only read'}), 403
        g.who, g.via, g.scope = f'token:{t["name"]}', "token", t["scope"]
        _touch(t)
        return None
    if _session_ok(cfg):
        g.via = "session"
        return None
    if not cfg["protect"]:
        return None
    if p == "/":
        return login_page()
    if m == "GET" and "text/html" in request.headers.get("Accept", ""):
        return login_page(401)                         # a page opened in the browser (API docs, a download)
    return jsonify({"error": "login required"}), 401


def who():
    """For created_by / updated_by: "token:<name>", else None."""
    try:
        return g.get("who")
    except RuntimeError:                           # outside a request (tests, start-up)
        return None


# ------------------------------------------------------------------ endpoints
def _err(msg, code=400):
    return jsonify({"error": msg}), code


def _body():
    b = request.get_json(silent=True)
    return b if isinstance(b, dict) else {}


@bp.route("/api/auth/status")
def status():
    """Protection on, password set, logged in."""
    cfg = load()
    return jsonify({"protect": cfg["protect"], "password_set": bool(cfg["password"]),
                    "logged_in": _session_ok(cfg), "tokens": len(cfg["tokens"])})


@bp.route("/api/auth/whoami")
def whoami():
    """How this request is authorised: via token / session / open, scope, token name."""
    return jsonify({"via": g.via, "scope": g.scope, "name": (g.who or "")[6:] or None,
                    "protect": load()["protect"]})


@bp.route("/api/auth/login", methods=["POST"])
def login():
    """{password}: starts a browser session (30 days)."""
    ip, now = request.remote_addr or "?", time.time()
    recent = [t for t in _fails.get(ip, []) if now - t < 600]
    if len(recent) >= MAX_FAILS:
        return _err("too many failed logins - try again in a few minutes", 429)
    cfg = load()
    pw = str(_body().get("password") or "")
    if not cfg["password"] or not check_password_hash(cfg["password"], pw):
        _fails[ip] = recent + [now]
        time.sleep(FAIL_DELAY)
        return _err("wrong password", 401)
    _fails.pop(ip, None)
    session.permanent = True
    session["v"] = cfg["session_v"]
    return jsonify({"ok": True})


@bp.route("/api/auth/logout", methods=["POST"])
def logout():
    """Ends the browser session."""
    session.clear()
    return jsonify({"ok": True})


@bp.route("/api/auth/password", methods=["PUT"])
def password():
    """{current, new}: sets or changes the dashboard password; other sessions end."""
    b, cfg = _body(), load()
    if cfg["password"] and not check_password_hash(cfg["password"], str(b.get("current") or "")):
        time.sleep(FAIL_DELAY)
        return _err("the current password is wrong", 403)
    new = str(b.get("new") or "")
    if len(new) < MIN_PASSWORD:
        return _err(f"the password needs at least {MIN_PASSWORD} characters")
    cfg["password"] = generate_password_hash(new)
    cfg["session_v"] += 1
    save(cfg)
    session.permanent = True
    session["v"] = cfg["session_v"]                # this browser stays logged in
    return jsonify({"ok": True})


@bp.route("/api/auth/settings", methods=["PUT"])
def settings():
    """{protect}: switches the protection on or off (on needs a password)."""
    b, cfg = _body(), load()
    if "protect" in b:
        on = bool(b["protect"])
        if on and not cfg["password"]:
            return _err("set a password first")
        cfg["protect"] = on
        save(cfg)
        if on:
            session.permanent = True
            session["v"] = cfg["session_v"]        # whoever switches it on stays logged in
    return status()


@bp.route("/api/auth/tokens", methods=["GET", "POST"])
def tokens():
    """List the tokens · {name, scope}: create one; the token is in the reply only."""
    cfg = load()
    if request.method == "GET":
        return jsonify([_public(t) for t in cfg["tokens"]])
    b = _body()
    name = str(b.get("name") or "").strip()[:40]
    if not name:
        return _err("name missing")
    if any(t["name"].lower() == name.lower() for t in cfg["tokens"]):
        return _err(f'a token named "{name}" already exists', 409)
    scope = b.get("scope") if b.get("scope") in SCOPES else "read"
    tok = PREFIX + secrets.token_urlsafe(32)
    t = {"id": secrets.token_hex(4), "name": name, "scope": scope, "hash": _hash(tok),
         "prefix": tok[:8], "created": time.time(), "last_used": None}
    cfg["tokens"].append(t)
    save(cfg)
    return jsonify({**_public(t), "token": tok})


@bp.route("/api/auth/tokens/<tid>", methods=["DELETE"])
def token_item(tid):
    """Deletes a token: it stops working at once."""
    cfg = load()
    n = len(cfg["tokens"])
    cfg["tokens"] = [t for t in cfg["tokens"] if t["id"] != tid]
    if len(cfg["tokens"]) == n:
        return _err("no such token", 404)
    save(cfg)
    return jsonify({"ok": True})


if __name__ == "__main__":                         # venv/bin/python auth.py off
    if sys.argv[1:] != ["off"]:
        sys.exit("usage: venv/bin/python auth.py off   (switch the dashboard protection off)")
    DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    c = load()
    c["protect"] = False
    save(c)
    if hasattr(os, "geteuid") and os.geteuid() == 0:   # run as root: keep the file the service user's
        st = os.stat(DATA)
        os.chown(_path(), st.st_uid, st.st_gid)
    print("protection off - the dashboard is open in the network again")
