"""Builds the desktop app (app.py) for the system it runs on, with PyInstaller.

  python desktop/build.py [--smoke]
needs desktop/requirements.txt (Flask, pywebview except on Linux, PyInstaller,
Pillow). --smoke: then starts the built app once with a temporary data folder
and checks it (app.py --smoke); a failure ends with exit code 1. If only the
app window failed (macOS, Windows: the web view of the machine), a warning.

Result in desktop/dist/ (not signed):
  macOS    FermentiMcFermentiFace.app, packed FermentiMcFermentiFace-macos-<arch>.zip
  Windows  FermentiMcFermentiFace/FermentiMcFermentiFace.exe, packed ...-windows-x64.zip
  Linux    FermentiMcFermentiFace/FermentiMcFermentiFace, packed ...-linux-x64.tar.gz
"""

import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile

D = os.path.dirname(os.path.abspath(__file__))
DASH = os.path.dirname(D)
NAME = "FermentiMcFermentiFace"
BUNDLE_ID = "io.github.hobblefuzz.fermentimcfermentiface"
DIST, WORK = os.path.join(D, "dist"), os.path.join(D, "build")
SYSTEM = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")
ARCH = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())


def build():
    import PyInstaller.__main__
    os.makedirs(WORK, exist_ok=True)
    icon = os.path.join(WORK, "icon.png")
    subprocess.run([sys.executable, os.path.join(D, "make_icon.py"), icon], check=True)
    data = lambda name: f"{os.path.join(DASH, name)}{os.pathsep}{name}"
    args = [os.path.join(D, "app.py"), "--noconfirm", "--clean", "--log-level", "WARN", "--windowed",
            "--name", NAME, "--icon", icon, "--paths", DASH,
            "--add-data", data("static"), "--add-data", data("templates"), "--add-data", data("mcpb"),
            "--python-option", "X utf8_mode=1",               # files as UTF-8 also on Windows
            "--distpath", DIST, "--workpath", os.path.join(WORK, "pyinstaller"), "--specpath", WORK]
    if SYSTEM == "macos":
        args += ["--osx-bundle-identifier", BUNDLE_ID]
    if SYSTEM == "linux":
        args += ["--exclude-module", "webview"]               # the browser and a small Tk window
    else:
        args += ["--exclude-module", "tkinter", "--exclude-module", "_tkinter"]   # the app's own window
    PyInstaller.__main__.run(args)


def executable() -> str:
    if SYSTEM == "macos":
        return os.path.join(DIST, f"{NAME}.app", "Contents", "MacOS", NAME)
    return os.path.join(DIST, NAME, NAME + (".exe" if SYSTEM == "windows" else ""))


def pack() -> str:
    base = os.path.join(DIST, f"{NAME}-{SYSTEM}-{ARCH}")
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
