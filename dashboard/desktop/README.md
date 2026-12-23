# Desktop app

The dashboard as an app for macOS, Windows and Linux: the server runs inside
the app on 127.0.0.1, no separate server needed. Brewing, sensory, inventory,
analyses, exports and backups as on the server; the Devices part (fermenter,
tracker) starts switched off.

| | macOS | Windows | Linux |
|---|---|---|---|
| Package (`FermentiMcFermentiFace-<version>-…`) | `…-macos-arm64.zip` / `…-macos-x64.zip` | `…-windows-x64.zip` | `…-linux-x64.tar.gz` |
| Start | `FermentiMcFermentiFace.app` | `FermentiMcFermentiFace\FermentiMcFermentiFace.exe` | `FermentiMcFermentiFace/FermentiMcFermentiFace` |
| Shown in | the app's window | the app's window (WebView2, part of Windows 10/11) | the default browser, plus a small window: Open dashboard, Data folder, Quit |
| Data | `~/Library/Application Support/FermentiMcFermentiFace` | `%APPDATA%\FermentiMcFermentiFace` | `~/.local/share/FermentiMcFermentiFace` |
| First start (not signed) | open it once, then System Settings → Privacy & Security → Open Anyway | More info → Run anyway; not possible with Smart App Control on | — |

- `FMCFF_DATA` sets another data folder; the log is `desktop.log` there.
- The app's window has the menu Dashboard: Open in browser, Show data folder.
  Without a web view (or with `--browser` / `FMCFF_BROWSER=1`) the app uses
  the browser as on Linux.
- Started a second time: opens the dashboard in the browser.
- Quitting (closing the window, Cmd+Q, Quit) while a page — the window or a
  browser tab — has unsaved entries: the app asks first.
- Access: 127.0.0.1 only, with the app's key (`desktop.key` in the data
  folder, see `desktop_mode.py`); API tokens work as on the server.
- Exports and backups ask where to save; a restored backup restarts the app.
- Licences: `LICENSE.txt` and `THIRD-PARTY-LICENSES.txt` in the package (macOS: in the app, `Contents/Resources`).
- The first start in detail: [main README](../../README.md#a--desktop-app).
- Not in the app: shutdown / reboot of the host.
- Data from the server: download a backup there, restore it in the app
  (System → Backup); single batches and templates via their JSON export / import.

## Builds

GitHub Actions, workflow **Desktop apps** (`.github/workflows/desktop.yml`,
started by hand): builds and checks the four packages; they are attached to
the run for 30 days (*Actions → Desktop apps → run → Artifacts*, GitHub login
needed).

On one's own computer (for its system and architecture):

```sh
python -m pip install -r desktop/requirements.txt
python desktop/build.py --smoke
```

On a Mac `sh desktop/build_mac.sh` does both in `desktop/.venv`. `--smoke`
starts the built app once with a temporary data folder and checks the pages,
the API, the key and the app's window.

Run from the source: `python desktop/app.py [--browser]`.
