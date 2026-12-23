"""Backups of data/: ZIP download, daily copy to a USB stick, restore.

A backup is one ZIP file with every database (*.db, copied with SQLite's
online backup API, so it is consistent while the server writes) and every
settings file (*.json) at the top level of data/, plus manifest.json
(app, format, time, brewing schema, SHA-256 per file).  Not included:
backup.json (this module's own state), auth.json (tokens and the old
password hash stay on the device), integrations.json (passwords / tokens of MQTT and
InfluxDB), notify.json + notify_state.json (tokens of ntfy / Home Assistant,
what was sent), ha_source.json (token of Home Assistant as a data source), timers.json (running timers), session.key, *.bak files,
sub-folders.

USB stick (a dedicated Pi): a FAT32 or exFAT stick named FERMBACKUP.  An
/etc/fstab entry with the option "user" (deploy/usb-backup.sh) lets the
service user mount it.  Once a day, from the set hour on, the stick is
mounted, the backup written to fermenter-backups/ on it, old ones pruned
to the set number, and the stick unmounted again, so a power cut finds it
idle.  Not present or not set up: the attempt is retried every hour.

Restore: an uploaded backup is checked (manifest, checksums, SQLite
integrity, brewing schema not newer than this version) and kept as
data/restore-pending.zip; the server then ends itself (systemd starts it
again; run by hand: restart it).  At the next start, before anything reads
data/, the current state is saved to data/backups/before-restore-<time>.zip
and the backup applied: databases with the online backup API, settings
files replaced.  Files not in the backup stay as they are.  The user
accounts (in brewing.db) stay as they are on the device: they are kept in
data/restore-users.json over the restore and written back by brewing.init;
accounts only in the backup are added.  So an older backup never brings
back an old password or a deactivated account, nor a dashboard without
login.  The request that uploaded the backup is in the activity log, the
restore itself too (who uploaded it).

State in data/backup.json: settings, last download, last USB run.

Endpoints:
  GET  /api/backup             state, USB status, whether a reminder is due
  GET  /api/backup/download    the backup as a ZIP (counts as a backup)
  POST /api/backup/usb         back up to the USB stick now
  PUT  /api/backup/settings    {remind, remind_hours, usb_hour, usb_keep}
  POST /api/backup/restore     multipart "file": check, apply at the next start
  DELETE /api/backup/restore   drop a restore that waits for the next start
"""

import datetime
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import zipfile

from flask import Blueprint, jsonify, request, send_file

import version

bp = Blueprint("backup", __name__)

APP = "FermentiMcFermentiFace"
FORMAT = 1
LABEL = "FERMBACKUP"                         # FAT32 labels: at most 11 characters
MOUNT = "/mnt/fermbackup"
FOLDER = "fermenter-backups"                 # on the stick
FSTAB = "/etc/fstab"
NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+\.(db|json)$")
FILE_RE = re.compile(r"^fermenter-backup-\d{8}-\d{6}\.zip$")
STATE_FILE = "backup.json"
# own state; access, the integrations' and the notifications' passwords / tokens stay on the device
NOT_BACKED_UP = {STATE_FILE, "auth.json", "integrations.json", "notify.json", "notify_state.json", "timers.json",
                 "ha_source.json", "restore-users.json"}
CARRY = "restore-users.json"       # this device's accounts over a restore (brewing._carry_users)
SAFETY_DIR = "backups"
SAFETY_KEEP = 5
PENDING = "restore-pending.zip"
DEFAULTS = {"remind": True, "remind_hours": 24, "usb_hour": 3, "usb_keep": 30}

DATA = None
SCHEMA = None            # () -> newest brewing.db schema this version knows (set by init)
_lock = threading.Lock()  # one backup / restore at a time
_state_lock = threading.Lock()


def init(data_dir: str, schema=None):
    global DATA, SCHEMA
    DATA = data_dir
    SCHEMA = schema


# ------------------------------------------------------------------ state
def _state_path():
    return os.path.join(DATA, STATE_FILE)


def load_state() -> dict:
    try:
        with open(_state_path()) as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    st = d.get("settings") if isinstance(d.get("settings"), dict) else {}
    d["settings"] = {**DEFAULTS, **{k: v for k, v in st.items() if k in DEFAULTS}}
    d.setdefault("download", None)
    d.setdefault("usb", {})
    d.setdefault("restore", None)
    return d


def _save_state(d: dict):
    tmp = _state_path() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, indent=1)
    os.replace(tmp, _state_path())


def _update_state(fn):
    with _state_lock:
        d = load_state()
        fn(d)
        _save_state(d)
        return d


def clean_settings(b: dict, cur: dict) -> dict:
    out = dict(cur)
    if "remind" in b:
        out["remind"] = bool(b["remind"])
    for k, lo, hi in (("remind_hours", 1, 24 * 60), ("usb_hour", 0, 23), ("usb_keep", 1, 365)):
        try:
            v = int(float(b[k]))
        except (KeyError, TypeError, ValueError):
            continue
        out[k] = min(hi, max(lo, v))
    return out


# ------------------------------------------------------------------ making a backup
def stamp(ts: float | None = None) -> str:
    return datetime.datetime.fromtimestamp(ts or time.time()).strftime("%Y%m%d-%H%M%S")


def data_files() -> list[str]:
    """Names of the files a backup holds (top level of data/)."""
    out = []
    for n in sorted(os.listdir(DATA)):
        if n in NOT_BACKED_UP or n == PENDING or not NAME_RE.match(n) or not os.path.isfile(os.path.join(DATA, n)):
            continue
        out.append(n)
    return out


def _copy_db(src: str, dst: str):
    s = sqlite3.connect(src)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()


def _sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _brewing_schema(path: str):
    try:
        c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            r = c.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        finally:
            c.close()
        return int(r[0]) if r else None
    except (sqlite3.Error, ValueError):
        return None


def make_zip(out, ts: float | None = None) -> dict:
    """Write a backup ZIP to `out` (path or binary file object); returns the manifest."""
    ts = ts or time.time()
    files, man = [], {"app": APP, "version": version.VERSION, "format": FORMAT, "created": ts,
                      "created_iso": datetime.datetime.fromtimestamp(ts).isoformat(timespec="seconds")}
    with tempfile.TemporaryDirectory() as tmp, \
            zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n in data_files():
            src, dst = os.path.join(DATA, n), os.path.join(tmp, n)
            if n.endswith(".db"):
                _copy_db(src, dst)
                if n == "brewing.db":
                    man["brewing_schema"] = _brewing_schema(dst)
            else:
                shutil.copyfile(src, dst)
            files.append({"name": n, "bytes": os.path.getsize(dst), "sha256": _sha(dst)})
            z.write(dst, n)
        man["files"] = files
        z.writestr("manifest.json", json.dumps(man, indent=1))
    return man


def record_download(ts: float, man: dict):
    _update_state(lambda d: d.update(download={"ts": ts, "bytes": sum(f["bytes"] for f in man["files"])}))


# ------------------------------------------------------------------ USB stick
def _fstab_lines(path=None):
    try:
        with open(path or FSTAB) as f:
            return [ln.split() for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
    except OSError:
        return []


def usb_configured(fstab=None) -> bool:
    """An fstab entry for the mount point that the service user may mount."""
    for p in _fstab_lines(fstab):
        if len(p) >= 4 and p[1] == MOUNT and ("user" in p[3].split(",") or "users" in p[3].split(",")):
            return True
    return False


def _device():
    p = f"/dev/disk/by-label/{LABEL}"
    return os.path.realpath(p) if os.path.exists(p) else None


def _mounted_at(dev):
    """Where the device is mounted (e.g. by a desktop's automount), else None."""
    try:
        with open("/proc/mounts") as f:
            for ln in f:
                p = ln.split()
                if len(p) >= 2 and os.path.realpath(p[0]) == dev:
                    return p[1].replace("\\040", " ")
    except OSError:
        pass
    return None


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout or f"{cmd[0]} failed").strip())


class Stick:
    """Mount, write, unmount; the system calls are methods so tests can replace them."""
    mount_point = MOUNT

    def available(self):
        return _device() is not None

    def mount(self):
        """-> (directory, mounted_by_us)"""
        dev = _device()
        if not dev:
            raise RuntimeError(f'no USB stick named "{LABEL}" found')
        other = _mounted_at(dev)
        if other:                                   # automounted elsewhere: use it, leave it mounted
            return other, False
        _run(["mount", self.mount_point])
        return self.mount_point, True

    def unmount(self):
        subprocess.run(["sync"], timeout=120)
        _run(["umount", self.mount_point])


def backup_to(directory: str, keep: int) -> dict:
    """Write a backup into directory/FOLDER, keep the newest `keep`; -> result."""
    folder = os.path.join(directory, FOLDER)
    os.makedirs(folder, exist_ok=True)
    ts = time.time()
    name = f"fermenter-backup-{stamp(ts)}.zip"
    tmp = os.path.join(folder, name + ".part")
    with open(tmp, "wb") as f:
        man = make_zip(f, ts)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, os.path.join(folder, name))
    old = sorted(n for n in os.listdir(folder) if FILE_RE.match(n))
    for n in old[:-keep]:
        os.remove(os.path.join(folder, n))
    for n in os.listdir(folder):                   # leftovers of an interrupted run
        if n.endswith(".part") and n != name + ".part":
            os.remove(os.path.join(folder, n))
    du = shutil.disk_usage(folder)
    return {"ts": ts, "file": name, "bytes": os.path.getsize(os.path.join(folder, name)),
            "count": min(len(old), keep), "free": du.free, "schema": man.get("brewing_schema")}


def usb_backup(stick: Stick | None = None) -> dict:
    """One run: mount, back up, prune, unmount. Records the outcome."""
    stick = stick or Stick()
    keep = load_state()["settings"]["usb_keep"]
    now = time.time()
    with _lock:
        mounted = False
        try:
            directory, mounted = stick.mount()
            res = backup_to(directory, keep)
            if mounted:
                stick.unmount()
                mounted = False
            res["unmounted"] = directory == stick.mount_point
            _update_state(lambda d: d.update(usb={"try": now, "ok": res, "error": None}))
            return {"ok": True, **res}
        except Exception as e:                      # noqa: BLE001 - reported to the user
            if mounted:
                try:
                    stick.unmount()
                except Exception:                   # noqa: BLE001
                    pass
            msg = str(e) or e.__class__.__name__
            _update_state(lambda d: d.update(usb={**d.get("usb", {}), "try": now, "error": msg}))
            return {"ok": False, "error": msg}


def usb_due(st: dict, now: float | None = None) -> bool:
    """Daily run from the set hour on; after a failure again an hour later."""
    now = now or time.time()
    t = datetime.datetime.fromtimestamp(now)
    if t.hour < st["settings"]["usb_hour"]:
        return False
    day0 = t.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    u = st.get("usb") or {}
    ok = (u.get("ok") or {}).get("ts")
    if ok and ok >= day0:
        return False
    return not (u.get("try") and now - u["try"] < 3600)


def scheduler(stick: Stick | None = None, period: float = 600):
    """Background thread of the server: the daily USB backup."""
    def loop():
        while True:
            try:
                if usb_configured() and usb_due(load_state()):
                    r = usb_backup(stick)
                    print(f"[backup] USB: {'ok ' + r['file'] if r['ok'] else r['error']}", flush=True)
            except Exception as e:                  # noqa: BLE001 - keep the thread alive
                print(f"[backup] scheduler: {e}", flush=True)
            time.sleep(period)
    t = threading.Thread(target=loop, name="backup", daemon=True)
    t.start()
    return t


# ------------------------------------------------------------------ restore
class BadBackup(ValueError):
    pass


def check_zip(path: str, tmp: str) -> dict:
    """Unpack and check a backup into tmp; -> manifest. Raises BadBackup."""
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise BadBackup("not a ZIP file")
    with z:
        names = z.namelist()
        if "manifest.json" not in names:
            raise BadBackup("no manifest.json: not a backup of this dashboard")
        try:
            man = json.loads(z.read("manifest.json"))
        except ValueError:
            raise BadBackup("manifest.json is damaged")
        if not isinstance(man, dict) or man.get("app") != APP:
            raise BadBackup("not a backup of this dashboard")
        if man.get("format") != FORMAT:
            raise BadBackup(f"backup format {man.get('format')} is not supported (update the dashboard)")
        files = man.get("files") if isinstance(man.get("files"), list) else []
        listed = {f.get("name") for f in files if isinstance(f, dict)}
        for n in names:
            if n != "manifest.json" and (n not in listed or not NAME_RE.match(n) or n in NOT_BACKED_UP):
                raise BadBackup(f"unexpected file in the backup: {n}")
        if not files:
            raise BadBackup("the backup holds no files")
        for f in files:
            n = f.get("name")
            if n not in names or not NAME_RE.match(n or "") or n in NOT_BACKED_UP:
                raise BadBackup(f"file missing or not allowed: {n}")
            dst = os.path.join(tmp, n)
            with z.open(n) as src, open(dst, "wb") as out:
                shutil.copyfileobj(src, out)
            if _sha(dst) != f.get("sha256"):
                raise BadBackup(f"{n} is damaged (checksum)")
            if n.endswith(".db"):
                try:
                    c = sqlite3.connect(f"file:{dst}?mode=ro", uri=True)
                    ok = c.execute("PRAGMA integrity_check").fetchone()[0]
                    c.close()
                except sqlite3.Error as e:
                    raise BadBackup(f"{n}: {e}")
                if ok != "ok":
                    raise BadBackup(f"{n}: integrity check failed")
            else:
                try:
                    with open(dst) as fh:
                        json.load(fh)
                except ValueError:
                    raise BadBackup(f"{n} is not valid JSON")
    sch = _brewing_schema(os.path.join(tmp, "brewing.db")) if "brewing.db" in listed else None
    newest = SCHEMA() if SCHEMA else None
    if sch and newest and sch > newest:
        raise BadBackup(f"brewing.db has schema {sch}, this dashboard knows {newest}: update the dashboard first")
    return man


def _safety_backup() -> str:
    d = os.path.join(DATA, SAFETY_DIR)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"before-restore-{stamp()}.zip")
    make_zip(path)
    old = sorted(n for n in os.listdir(d) if n.startswith("before-restore-") and n.endswith(".zip"))
    for n in old[:-SAFETY_KEEP]:
        os.remove(os.path.join(d, n))
    return path


def _pending():
    return os.path.join(DATA, PENDING)


def stage_restore(path: str) -> dict:
    """Check an uploaded backup and keep it for the next start; -> manifest."""
    with tempfile.TemporaryDirectory() as tmp:
        man = check_zip(path, tmp)
    shutil.copyfile(path, _pending() + ".tmp")
    os.replace(_pending() + ".tmp", _pending())
    try:
        from flask import g
        by = g.get("who")
    except RuntimeError:
        by = None
    _update_state(lambda d: d.update(restore={"pending": time.time(), "created": man.get("created"), "by": by,
                                              "files": [f["name"] for f in man["files"]]}))
    return man


def apply_pending() -> dict | None:
    """At start-up, before anything reads data/: apply a staged restore.

    Databases are written with the online backup API (a journal left by
    the previous process is rolled back first), settings files replaced.
    The state before goes to data/backups/before-restore-<time>.zip."""
    if not os.path.exists(_pending()):
        return None
    now = time.time()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            man = check_zip(_pending(), tmp)
            safety = _safety_backup()
            _stash_users()
            for f in man["files"]:
                n = f["name"]
                src, dst = os.path.join(tmp, n), os.path.join(DATA, n)
                if n.endswith(".db") and os.path.exists(dst):
                    _copy_db(src, dst)
                else:
                    shutil.copyfile(src, dst + ".tmp")
                    os.replace(dst + ".tmp", dst)
        res = {"ts": now, "ok": True, "created": man.get("created"), "files": [f["name"] for f in man["files"]],
               "safety": os.path.relpath(safety, DATA), "by": (load_state().get("restore") or {}).get("by")}
    except Exception as e:                          # noqa: BLE001 - start anyway, with the old data
        res = {"ts": now, "ok": False, "error": str(e) or e.__class__.__name__}
    os.remove(_pending())
    _update_state(lambda d: d.update(restore=res))
    print(f"[backup] restore: {'done' if res['ok'] else res['error']}", flush=True)
    return res


def _stash_users():
    """The accounts of this device (brewing.db, users) before a restore: put
    back after it by brewing.init, so a backup never changes who may log in."""
    db = os.path.join(DATA, "brewing.db")
    if not os.path.exists(db):
        return
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in c.execute("SELECT * FROM users WHERE deleted IS NULL")]
    except sqlite3.Error:                           # before accounts (schema < 16)
        return
    finally:
        c.close()
    if rows:
        p = os.path.join(DATA, CARRY)
        with open(p + ".tmp", "w") as f:
            json.dump(rows, f)
        os.chmod(p + ".tmp", 0o600)
        os.replace(p + ".tmp", p)


RESTART = None      # the desktop app: a function that restarts the app (desktop/app.py)


def _restart_later(delay=0.5):
    """Under systemd (Restart=always) the server ends itself and comes back;
    the desktop app restarts itself."""
    if RESTART is not None:
        return RESTART()
    if not os.environ.get("INVOCATION_ID"):
        return False
    threading.Timer(delay, lambda: os._exit(0)).start()
    return True


# ------------------------------------------------------------------ API
def status(now: float | None = None) -> dict:
    now = now or time.time()
    st = load_state()
    u = st.get("usb") or {}
    last = max([x for x in ((st["download"] or {}).get("ts"), (u.get("ok") or {}).get("ts")) if x] or [0]) or None
    s = st["settings"]
    return {"settings": s, "download": st["download"], "usb": {
                "configured": usb_configured(), "present": _device() is not None, "label": LABEL,
                "mount": MOUNT, "folder": FOLDER, "ok": u.get("ok"), "error": u.get("error"), "try": u.get("try")},
            "last": last, "due": bool(s["remind"] and (not last or now - last > s["remind_hours"] * 3600)),
            "files": data_files(), "restore": st["restore"], "pending": os.path.exists(_pending()),
            "managed": bool(os.environ.get("INVOCATION_ID")) or RESTART is not None}


@bp.route("/api/backup")
def get_status():
    return jsonify(status())


@bp.route("/api/backup/download")
def download():
    ts = time.time()
    f = tempfile.TemporaryFile()
    with _lock:
        man = make_zip(f, ts)
    f.seek(0)
    record_download(ts, man)
    return send_file(f, mimetype="application/zip", as_attachment=True,
                     download_name=f"fermenter-backup-{stamp(ts)}.zip", max_age=0)


@bp.route("/api/backup/usb", methods=["POST"])
def usb_now():
    if not usb_configured():
        return jsonify({"error": "USB backup is not set up (deploy/usb-backup.sh)"}), 409
    r = usb_backup()
    return (jsonify(r), 200) if r["ok"] else (jsonify(r), 500)


@bp.route("/api/backup/settings", methods=["PUT"])
def put_settings():
    b = request.get_json(silent=True) or {}
    d = _update_state(lambda d: d.update(settings=clean_settings(b, d["settings"])))
    return jsonify(d["settings"])


@bp.route("/api/backup/restore", methods=["POST", "DELETE"])
def post_restore():
    if request.method == "DELETE":
        if os.path.exists(_pending()):
            os.remove(_pending())
        _update_state(lambda d: d.update(restore=None))
        return jsonify({"ok": True})
    up = request.files.get("file")
    if not up:
        return jsonify({"error": "no file"}), 400
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "upload.zip")
        up.save(p)
        try:
            man = stage_restore(p)
        except BadBackup as e:
            return jsonify({"error": str(e)}), 400
    return jsonify({"created": man.get("created"), "files": [f["name"] for f in man["files"]],
                    "restarting": _restart_later()})
