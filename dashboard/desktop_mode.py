"""The dashboard as a desktop app (desktop/app.py): on this computer only.

server.py calls init() when FMCFF_DESKTOP=1. The server then listens on
127.0.0.1 and lets a request through only
  - for the host 127.0.0.1 or localhost (a web page cannot reach it under
    another name, DNS rebinding), and
  - with the app's cookie, which /?app_key=<key> sets: the app's window and
    its menu "Open in browser" open that address. A web page in the browser
    cannot send the cookie (SameSite=Strict), so it cannot change anything.
Requests with an API token pass on to auth.py, which checks the token (MCP,
Claude Desktop, scripts on this computer); so do the server's own reads of
its API (auth.INTERNAL: Home page, integrations), which no request from
outside can mark.

The key is kept in data/desktop.key (0600), so a browser that was opened from
the app stays signed in across restarts of the app.

Unsaved entries: static/desktop.js reports for each page (the app's window,
a browser tab) whether it has entries that are not saved yet
(POST /api/desktop/unsaved); the app asks before it quits while one has.
"""

import hmac
import os
import secrets

from flask import Response, redirect, request

import auth

FILE = "desktop.key"
COOKIE = "fmcff_desktop"
PARAM = "app_key"
HOSTS = ("127.0.0.1", "localhost")
YEAR = 365 * 86400
UNSAVED = "/api/desktop/unsaved"

_key = ""
_unsaved: set[str] = set()          # the pages with unsaved entries


def unsaved() -> bool:
    """Whether a page of the dashboard has entries that are not saved yet."""
    return bool(_unsaved)


def _report():
    d = request.get_json(silent=True)
    page = str(d.get("page", ""))[:64] if isinstance(d, dict) else ""
    if not page:
        return Response("page missing", 400, mimetype="text/plain")
    if d.get("on"):
        _unsaved.add(page)
    else:
        _unsaved.discard(page)
    return Response(status=204)


def key(data_dir: str) -> str:
    """The app's key, made on the first start."""
    p = os.path.join(data_dir, FILE)
    try:
        with open(p) as f:
            k = f.read().strip()
        if len(k) >= 32:
            return k
    except OSError:
        pass
    k = secrets.token_urlsafe(32)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(k)
    return k


def init(app, data_dir: str):
    """Register the check; call before auth.init so it runs first."""
    global _key
    _key = key(data_dir)
    app.before_request(check)


def _token_sent() -> bool:
    return request.headers.get("Authorization", "").startswith("Bearer ") or bool(request.args.get("token"))


def check():
    if request.environ.get(auth.INTERNAL) and request.method in auth.READ:
        return None
    host = (request.host or "").rsplit(":", 1)[0].strip("[]")
    if host not in HOSTS:
        return Response("Not here: the desktop app answers on 127.0.0.1 only.", 403, mimetype="text/plain")
    sent = request.args.get(PARAM)
    if sent is not None:
        if not hmac.compare_digest(sent, _key):
            return Response("Wrong key.", 403, mimetype="text/plain")
        r = redirect(request.path)                     # the key does not stay in the address bar
        r.set_cookie(COOKIE, _key, max_age=YEAR, httponly=True, samesite="Strict")
        return r
    if hmac.compare_digest(request.cookies.get(COOKIE, ""), _key):
        return _report() if request.path == UNSAVED and request.method == "POST" else None
    if _token_sent():
        return None
    return Response(
        "<!doctype html><meta charset=utf-8><title>FermentiMcFermentiFace</title>"
        "<body style='font:15px system-ui;margin:3rem;max-width:34rem'>"
        "<h2>Open the dashboard from the app</h2><p>This dashboard runs in the FermentiMcFermentiFace app. "
        "To use it in a browser, choose <b>Dashboard → Open in browser</b> in the app's menu.</p>",
        403, mimetype="text/html")
