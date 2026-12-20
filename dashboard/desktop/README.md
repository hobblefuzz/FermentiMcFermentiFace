# Desktop app

The dashboard as an app with its own window: the server runs inside the app on
127.0.0.1, no Raspberry Pi needed. Brewing, sensory, inventory, analyses,
exports and backups as on the Pi; the Devices part (fermenter, tracker) starts
switched off.

| | |
|---|---|
| Data | macOS `~/Library/Application Support/FermentiMcFermentiFace`, Windows `%APPDATA%\FermentiMcFermentiFace`, Linux `~/.local/share/FermentiMcFermentiFace`; `FMCFF_DATA` sets another folder |
| Log | `desktop.log` in the data folder |
| Menu Dashboard | Open in browser, Show data folder |
| Access | 127.0.0.1 only, with the app's key (`desktop.key` in the data folder, see `desktop_mode.py`); API tokens work as on the Pi |
| Downloads | exports and backups ask where to save |
| Restore a backup | the app restarts by itself |
| Not in the app | shutdown / reboot of the host |

## Build (macOS)

```sh
sh desktop/build_mac.sh
```

Result: `desktop/dist/FermentiMcFermentiFace.app` for the architecture of the
Mac it was built on (about 30 MB). Not signed: the first start needs a
right-click on the app → Open, or System Settings → Privacy & Security →
Open anyway.

## Run from the source

```sh
desktop/.venv/bin/python desktop/app.py
```

(`desktop/.venv` is made by the build script; Flask, pywebview, PyInstaller,
Pillow from `desktop/requirements.txt`.)
