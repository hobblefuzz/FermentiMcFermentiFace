#!/bin/sh
# Builds the Mac app on this Mac (its architecture) and checks it:
# desktop/dist/FermentiMcFermentiFace.app and ...-macos-<arch>.zip (build.py).
#   sh desktop/build_mac.sh        PYTHON=/path/to/python3 to choose the Python
set -e
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
.venv/bin/python build.py --smoke
