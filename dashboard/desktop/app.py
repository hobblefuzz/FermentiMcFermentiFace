"""FermentiMcFermentiFace as a desktop app.

The dashboard's server runs inside the app on 127.0.0.1 (port 18080, another
free one if that is taken; desktop_mode.py). Data in the user's folder:
  macOS    ~/Library/Application Support/FermentiMcFermentiFace
  Windows  %APPDATA%\\FermentiMcFermentiFace
  Linux    $XDG_DATA_HOME/FermentiMcFermentiFace (~/.local/share/...)
FMCFF_DATA overrides it. The log of the server: desktop.log there.

Window (macOS, Windows; pywebview): the dashboard in the app's window; menu
Dashboard: Open in browser, Show data folder. Closing the window ends the app.
Browser (Linux; on macOS / Windows if the web view is missing; --browser or
FMCFF_BROWSER=1): the dashboard opens in the default browser, a small window
keeps the app (Open dashboard, Data folder, Quit); without Tk or a display the
app runs until it is ended.
Quitting while a page of the dashboard (the window, a browser tab) has
unsaved entries: the app asks first.

Started again while it runs: opens the dashboard in the browser and ends.
A restored backup restarts the app (--restarted: wait for the port).

  app.py [--browser] [--smoke]
  --smoke  start, check pages, API and the key, end: exit code 0 = fine (the builds);
           with the app window (not --browser, not on Linux) it also opens the
           dashboard in it: exit code 2 if only that fails
Run from the source:  desktop/.venv/bin/python desktop/app.py
Build:                python desktop/build.py   (desktop/build_mac.sh on a Mac)
"""

import logging
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

NAME = "FermentiMcFermentiFace"
PORT = 18080
LOG_MAX = 5 * 1024 * 1024
FROZEN = getattr(sys, "frozen", False)
HERE = os.path.dirname(os.path.abspath(__file__))
if not FROZEN:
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


def _get(url: str, cookie: str | None = None, timeout: float = 5):
    """(status, body); an HTTP error status raises urllib.error.HTTPError."""
    import desktop_mode
    h = {"Cookie": f"{desktop_mode.COOKIE}={cookie}"} if cookie else {}
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
        return r.status, r.read()


def _running(key: str) -> bool:
    """This app with these data answers on PORT already."""
    try:
        st, body = _get(f"http://127.0.0.1:{PORT}/api/prefs", key, 2)
        return st == 200 and b'"devices"' in body
    except (OSError, ValueError):
        return False


def _serve(app, wait: float):
    """The server on PORT (waiting up to `wait` s for it to be free), else on a free port."""
    from werkzeug.serving import make_server
    end = time.time() + wait
    while True:
        try:
            return make_server("127.0.0.1", PORT, app, threaded=True)
        except OSError:
            if time.time() >= end:
                return make_server("127.0.0.1", 0, app, threaded=True)
            time.sleep(0.3)


def _relaunch(data: str | None, args: list[str]):
    """Start the app anew with the same options; it waits until this one has
    ended (after a restore). data: a data folder given by FMCFF_DATA, kept
    ("open" does not pass the environment on)."""
    exe = sys.executable
    args = [a for a in args if a not in ("--restarted", "--smoke")] + ["--restarted"]
    if FROZEN and sys.platform == "darwin" and ".app/Contents/MacOS/" in exe:
        bundle = exe[:exe.index(".app/") + 4]
        env = ["--env", f"FMCFF_DATA={data}"] if data else []
        # "open" would only bring this instance to the front: once it has ended
        subprocess.Popen(["/bin/sh", "-c", 'sleep 1; exec open "$@"', "sh", *env, bundle, "--args", *args],
                         start_new_session=True)
        return
    cmd = [exe, *args] if FROZEN else [exe, os.path.abspath(sys.argv[0]), *args]
    if os.name == "nt":
        subprocess.Popen(cmd, creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        subprocess.Popen(cmd, start_new_session=True)


def _smoke(base: str, key: str) -> bool:
    """The checks of a build: pages, API, the key."""
    ok = True
    try:
        _get(base + "api/prefs")
        print("[smoke] without the key: answered (FAIL)")
        ok = False
    except urllib.error.HTTPError as e:
        print(f"[smoke] without the key: {e.code} {'ok' if e.code == 403 else 'FAIL'}")
        ok = e.code == 403
    for path, want in (("", b"<title>"), ("api/templates", b'"name"'), ("api/prefs", b'"devices":false'),
                       ("static/desktop.js", b"saveFile"), ("static/brewing_forms.js", b"waysSheet"),
                       ("api/power", b'"available":false'), ("api/openapi.json", b'"paths"')):
        try:
            st, body = _get(base + path, key)
            good = st == 200 and want in body.replace(b" ", b"")
        except (OSError, ValueError) as e:
            st, good = e, False
        print(f"[smoke] /{path}: {st} {'ok' if good else 'FAIL'}")
        ok = ok and good
    print("[smoke] " + ("passed" if ok else "FAILED"), flush=True)
    return ok


def _smoke_window(url: str) -> bool:
    """Open the dashboard in the app's window, read the page, close it."""
    import webview
    out = {}

    def check(w):
        try:
            if not w.events.loaded.wait(90):
                out["error"] = "not loaded within 90 s"
                return
            time.sleep(2)
            out["title"] = w.evaluate_js("document.title")
            out["page"] = w.evaluate_js("typeof window.saveFile + ' ' + document.querySelectorAll('nav button').length")
        except Exception as e:                                   # noqa: BLE001 - reported below
            out["error"] = f"{type(e).__name__}: {e}"
        finally:
            w.destroy()
    try:
        w = webview.create_window(NAME, url, width=900, height=700)
        webview.start(check, w, gui="edgechromium" if os.name == "nt" else None)
    except Exception as e:                                       # noqa: BLE001 - no pywebview or no web view
        out["error"] = f"{type(e).__name__}: {e}"
    page = str(out.get("page") or "").split()
    ok = out.get("title") == NAME and page[:1] == ["function"] and int(page[1]) > 5 if len(page) == 2 else False
    print(f"[smoke] app window: {out} {'ok' if ok else 'FAIL'}", flush=True)
    return ok


UNSAVED_ASK = "The dashboard has unsaved changes. Quit anyway and lose them?"


def _window(url: str, data: str):
    """The dashboard in the app's window (pywebview); raises if there is no web view."""
    import webview
    from webview.menu import Menu, MenuAction

    import desktop_mode
    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    win = webview.create_window(NAME, url, width=1320, height=900, min_size=(420, 560),
                                text_select=True, zoomable=True, background_color="#0f1216",
                                localization={"global.quitConfirmation": UNSAVED_ASK})

    def closing():                  # pywebview asks after this (closing the window, Cmd+Q) if confirm_close
        win.confirm_close = desktop_mode.unsaved()
    win.events.closing += closing
    menu = [Menu("Dashboard", [MenuAction("Open in browser", lambda: webbrowser.open(url)),
                               MenuAction("Show data folder", lambda: _reveal(data))])]
    gui = "edgechromium" if os.name == "nt" else None          # never the old Internet Explorer view
    webview.start(gui=gui, private_mode=False, storage_path=os.path.join(data, "webview"), menu=menu)


def _browser(url: str, data: str, icon: str, open_now: bool):
    """The dashboard in the default browser and a small window that keeps the app."""
    if open_now:
        webbrowser.open(url)
    plain = url.split("?")[0]
    try:
        import tkinter as tk
        root = tk.Tk()
    except Exception as e:                                       # noqa: BLE001 - no Tk, no display
        print(f"[desktop] no window ({e}); the dashboard: {plain}; end the app to stop it", flush=True)
        threading.Event().wait()
        return
    root.title(NAME)
    root.resizable(False, False)
    try:
        root.iconphoto(True, tk.PhotoImage(file=icon))
    except Exception:                                           # noqa: BLE001 - the icon is a nicety
        pass
    f = tk.Frame(root, padx=18, pady=14)
    f.pack()
    tk.Label(f, text=NAME, font=("TkDefaultFont", 13, "bold")).pack(anchor="w")
    tk.Label(f, text=f"The dashboard runs at {plain}\nClosing this window ends it.", justify="left").pack(
        anchor="w", pady=(4, 10))
    row = tk.Frame(f)
    row.pack(anchor="w")
    asking = []

    def ask():
        import desktop_mode
        from tkinter import messagebox
        if asking:
            return
        asking.append(1)
        try:
            if not desktop_mode.unsaved() or messagebox.askokcancel(NAME, UNSAVED_ASK, icon="warning", parent=root):
                root.destroy()
        finally:
            asking.clear()

    def quit_():                    # the question after the click (macOS: Tk ends on a dialog inside the close)
        root.after(50, ask)
    root.protocol("WM_DELETE_WINDOW", quit_)
    for text, cmd in (("Open dashboard", lambda: webbrowser.open(url)), ("Data folder", lambda: _reveal(data)),
                      ("Quit", quit_)):
        tk.Button(row, text=text, command=cmd).pack(side="left", padx=(0, 6))
    root.mainloop()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    args = set(argv)
    smoke, restarted = "--smoke" in args, "--restarted" in args
    given = os.environ.get("FMCFF_DATA")
    data = data_dir()
    os.makedirs(data, exist_ok=True)
    os.environ["FMCFF_DATA"] = data
    os.environ["FMCFF_DESKTOP"] = "1"
    if FROZEN:
        _log_to(os.path.join(data, "desktop.log"))
    logging.getLogger("werkzeug").setLevel(logging.WARNING)   # no line per request (nor the key in the log)

    import desktop_mode
    key = desktop_mode.key(data)
    if not (smoke or restarted) and _running(key):
        webbrowser.open(f"http://127.0.0.1:{PORT}/?{desktop_mode.PARAM}={key}")
        return 0

    import backup
    import server
    srv = _serve(server.app, 15 if restarted else 0)
    base = f"http://127.0.0.1:{srv.server_port}/"
    url = f"{base}?{desktop_mode.PARAM}={key}"
    print(f"[desktop] {NAME} on 127.0.0.1:{srv.server_port}, data in {data}", flush=True)
    threading.Thread(target=srv.serve_forever, name="http", daemon=True).start()
    browser = "--browser" in args or os.environ.get("FMCFF_BROWSER") == "1"
    if smoke:
        ok = _smoke(base, key)
        win = ok and (browser or sys.platform.startswith("linux") or _smoke_window(url))
        srv.shutdown()
        return 0 if win else 1 if not ok else 2
    server.background()

    def restart():
        def go():
            srv.shutdown()
            _relaunch(given, argv)
            os._exit(0)
        threading.Timer(0.5, go).start()
        return True
    backup.RESTART = restart

    if not browser:
        try:
            _window(url, data)
        except Exception as e:                                   # noqa: BLE001 - no pywebview or no web view
            print(f"[desktop] no app window ({type(e).__name__}: {e}): the browser instead", flush=True)
            browser = True
    if browser:
        _browser(url, data, os.path.join(server.HERE, "mcpb", "icon.png"), open_now=not restarted)
    srv.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
