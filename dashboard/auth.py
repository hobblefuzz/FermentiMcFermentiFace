"""Access: user accounts with roles, API tokens; before accounts are set up,
the old single dashboard password.

Accounts (System → Users; table users in brewing.db, so in the backups; a
restore keeps the accounts of the device, brewing._carry_users): login name
(fixed), display name, role, password hash, active. Accounts are deactivated, never deleted, so every
name in the change log stays known. As long as no account exists the
dashboard works as before (open in the network, or the old dashboard
password). Setting up the first account (an admin) makes the login
mandatory: name + password in the browser, or a token.

Roles (each includes the ones before):
  read      sees everything, changes nothing (own password, own tokens)
  document  also documents: entries of a batch (measurements, analyses,
            notes, logged additions / pressing / dilution / steps, rice
            lots, tasks done), tastings and sakes, lab records, timers;
            edits and deletes only its own entries (DOCUMENT, own())
  write     everything in brewing, inventory, sensory and the devices
  admin     also accounts and the system settings (ADMIN)

Every request carries who made it (g.who, the created_by / updated_by of
records and the activity log, activity.py): the login name, "<login> (token
<name>)" for a token, None before accounts. The ESP32 and the tracker nodes
need no login (DEVICE).

Tokens (System page): name + scope (a role, at most the account's); shown
once, stored as a SHA-256 hash; they belong to an account and stop working
when it is deactivated. Sent as "Authorization: Bearer <token>"; for GET
requests also as ?token=<token> (e.g. a calendar subscription). A token is
checked whenever one is sent; tokens never manage access (/api/auth/...,
/api/users).

Tokens, the reset request of the command line and the old password are in
data/auth.json (not part of backups); the session key in data/session.key. Forgot a password: in dashboard/,
  venv/bin/python auth.py password <login>
sets a new one (the running dashboard takes it over; a login unknown there
becomes a new admin). Before accounts: venv/bin/python auth.py off switches
the old protection off.

Endpoints:
  GET  /api/auth/status          accounts set up, protection, logged in, this user
  GET  /api/auth/whoami          how this request is authorised (also for tokens)
  POST /api/auth/setup           {login, name, password}: the first account (admin)
  POST /api/auth/login · logout  {login, password} (before accounts: {password})
  PUT  /api/auth/password        {current, new}: one's own password
  PUT  /api/auth/settings        {protect} (before accounts only)
  GET/POST /api/auth/tokens      list (admin: all, else one's own) · {name, scope}
  DELETE /api/auth/tokens/<id>
Accounts: accounts.py (/api/users), the activity log: activity.py.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time

from flask import Blueprint, g, jsonify, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash

bp = Blueprint("auth", __name__)

FILE = "auth.json"
KEY_FILE = "session.key"
PREFIX = "fmc_"
SCOPES = ("read", "write")                         # tokens before accounts
ROLES = ("read", "document", "write", "admin")
RANK = {r: i for i, r in enumerate(ROLES)}
ROLE_LABEL = {"read": "read only", "document": "read & document", "write": "read & write", "admin": "admin"}
LOGIN_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$")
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
COMPUTE |= {"brewing.calc_quick", "brewing.calc_blend", "brewing.lab_pasteur_calc", "brewing.lab_titration_calc"}
# with accounts: what a role may do beyond reading (endpoints; anything not listed needs write)
SELF = {"auth.logout", "auth.password", "auth.tokens", "auth.token_item", "auth.login", "auth.status",
        "auth.whoami"}                                   # every account: its own password and tokens
DOCUMENT = {"brewing.events", "brewing.event_item", "brewing.sake_new", "brewing.sake_item",
            "brewing.sake_tasting_new", "brewing.sake_tasting", "brewing.sake_drink", "brewing.sake_drink_undo",
            "brewing.lab_records", "brewing.lab_record", "timers.timers", "timers.timer_item", "timers.stop"}
ADMIN = {"prefs.prefs", "integrations.settings", "integrations.send_now", "integrations.history",
         "notify.settings", "notify.test", "ha_source.settings", "ha_source.test", "ha_source.entities",
         "ha_source.fetch_history", "ha_source.koji", "backup.post_restore", "backup.put_settings",
         "backup.usb_now", "power", "auth.settings", "auth.setup"}
ADMIN_GET = {"backup.download"}                          # reads only an admin may do (backups: all data)
ADMIN_PREFIX = ("accounts.", "activity.", "changelog.")  # accounts.py, activity.py, changelog.py: admin only, also reading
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
    import accounts                                # accounts (/api/users) and the activity log
    import activity
    app.register_blueprint(accounts.bp)
    activity.init(app)
    import changelog
    app.register_blueprint(changelog.bp)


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
           "tokens": [t for t in d.get("tokens") or [] if isinstance(t, dict) and t.get("hash")],
           "reset": d.get("reset") if isinstance(d.get("reset"), dict) else None}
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


# ------------------------------------------------------------------ accounts (brewing.db, users)
def _q(sql, args=(), one=False):
    """A query on the accounts in brewing.db; nothing while it is not open."""
    import brewing
    if not brewing.DB:
        return None if one else []
    try:
        with brewing._conn() as c:
            cur = c.execute(sql, args)
            rows = [dict(r) for r in (cur.fetchmany(1) if one else cur.fetchall())]
    except sqlite3.Error:
        return None if one else []
    return (rows[0] if rows else None) if one else rows


def accounts(cfg=None) -> bool:
    """Accounts are set up: the login is mandatory."""
    return _q("SELECT 1 FROM users LIMIT 1", one=True) is not None


def users() -> list[dict]:
    return _q("SELECT * FROM users WHERE deleted IS NULL ORDER BY id")


def user(uid=None, login=None) -> dict | None:
    if uid is not None:
        return _q("SELECT * FROM users WHERE id=? AND deleted IS NULL", (uid,), one=True)
    if login is not None:
        return _q("SELECT * FROM users WHERE login=? AND deleted IS NULL", (str(login).strip().lower(),), one=True)
    return None


def add_user(u: dict) -> dict:
    """Saves a new account (new_user); with created_by / updated_by of the request."""
    import brewing
    with brewing._conn() as c:
        uid = brewing._insert(c, "users", **u)
    return user(uid=uid)


def set_user(uid: int, **cols) -> dict:
    """Changes an account (updated_by: who made the request)."""
    import brewing
    if "active" in cols:
        cols["active"] = int(bool(cols["active"]))
    with brewing._conn() as c:
        brewing._update(c, "users", uid, **cols)
    return user(uid=uid)


def _raw_user(uid: int, sql: str, args=()):
    """A change that is not a change of the account (last login) or made by no
    one logged in (the command line): without the who-fields of the request."""
    import brewing
    with brewing._conn() as c:
        c.execute(f"UPDATE users SET {sql} WHERE id=?", (*args, uid))


def user_public(u: dict) -> dict:
    return {k: u.get(k) for k in ("id", "login", "name", "role", "created", "created_by", "last_login")} | {
        "active": bool(u.get("active")), "role_label": ROLE_LABEL[u["role"]]}


def new_user(login: str, name: str, role: str, password: str) -> dict:
    """The columns of a new account (not saved); ValueError with the reason."""
    login = str(login or "").strip().lower()
    if not LOGIN_RE.match(login):
        raise ValueError("login name: 2 to 32 characters, a–z, 0–9, dot, dash, underscore; starting with a letter or digit")
    if role not in ROLES:
        raise ValueError("role: " + ", ".join(ROLES))
    check_password(password)
    return {"login": login, "name": " ".join(str(name or "").split())[:60] or login, "role": role,
            "pw": generate_password_hash(password), "active": 1, "session_v": 1}


def check_password(pw):
    if len(str(pw or "")) < MIN_PASSWORD:
        raise ValueError(f"the password needs at least {MIN_PASSWORD} characters")


def _apply_reset(cfg):
    """A password set on the command line (auth.py password <login>): taken over
    here, by the dashboard's own process; an unknown login becomes an admin."""
    r = cfg.get("reset")
    if not r or not r.get("login") or not r.get("pw"):
        return cfg
    import brewing
    if not brewing.DB or brewing.READONLY:
        return cfg
    u = user(login=r["login"])
    if u:
        _raw_user(u["id"], "pw=?, active=1, session_v=session_v+1, updated=?, updated_by='command line'",
                  (r["pw"], time.time()))
    else:
        with brewing._conn() as c:
            brewing._insert(c, "users", login=r["login"], name=r["login"], role="admin", pw=r["pw"], active=1,
                            session_v=1, created_by="command line", updated_by="command line")
    cfg = dict(cfg, reset=None)
    save(cfg)
    _note("password set on the command line", {"login": r["login"], "new_account": not u})
    return load()


def _note(action, detail=None):
    try:
        import activity
        activity.note(action, detail)
    except Exception as e:                         # noqa: BLE001 - the log must never stop a request
        print("[auth] activity:", e, flush=True)


def role_needed(method: str, endpoint: str | None) -> str:
    """The least role for a request (with accounts)."""
    ep = endpoint or ""
    if ep.startswith(ADMIN_PREFIX):
        return "admin"
    if method in READ:
        return "admin" if ep in ADMIN_GET else "read"
    if ep in COMPUTE or ep in SELF:
        return "read"
    if ep in ADMIN:
        return "admin"
    if ep in DOCUMENT:
        return "document"
    return "write"


def own(created_by) -> bool:
    """A document account changes only its own entries; every other role any."""
    if g.get("role") != "document":
        return True
    lg = g.get("login") or ""
    return bool(lg) and (created_by == lg or str(created_by or "").startswith(lg + " (token "))


def me() -> dict:
    """The account of this request for the page (index.html): login, name, role."""
    u = g.get("user")
    if u:
        return {"accounts": True, "login": u["login"], "name": u["name"], "role": g.role,
                "role_label": ROLE_LABEL[g.role]}
    return {"accounts": accounts(), "login": None, "name": None, "role": g.get("role") or "admin",
            "role_label": ROLE_LABEL[g.get("role") or "admin"]}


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
    return render_template("login.html", v=v, accounts=accounts()), code


def check():
    """before_request of the app: who is asking, and may they?"""
    g.who, g.via, g.scope, g.role, g.login, g.user = None, "open", "full", "admin", None, None
    p, m = request.path, request.method
    if request.environ.get(INTERNAL) and m in READ:
        g.via = "internal"
        return None
    if (m, p) in DEVICE:
        g.via = "device"
        return None
    if p.startswith("/static/") or p in PUBLIC:
        return None
    cfg = _apply_reset(load())
    tok = _sent_token()
    if accounts(cfg):
        return _check_account(cfg, tok, p, m)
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
    return _login_needed(p, m)


def _login_needed(p, m):
    if p == "/":
        return login_page()
    if m == "GET" and "text/html" in request.headers.get("Accept", ""):
        return login_page(401)                         # a page opened in the browser (API docs, a download)
    return jsonify({"error": "login required"}), 401


def _check_account(cfg, tok, p, m):
    """With accounts: a token or a browser session of an active account, then its role."""
    if tok is not None:
        t = find_token(tok)
        if not t:
            return jsonify({"error": "invalid token"}), 401
        if (p.startswith("/api/auth/") and p not in TOKEN_OK) or p.startswith("/api/users"):
            return jsonify({"error": "a token cannot manage access"}), 403
        u = user(login=t.get("user")) if t.get("user") else None
        if not u or not u.get("active"):
            return jsonify({"error": f'token "{t["name"]}": its account is deactivated or unknown'}), 401
        scope = t["scope"] if t["scope"] in ROLES else "read"
        g.role = min(scope, u["role"], key=RANK.get)
        g.who, g.via, g.scope, g.login = f'{u["login"]} (token {t["name"]})', "token", g.role, u["login"]
        _touch(t)
    else:
        u = _session_user()
        if not u:
            if request.endpoint in ("auth.login", "auth.logout"):
                return None
            return _login_needed(p, m)
        g.who = g.login = u["login"]
        g.role, g.via, g.scope, g.user = u["role"], "session", u["role"], u
    need = role_needed(m, request.endpoint)
    if RANK[g.role] < RANK[need]:
        return jsonify({"error": f"not allowed for {ROLE_LABEL[g.role]}: this needs {ROLE_LABEL[need]}"}), 403
    return None


def who():
    """For created_by / updated_by: the login ("<login> (token <name>)"); before
    accounts "token:<name>", else None."""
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


def _session_user():
    """The account of this browser: id, login and session_v must match (after a
    restore the same id may be another account)."""
    if session.get("u") is None:
        return None
    u = user(uid=session.get("u"))
    ok = u and u.get("active") and session.get("ul") == u["login"] and session.get("uv") == u.get("session_v")
    return u if ok else None


def _start_session(u):
    session.clear()
    session.permanent = True
    session["u"], session["ul"], session["uv"] = u["id"], u["login"], u["session_v"]


@bp.route("/api/auth/status")
def status():
    """Accounts set up, protection on, password set, logged in, the account."""
    cfg = load()
    acc = accounts(cfg)
    u = _session_user() if acc else None
    return jsonify({"accounts": acc, "protect": acc or cfg["protect"], "password_set": bool(cfg["password"]),
                    "logged_in": bool(u) if acc else _session_ok(cfg), "tokens": len(cfg["tokens"]),
                    "user": user_public(u) if u else None, "roles": [{"key": r, "label": ROLE_LABEL[r]} for r in ROLES],
                    "min_password": MIN_PASSWORD})


@bp.route("/api/auth/whoami")
def whoami():
    """How this request is authorised: via token / session / open, scope, token name, account."""
    tok = g.via == "token" and (g.who or "")
    name = (tok.split(" (token ", 1)[1][:-1] if " (token " in tok else tok[6:]) if tok else None
    return jsonify({"via": g.via, "scope": g.scope, "name": name or None, "login": g.get("login"),
                    "role": g.get("role"), "protect": accounts() or load()["protect"]})


@bp.route("/api/auth/setup", methods=["POST"])
def setup():
    """{login, name, password}: the first account, an admin; from then on the
    login is mandatory. The tokens so far go to it, the old password is dropped."""
    cfg, b = load(), _body()
    if accounts(cfg):
        return _err("accounts are set up already", 409)
    try:
        u = new_user(b.get("login"), b.get("name"), "admin", b.get("password"))
    except ValueError as e:
        return _err(str(e))
    g.who = g.login = u["login"]
    u = add_user({**u, "last_login": time.time()})
    for t in cfg["tokens"]:
        t.setdefault("user", u["login"])
    cfg.update(password=None, protect=False)
    save(cfg)
    _start_session(u)
    return jsonify({"ok": True, "user": user_public(u)})


@bp.route("/api/auth/login", methods=["POST"])
def login():
    """{login, password} (before accounts: {password}): starts a browser session (30 days)."""
    ip, now = request.remote_addr or "?", time.time()
    recent = [t for t in _fails.get(ip, []) if now - t < 600]
    if len(recent) >= MAX_FAILS:
        return _err("too many failed logins - try again in a few minutes", 429)
    cfg, b = _apply_reset(load()), _body()
    pw = str(b.get("password") or "")
    if accounts(cfg):
        u = user(login=str(b.get("login") or ""))
        g.who = u["login"] if u else None
        if not u or not u.get("active") or not check_password_hash(u["pw"], pw):
            _fails[ip] = recent + [now]
            time.sleep(FAIL_DELAY)
            return _err("wrong name or password", 401)
        _fails.pop(ip, None)
        try:
            _raw_user(u["id"], "last_login=?", (now,))
        except sqlite3.Error:                      # a read-only database (newer than this code)
            pass
        _start_session(u)
        return jsonify({"ok": True, "user": user_public(u)})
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
    """{current, new}: one's own password (before accounts: the dashboard
    password); the other sessions of the account end, this one stays."""
    b, cfg = _body(), load()
    if accounts(cfg):
        u = g.get("user")
        if not u:
            return _err("only in the browser, logged in", 403)
        if not check_password_hash(u["pw"], str(b.get("current") or "")):
            time.sleep(FAIL_DELAY)
            return _err("the current password is wrong", 403)
        try:
            check_password(b.get("new"))
        except ValueError as e:
            return _err(str(e))
        u = set_user(u["id"], pw=generate_password_hash(str(b["new"])), session_v=int(u["session_v"]) + 1)
        _start_session(u)
        return jsonify({"ok": True})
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
    """{protect}: switches the old protection on or off (before accounts; on needs a password)."""
    b, cfg = _body(), load()
    if accounts(cfg):
        return _err("with accounts the login is always on", 409)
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


def _mine(t) -> bool:
    return g.get("role") == "admin" or t.get("user") == g.get("login")


@bp.route("/api/auth/tokens", methods=["GET", "POST"])
def tokens():
    """List the tokens (with accounts: an admin all, else one's own) · {name,
    scope}: create one (scope at most one's role); the token is in the reply only."""
    cfg = load()
    acc = accounts(cfg)
    if request.method == "GET":
        return jsonify([_public(t) | {"user": t.get("user")} for t in cfg["tokens"] if not acc or _mine(t)])
    b = _body()
    name = str(b.get("name") or "").strip()[:40]
    if not name:
        return _err("name missing")
    if any(t["name"].lower() == name.lower() for t in cfg["tokens"]):
        return _err(f'a token named "{name}" already exists', 409)
    if acc:
        scope = b.get("scope") if b.get("scope") in ROLES else "read"
        if RANK[scope] > RANK[g.role]:
            return _err(f"a token can do at most what your account may: {ROLE_LABEL[g.role]}", 403)
    else:
        scope = b.get("scope") if b.get("scope") in SCOPES else "read"
    tok = PREFIX + secrets.token_urlsafe(32)
    t = {"id": secrets.token_hex(4), "name": name, "scope": scope, "hash": _hash(tok),
         "prefix": tok[:8], "created": time.time(), "last_used": None}
    if acc:
        t["user"] = g.login
    cfg["tokens"].append(t)
    save(cfg)
    return jsonify({**_public(t), "user": t.get("user"), "token": tok})


@bp.route("/api/auth/tokens/<tid>", methods=["DELETE"])
def token_item(tid):
    """Deletes a token (with accounts: one's own, an admin any): it stops working at once."""
    cfg = load()
    t = next((x for x in cfg["tokens"] if x["id"] == tid), None)
    if not t or (accounts(cfg) and not _mine(t)):
        return _err("no such token", 404)
    cfg["tokens"] = [x for x in cfg["tokens"] if x["id"] != tid]
    save(cfg)
    return jsonify({"ok": True})


def _cli_password(login: str):
    """auth.py password <login>: a new password, taken over by the running dashboard."""
    import getpass
    login = login.strip().lower()
    if not LOGIN_RE.match(login):
        sys.exit("not a valid login name")
    pw = getpass.getpass(f"new password for {login}: ")
    if pw != getpass.getpass("again: "):
        sys.exit("the two passwords differ")
    try:
        check_password(pw)
    except ValueError as e:
        sys.exit(str(e))
    c = load()
    known = bool(user(c, login=login))
    c["reset"] = {"login": login, "pw": generate_password_hash(pw), "ts": time.time()}
    save(c)
    return known


if __name__ == "__main__":                         # venv/bin/python auth.py off | password <login>
    args = sys.argv[1:]
    if args != ["off"] and not (len(args) == 2 and args[0] == "password"):
        sys.exit("usage: venv/bin/python auth.py password <login>   (a new password; unknown: a new admin)\n"
                 "       venv/bin/python auth.py off                (before accounts: switch the protection off)")
    DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    if args[0] == "password":
        known = _cli_password(args[1])
        msg = (f"new password for {args[1]} saved" if known else f"{args[1]} will be a new admin account") + \
              " - the dashboard takes it over with the next request"
    else:
        c = load()
        if accounts(c):
            sys.exit("accounts are set up: use  venv/bin/python auth.py password <login>")
        c["protect"] = False
        save(c)
        msg = "protection off - the dashboard is open in the network again"
    if hasattr(os, "geteuid") and os.geteuid() == 0:   # run as root: keep the file the service user's
        st = os.stat(DATA)
        os.chown(_path(), st.st_uid, st.st_gid)
    print(msg)
