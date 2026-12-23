"""Builds the desktop app (app.py) for the system it runs on, with PyInstaller.

  python desktop/build.py [--smoke]
needs desktop/requirements.txt (Flask, pywebview except on Linux, PyInstaller,
Pillow). --smoke: then starts the built app once with a temporary data folder
and checks it (app.py --smoke); a failure ends with exit code 1. If only the
app window failed (macOS, Windows: the web view of the machine), a warning.

Result in desktop/dist/ (not signed):
  macOS    FermentiMcFermentiFace.app, packed FermentiMcFermentiFace-<version>-macos-<arch>.zip
  Windows  FermentiMcFermentiFace/FermentiMcFermentiFace.exe, packed ...-windows-x64.zip
  Linux    FermentiMcFermentiFace/FermentiMcFermentiFace, packed ...-linux-x64.tar.gz
Each package holds LICENSE.txt and THIRD-PARTY-LICENSES.txt (macOS: in the
app, Contents/Resources).
"""

import glob
import importlib.metadata
import json
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile

D = os.path.dirname(os.path.abspath(__file__))
DASH = os.path.dirname(D)
sys.path.insert(0, DASH)

import version  # noqa: E402

NAME = "FermentiMcFermentiFace"
BUNDLE_ID = "io.github.hobblefuzz.fermentimcfermentiface"
DIST, WORK = os.path.join(D, "dist"), os.path.join(D, "build")
SYSTEM = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")
ARCH = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())


def build():
    import PyInstaller.__main__
    os.makedirs(WORK, exist_ok=True)
    icon = os.path.join(D, "icon.png")                        # made by make_logo.js
    with open(os.path.join(WORK, "build.json"), "w") as f:    # the packed app has no git: version.py reads this
        json.dump(version.from_git(), f)
    data = lambda name: f"{os.path.join(DASH, name)}{os.pathsep}{name}"
    args = [os.path.join(D, "app.py"), "--noconfirm", "--clean", "--log-level", "WARN", "--windowed",
            "--name", NAME, "--icon", icon, "--paths", DASH,
            "--add-data", data("static"), "--add-data", data("templates"), "--add-data", data("mcpb"),
            "--add-data", f"{os.path.join(WORK, 'build.json')}{os.pathsep}.",
            "--python-option", "X utf8_mode=1",               # files as UTF-8 also on Windows
            "--distpath", DIST, "--workpath", os.path.join(WORK, "pyinstaller"), "--specpath", WORK]
    if SYSTEM == "macos":
        args += ["--osx-bundle-identifier", BUNDLE_ID]
    if SYSTEM == "linux":
        args += ["--exclude-module", "webview"]               # the browser and a small Tk window
    else:
        args += ["--exclude-module", "tkinter", "--exclude-module", "_tkinter"]   # the app's own window
    PyInstaller.__main__.run(args)
    app = os.path.join(DIST, f"{NAME}.app")
    texts = os.path.join(app, "Contents", "Resources") if SYSTEM == "macos" else os.path.join(DIST, NAME)
    shutil.copy(os.path.join(DASH, "..", "LICENSE"), os.path.join(texts, "LICENSE.txt"))
    with open(os.path.join(texts, "THIRD-PARTY-LICENSES.txt"), "w", encoding="utf-8") as f:
        f.write(licenses())
    if SYSTEM == "macos":
        plist = os.path.join(app, "Contents", "Info.plist")
        with open(plist, "rb") as f:
            info = plistlib.load(f)
        info["CFBundleShortVersionString"] = info["CFBundleVersion"] = version.VERSION.split("-")[0]
        with open(plist, "wb") as f:
            plistlib.dump(info, f)
        # the change broke the seal of the app: seal it again (ad hoc, no developer signature)
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", app], check=True)


def licenses() -> str:
    """The licences of what is packed into the app: Python, the packages with
    all they need, the start program of PyInstaller, on Linux the libraries
    of the system."""
    from packaging.requirements import Requirement              # needed by PyInstaller, so it is there
    parts, seen, todo = [], set(), ["Flask", "pywebview"]

    def add(name, about, files):
        texts = []
        for p in files:
            with open(p, encoding="utf-8", errors="replace") as f:
                texts.append(f.read().strip())
        parts.append((name, about, "\n\n".join(dict.fromkeys(texts))))

    def add_package(name):
        try:
            d = importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:          # not used on this system
            return []
        m = d.metadata
        files = [d.locate_file(f) for f in d.files or [] if any(w in f.name.upper() for w in ("LICEN", "COPYING", "NOTICE"))]
        kind = m.get("License-Expression") or (m.get("License") or "").strip().split("\n")[0]
        add(f"{m['Name']} {d.version}", " · ".join(x for x in (kind, m.get("Author"), f"https://pypi.org/project/{m['Name']}/") if x),
            [f for f in files if os.path.isfile(f)])
        return d.requires or []

    std = sysconfig.get_path("stdlib")
    own = [p for p in (os.path.join(sys.base_prefix, "LICENSE.txt"), os.path.join(std, "LICENSE.txt")) if os.path.isfile(p)]
    if not own:
        print("::warning::the licence text of Python was not found")
    add(f"Python {platform.python_version()}", "https://docs.python.org/3/license.html", own[:1])
    while todo:
        name = todo.pop(0)
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        for r in map(Requirement, add_package(name)):
            if r.marker is None or r.marker.evaluate({"extra": ""}):
                todo.append(r.name)
    add_package("pyinstaller")
    if SYSTEM == "linux" and shutil.which("dpkg"):
        owners = set()
        for p in glob.glob(os.path.join(DIST, NAME, "_internal", "*.so*")):
            r = subprocess.run(["dpkg", "-S", f"*/{os.path.basename(p)}"], capture_output=True, text=True)
            owners |= {line.split(":")[0] for line in r.stdout.splitlines()[:1]}
        for o in sorted(owners):
            text = f"/usr/share/doc/{o}/copyright"
            add(o, "library of the system", [text] if os.path.isfile(text) else [])
    line = "=" * 78
    return (f"{NAME} contains the following programs of others.\n\n" + "\n".join(f"- {n} ({a})" for n, a, _ in parts) + "\n"
            + "".join(f"\n{line}\n{n}\n{a}\n{line}\n\n{t or 'The package comes without the text of its licence.'}\n" for n, a, t in parts))


def executable() -> str:
    if SYSTEM == "macos":
        return os.path.join(DIST, f"{NAME}.app", "Contents", "MacOS", NAME)
    return os.path.join(DIST, NAME, NAME + (".exe" if SYSTEM == "windows" else ""))


def pack() -> str:
    base = os.path.join(DIST, f"{NAME}-{version.VERSION}-{SYSTEM}-{ARCH}")
    for ext in (".zip", ".tar.gz"):
        if os.path.exists(base + ext):
            os.remove(base + ext)
    if SYSTEM == "macos":
        shutil.rmtree(os.path.join(DIST, NAME), ignore_errors=True)       # the folder beside the .app
        subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent",
                        os.path.join(DIST, f"{NAME}.app"), base + ".zip"], check=True)   # keeps links and rights
        return base + ".zip"
    if SYSTEM == "windows":
        return shutil.make_archive(base, "zip", DIST, NAME)
    with tarfile.open(base + ".tar.gz", "w:gz") as t:
        t.add(os.path.join(DIST, NAME), arcname=NAME)
    return base + ".tar.gz"


def smoke() -> bool:
    """False if the app failed; a failure of its window only warns."""
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "FMCFF_DATA": tmp}
        r = subprocess.run([executable(), "--smoke"], env=env, timeout=180)
        try:
            with open(os.path.join(tmp, "desktop.log"), encoding="utf-8") as f:
                print(f.read())
        except OSError:
            print("(no desktop.log)")
        if r.returncode == 2:
            print("::warning::the app works, but its window did not open here (see [smoke] app window)")
        return r.returncode in (0, 2)


def main():
    build()
    print("built:", executable())
    print("packed:", pack())
    if "--smoke" in sys.argv[1:] and not smoke():
        sys.exit(1)


if __name__ == "__main__":
    main()
