"""FermentiMcFermentiFace as a desktop app: the dashboard in its own window.

The dashboard's server runs inside the app on 127.0.0.1 (port 18080, another
free one if that is taken; desktop_mode.py). Data in the user's folder:
  macOS    ~/Library/Application Support/FermentiMcFermentiFace
  Windows  %APPDATA%\\FermentiMcFermentiFace
  Linux    $XDG_DATA_HOME/FermentiMcFermentiFace (~/.local/share/...)
FMCFF_DATA overrides it. The log of the server: desktop.log there.

Menu Dashboard: Open in browser, Show data folder. Closing the window ends
the app. A restored backup restarts the app.

Run from the source:  desktop/.venv/bin/python desktop/app.py
Build the app:        desktop/build_mac.sh
"""

import logging
import os
import subprocess
import sys
import threading
import webbrowser

NAME = "FermentiMcFermentiFace"
PORT = 18080
LOG_MAX = 5 * 1024 * 1024
HERE = os.path.dirname(os.path.abspath(__file__))
if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(HERE))          # dashboard/: server.py and its modules


def data_dir() -> str:
    if os.environ.get("FMCFF_DATA"):
        return os.environ["FMCFF_DATA"]
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    elif os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, NAME)


def _log_to(path: str):
    """A packed app has no terminal: the server's output goes to the log file."""
    try:
        if os.path.getsize(path) > LOG_MAX:
            os.replace(path, path + ".1")
    except OSError:
        pass
    f = open(path, "a", buffering=1, encoding="utf-8")
    sys.stdout = sys.stderr = f


def _reveal(path: str):
    if sys.platform == "darwin":
        subprocess.Popen(["open", path])
    elif os.name == "nt":
        os.startfile(path)                               # noqa: S606 - a folder of the user
    else:
        subprocess.Popen(["xdg-open", path])


def _relaunch(data: str | None):
    """Start the app anew once this one has ended (after a restore); data: a
    data folder given by FMCFF_DATA, kept (the environment passes on, except
    through "open")."""
    exe = sys.executable
    if getattr(sys, "frozen", False) and sys.platform == "darwin" and ".app/Contents/MacOS/" in exe:
        bundle = exe[:exe.index(".app/") + 4]
        env = ["--env", f"FMCFF_DATA={data}"] if data else []
        cmd = ["/bin/sh", "-c", 'sleep 1; exec open "$@"', "sh", *env, bundle]
    elif getattr(sys, "frozen", False):
        cmd = ["/bin/sh", "-c", 'sleep 1; exec "$0"', exe] if os.name != "nt" else [exe]
    else:
        cmd = ["/bin/sh", "-c", 'sleep 1; exec "$0" "$@"', exe, *sys.argv] if os.name != "nt" else [exe, *sys.argv]
    subprocess.Popen(cmd, start_new_session=True)


def main():
    given = os.environ.get("FMCFF_DATA")
    data = data_dir()
    os.makedirs(data, exist_ok=True)
    os.environ["FMCFF_DATA"] = data
    os.environ["FMCFF_DESKTOP"] = "1"
    if getattr(sys, "frozen", False):
        _log_to(os.path.join(data, "desktop.log"))
    logging.getLogger("werkzeug").setLevel(logging.WARNING)   # no line per request (nor the key in the log)

    import webview
    from webview.menu import Menu, MenuAction
    from werkzeug.serving import make_server

    import backup
    import desktop_mode
    import server

    try:
        srv = make_server("127.0.0.1", PORT, server.app, threaded=True)
    except OSError:
        srv = make_server("127.0.0.1", 0, server.app, threaded=True)
    url = f"http://127.0.0.1:{srv.server_port}/?{desktop_mode.PARAM}={desktop_mode.key(data)}"
    print(f"[desktop] {NAME} on 127.0.0.1:{srv.server_port}, data in {data}", flush=True)
    server.background()
    threading.Thread(target=srv.serve_forever, name="http", daemon=True).start()

    def restart():
        def go():
            srv.shutdown()
            _relaunch(given)
            os._exit(0)
        threading.Timer(0.5, go).start()
        return True
    backup.RESTART = restart

    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    webview.create_window(NAME, url, width=1320, height=900, min_size=(420, 560),
                          text_select=True, zoomable=True, background_color="#0f1216")
    menu = [Menu("Dashboard", [MenuAction("Open in browser", lambda: webbrowser.open(url)),
                               MenuAction("Show data folder", lambda: _reveal(data))])]
    webview.start(private_mode=False, menu=menu)
    srv.shutdown()


if __name__ == "__main__":
    main()
