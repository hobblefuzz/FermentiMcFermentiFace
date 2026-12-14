"""Tests for backup.py: ZIP backups, USB stick runs, restore at start-up."""

import io
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import backup as BK  # noqa: E402

try:
    import flask
except ImportError:                 # the API tests need Flask
    flask = None


def write_db(path, rows):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE IF NOT EXISTS t (v INTEGER)")
    c.execute("DELETE FROM t")
    c.executemany("INSERT INTO t VALUES (?)", [(r,) for r in rows])
    c.commit()
    c.close()


def put(path, data):
    with open(path, "wb" if isinstance(data, bytes) else "w") as f:
        f.write(data)


def get_json(path):
    with open(path) as f:
        return json.load(f)


def read_db(path):
    c = sqlite3.connect(path)
    try:
        return [r[0] for r in c.execute("SELECT v FROM t ORDER BY v")]
    finally:
        c.close()


class FakeStick(BK.Stick):
    def __init__(self, root, fail=None):
        self.mount_point = root
        self.fail = fail
        self.calls = []

    def available(self):
        return True

    def mount(self):
        self.calls.append("mount")
        if self.fail == "mount":
            raise RuntimeError('no USB stick named "FERMBACKUP" found')
        return self.mount_point, True

    def unmount(self):
        self.calls.append("umount")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = os.path.join(self.tmp.name, "data")
        os.makedirs(self.data)
        BK.init(self.data, schema=lambda: 5)
        write_db(os.path.join(self.data, "telemetry.db"), [1, 2, 3])
        c = sqlite3.connect(os.path.join(self.data, "brewing.db"))
        c.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        c.execute("INSERT INTO meta VALUES ('schema', '5')")
        c.execute("CREATE TABLE t (v INTEGER)")
        c.execute("INSERT INTO t VALUES (10)")
        c.commit()
        c.close()
        with open(os.path.join(self.data, "manual.json"), "w") as f:
            json.dump({"target": 30}, f)
        for junk in ("brewing.db.schema4-20261214-125554.bak", "notes.txt"):
            put(os.path.join(self.data, junk), "x")
        os.makedirs(os.path.join(self.data, "backups"))

    def tearDown(self):
        self.tmp.cleanup()

    def zip_bytes(self):
        b = io.BytesIO()
        BK.make_zip(b)
        return b.getvalue()


class MakeZip(Base):
    def test_contents_and_manifest(self):
        BK._save_state({"settings": {}})                       # backup.json: never in a backup
        z = zipfile.ZipFile(io.BytesIO(self.zip_bytes()))
        self.assertEqual(sorted(z.namelist()), ["brewing.db", "manifest.json", "manual.json", "telemetry.db"])
        man = json.loads(z.read("manifest.json"))
        self.assertEqual((man["app"], man["format"], man["brewing_schema"]), ("FermentiMcFermentiFace", 1, 5))
        with tempfile.TemporaryDirectory() as t:
            z.extract("telemetry.db", t)
            self.assertEqual(read_db(os.path.join(t, "telemetry.db")), [1, 2, 3])

    def test_copy_while_a_writer_holds_a_transaction(self):
        w = sqlite3.connect(os.path.join(self.data, "telemetry.db"))
        w.execute("INSERT INTO t VALUES (4)")                  # not committed yet
        z = zipfile.ZipFile(io.BytesIO(self.zip_bytes()))
        w.commit()
        w.close()
        with tempfile.TemporaryDirectory() as t:
            z.extract("telemetry.db", t)
            self.assertEqual(read_db(os.path.join(t, "telemetry.db")), [1, 2, 3])   # consistent snapshot


class Usb(Base):
    def test_run_writes_prunes_and_unmounts(self):
        stick_dir = os.path.join(self.tmp.name, "stick")
        os.makedirs(os.path.join(stick_dir, BK.FOLDER))
        for i in range(4):                                     # older backups on the stick
            put(os.path.join(stick_dir, BK.FOLDER, f"fermenter-backup-2026120{i}-030000.zip"), "old")
        put(os.path.join(stick_dir, BK.FOLDER, "fermenter-backup-20261201-030000.zip.part"), "cut")
        put(os.path.join(stick_dir, BK.FOLDER, "keep-me.txt"), "mine")
        BK._update_state(lambda d: d["settings"].update(usb_keep=3))
        st = FakeStick(stick_dir)
        r = BK.usb_backup(st)
        self.assertTrue(r["ok"], r)
        self.assertEqual(st.calls, ["mount", "umount"])
        files = sorted(os.listdir(os.path.join(stick_dir, BK.FOLDER)))
        self.assertEqual(len([n for n in files if n.endswith(".zip")]), 3)
        self.assertIn(r["file"], files)
        self.assertIn("keep-me.txt", files)
        self.assertNotIn("fermenter-backup-20261201-030000.zip.part", files)
        self.assertEqual(r["count"], 3)
        u = BK.load_state()["usb"]
        self.assertEqual((u["ok"]["file"], u["error"]), (r["file"], None))
        self.assertFalse(BK.status()["due"])                    # a USB copy counts as a backup

    def test_failures_are_recorded(self):
        r = BK.usb_backup(FakeStick(self.tmp.name, fail="mount"))
        self.assertFalse(r["ok"])
        self.assertIn("FERMBACKUP", BK.load_state()["usb"]["error"])
        st = FakeStick(os.path.join(self.tmp.name, "nope", "\0bad"))   # mount works, writing fails
        r = BK.usb_backup(st)
        self.assertFalse(r["ok"])
        self.assertEqual(st.calls, ["mount", "umount"])        # unmounted all the same

    def test_due(self):
        day = time.mktime((2026, 12, 14, 0, 0, 0, 0, 0, -1))
        st = {"settings": dict(BK.DEFAULTS), "usb": {}}
        self.assertFalse(BK.usb_due(st, day + 2 * 3600))        # before 03:00
        self.assertTrue(BK.usb_due(st, day + 3 * 3600 + 60))
        st["usb"] = {"try": day + 3 * 3600, "error": "no stick"}
        self.assertFalse(BK.usb_due(st, day + 3 * 3600 + 1800))  # retry after an hour
        self.assertTrue(BK.usb_due(st, day + 4 * 3600 + 60))
        st["usb"] = {"try": day + 3 * 3600, "ok": {"ts": day + 3 * 3600}}
        self.assertFalse(BK.usb_due(st, day + 20 * 3600))       # done today
        self.assertTrue(BK.usb_due(st, day + 27 * 3600 + 60))   # next day

    def test_configured_from_fstab(self):
        p = os.path.join(self.tmp.name, "fstab")
        put(p, "# LABEL=FERMBACKUP /mnt/fermbackup auto noauto,user 0 0\n")
        self.assertFalse(BK.usb_configured(p))
        with open(p, "a") as f:
            f.write("LABEL=FERMBACKUP /mnt/fermbackup auto noauto,nofail,user,uid=1000 0 0\n")
        self.assertTrue(BK.usb_configured(p))


class Restore(Base):
    def stage(self, data):
        p = os.path.join(self.tmp.name, "up.zip")
        put(p, data)
        return BK.stage_restore(p)

    def test_restore_at_next_start(self):
        good = self.zip_bytes()
        write_db(os.path.join(self.data, "telemetry.db"), [7])
        put(os.path.join(self.data, "manual.json"), json.dumps({"target": 99}))
        put(os.path.join(self.data, "profile.json"), "{}")   # not in the backup
        self.stage(good)
        self.assertTrue(os.path.exists(os.path.join(self.data, BK.PENDING)))
        self.assertEqual(read_db(os.path.join(self.data, "telemetry.db")), [7])   # nothing changed yet
        self.assertNotIn(BK.PENDING, [f for f in BK.data_files()])
        r = BK.apply_pending()
        self.assertTrue(r["ok"], r)
        self.assertEqual(read_db(os.path.join(self.data, "telemetry.db")), [1, 2, 3])
        self.assertEqual(get_json(os.path.join(self.data, "manual.json")), {"target": 30})
        self.assertTrue(os.path.exists(os.path.join(self.data, "profile.json")))
        self.assertFalse(os.path.exists(os.path.join(self.data, BK.PENDING)))
        with zipfile.ZipFile(os.path.join(self.data, r["safety"])) as z, tempfile.TemporaryDirectory() as t:
            z.extract("telemetry.db", t)
            self.assertEqual(read_db(os.path.join(t, "telemetry.db")), [7])   # the state before
        self.assertTrue(BK.load_state()["restore"]["ok"])
        self.assertIsNone(BK.apply_pending())

    def test_hot_journal_of_the_old_process(self):
        good = self.zip_bytes()
        self.stage(good)
        put(os.path.join(self.data, "telemetry.db-journal"), b"")   # empty: not hot, harmless
        self.assertTrue(BK.apply_pending()["ok"])
        self.assertEqual(read_db(os.path.join(self.data, "telemetry.db")), [1, 2, 3])

    def test_bad_backups_are_refused(self):
        good = self.zip_bytes()
        with self.assertRaisesRegex(BK.BadBackup, "not a ZIP"):
            self.stage(b"hello")

        def rezip(fn):
            src, out = zipfile.ZipFile(io.BytesIO(good)), io.BytesIO()
            with zipfile.ZipFile(out, "w") as z:
                for n in src.namelist():
                    data = fn(n, src.read(n))
                    if data is not None:
                        z.writestr(n, data)
            return out.getvalue()
        with self.assertRaisesRegex(BK.BadBackup, "no manifest"):
            self.stage(rezip(lambda n, d: None if n == "manifest.json" else d))
        with self.assertRaisesRegex(BK.BadBackup, "checksum"):
            self.stage(rezip(lambda n, d: b'{"target": 1}' if n == "manual.json" else d))

        def evil(n, d):
            if n != "manifest.json":
                return d
            m = json.loads(d)
            m["files"].append({"name": "../evil.db", "sha256": "x"})
            return json.dumps(m)
        with self.assertRaisesRegex(BK.BadBackup, "not allowed"):
            self.stage(rezip(evil))
        BK.init(self.data, schema=lambda: 4)                   # this version knows schema 4 only
        with self.assertRaisesRegex(BK.BadBackup, "schema 5"):
            self.stage(good)
        self.assertFalse(os.path.exists(os.path.join(self.data, BK.PENDING)))


@unittest.skipIf(flask is None, "Flask not installed")
class Api(Base):
    def setUp(self):
        super().setUp()
        app = flask.Flask(__name__)
        app.register_blueprint(BK.bp)
        self.c = app.test_client()
        self._restart = BK._restart_later
        BK._restart_later = lambda *a: False                    # never end the test process

    def tearDown(self):
        BK._restart_later = self._restart
        super().tearDown()

    def test_download_settings_restore(self):
        s = self.c.get("/api/backup").get_json()
        self.assertTrue(s["due"])                               # no backup yet
        self.assertEqual(s["files"], ["brewing.db", "manual.json", "telemetry.db"])
        r = self.c.get("/api/backup/download")
        self.assertEqual(r.status_code, 200)
        self.assertRegex(r.headers["Content-Disposition"], r"fermenter-backup-\d{8}-\d{6}\.zip")
        data = r.get_data()
        self.assertIn("manifest.json", zipfile.ZipFile(io.BytesIO(data)).namelist())
        s = self.c.get("/api/backup").get_json()
        self.assertFalse(s["due"])
        self.assertIsNotNone(s["download"]["ts"])
        st = self.c.put("/api/backup/settings", json={"remind": False, "remind_hours": "0", "usb_keep": 999,
                                                       "bogus": 1}).get_json()
        self.assertEqual((st["remind"], st["remind_hours"], st["usb_keep"]), (False, 1, 365))
        self.assertNotIn("bogus", st)
        self.assertEqual(self.c.post("/api/backup/usb").status_code, 409)    # no fstab entry here
        self.assertEqual(self.c.post("/api/backup/restore", data={}).status_code, 400)
        bad = self.c.post("/api/backup/restore", data={"file": (io.BytesIO(b"x"), "x.zip")})
        self.assertEqual((bad.status_code, bad.get_json()["error"]), (400, "not a ZIP file"))
        ok = self.c.post("/api/backup/restore", data={"file": (io.BytesIO(data), "b.zip")}).get_json()
        self.assertEqual(ok["files"], ["brewing.db", "manual.json", "telemetry.db"])
        self.assertFalse(ok["restarting"])
        self.assertTrue(self.c.get("/api/backup").get_json()["pending"])
        self.assertTrue(self.c.delete("/api/backup/restore").get_json()["ok"])
        self.assertFalse(self.c.get("/api/backup").get_json()["pending"])


if __name__ == "__main__":
    unittest.main()
