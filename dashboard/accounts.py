"""User accounts (System → Users): an admin creates accounts and gives them
a role (auth.py: read, document, write, admin). Accounts are deactivated,
never deleted: their name stays in the change log. The last active admin
can neither lose the role nor be deactivated. Changes are in the activity
log (activity.py) with the request, never with a password.

Endpoints (admin, in the browser; tokens never manage access):
  GET  /api/users          the accounts (no password hashes)
  POST /api/users          {login, name, role, password}
  PUT  /api/users/<id>     {name?, role?, active?, password?}: a new password
                           or deactivating ends the account's sessions
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request
from werkzeug.security import generate_password_hash

import auth

bp = Blueprint("accounts", __name__)


def _err(msg, code=400):
    return jsonify({"error": msg}), code


def _body():
    b = request.get_json(silent=True)
    return b if isinstance(b, dict) else {}


def _admins(but=None) -> int:
    return sum(1 for u in auth.users() if u["role"] == "admin" and u["active"] and u["id"] != but)


@bp.route("/api/users", methods=["GET", "POST"])
def users():
    """The accounts · {login, name, role, password}: a new one."""
    if request.method == "GET":
        return jsonify([auth.user_public(u) for u in auth.users()])
    b = _body()
    try:
        u = auth.new_user(b.get("login"), b.get("name"), b.get("role") or "read", b.get("password"))
    except ValueError as e:
        return _err(str(e))
    if auth.user(login=u["login"]):
        return _err(f'an account "{u["login"]}" exists already (deactivated accounts keep their name)', 409)
    return jsonify(auth.user_public(auth.add_user(u)))


@bp.route("/api/users/<int:uid>", methods=["PUT"])
def user_item(uid):
    """{name?, role?, active?, password?}: changes an account."""
    b = _body()
    u = auth.user(uid=uid)
    if not u:
        return _err("no such account", 404)
    role = b.get("role", u["role"])
    active = bool(b["active"]) if "active" in b else bool(u["active"])
    if role not in auth.ROLES:
        return _err("role: " + ", ".join(auth.ROLES))
    if u["role"] == "admin" and u["active"] and (role != "admin" or not active) and not _admins(but=u["id"]):
        return _err("this is the last active admin: make another account admin first", 409)
    cols = {"role": role, "active": active}
    if b.get("password"):
        try:
            auth.check_password(b["password"])
        except ValueError as e:
            return _err(str(e))
        cols["pw"] = generate_password_hash(str(b["password"]))
    if "name" in b:
        cols["name"] = " ".join(str(b["name"] or "").split())[:60] or u["login"]
    if "pw" in cols or (u["active"] and not active):    # a role change applies with the next request
        cols["session_v"] = int(u["session_v"]) + 1
    return jsonify(auth.user_public(auth.set_user(uid, **cols)))
