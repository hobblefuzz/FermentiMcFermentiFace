#!/bin/sh
# Builds desktop/dist/FermentiMcFermentiFace.app for this Mac (its architecture),
# not signed: the first start needs right-click → Open (or System Settings →
# Privacy & Security → Open anyway).
#   sh desktop/build_mac.sh        PYTHON=/path/to/python3 to choose the Python
set -e
cd "$(dirname "$0")"
D=$(pwd)
DASH=$(cd .. && pwd)
PY=${PYTHON:-python3}
[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
mkdir -p build
.venv/bin/python make_icon.py build/icon.png
.venv/bin/pyinstaller --noconfirm --clean --log-level WARN --windowed \
  --name FermentiMcFermentiFace \
  --osx-bundle-identifier io.github.hobblefuzz.fermentimcfermentiface \
  --icon "$D/build/icon.png" \
  --paths "$DASH" \
  --add-data "$DASH/static:static" \
  --add-data "$DASH/templates:templates" \
  --add-data "$DASH/mcpb:mcpb" \
  --distpath "$D/dist" --workpath "$D/build/pyinstaller" --specpath "$D/build" \
  "$D/app.py"
echo "built: $D/dist/FermentiMcFermentiFace.app"
