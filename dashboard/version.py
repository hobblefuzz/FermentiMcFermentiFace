"""The version of the dashboard and the desktop app.

  VERSION   MAJOR.MINOR.PATCH, before a release with -beta.N (semver.org);
            the release on GitHub has the tag v<VERSION>.
            PATCH: repairs, MINOR: new functions, MAJOR: a change that breaks
            something for users (e.g. the API).
Raised together with an entry in CHANGELOG.md; tests/test_version.py checks
that both agree. The database has its own number (brewing.SCHEMA_VERSION).

A copy between two releases names its commit as well. It comes from git (a
server installed by deploy/install.sh) or from build.json (the packed app,
written by desktop/build.py).
"""

import json
import os
import re
import subprocess

VERSION = "0.9.0-beta.2"
HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, "build.json")
_info = None


def label(v: str = VERSION) -> str:
    """0.9.0-beta.1 -> 0.9.0 beta 1"""
    return re.sub(r"-([a-z]+)\.(\d+)$", r" \1 \2", v)


def _git(*args) -> str:
    r = subprocess.run(["git", "-C", HERE, *args], capture_output=True, text=True, timeout=5)
    return r.stdout.strip() if r.returncode == 0 else ""


def from_git() -> dict:
    """{commit, release}: release = this very commit has the tag of VERSION."""
    try:
        commit = _git("rev-parse", "--short", "HEAD")
        return {"commit": commit, "release": bool(commit) and f"v{VERSION}" in _git("tag", "--points-at", "HEAD").split()}
    except (OSError, subprocess.SubprocessError):             # no git, no repository
        return {"commit": "", "release": False}


def info() -> dict:
    """{version, label, commit, release}, found out once per start."""
    global _info
    if _info is None:
        try:
            with open(BUILD) as f:
                b = json.load(f)
            b = {"commit": str(b.get("commit") or ""), "release": bool(b.get("release"))}
        except (OSError, ValueError):
            b = from_git()
        _info = {"version": VERSION, "label": label(), **b}
    return dict(_info)
