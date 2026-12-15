"""Tests for timers.py: starting (checks), lot timers, stopping with and without
recording into the rice lot, changing, cancelling, the clock (reminder, run
out, push via notify.py against a stand-in ntfy)."""

import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

try:
    import flask
except ImportError:                 # these tests need Flask
    flask = None


@unittest.skipIf(flask is None, "Flask not installed")
class Timers(unittest.TestCase):
    def setUp(self):
        import notify as N
        import timers as TM
        from test_integrations import Influx, make_app
        self.N, self.TM = N, TM
        N._pending.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.app = make_app(self.tmp.name)
        N.init(self.app, self.tmp.name)
        TM.init(self.app, self.tmp.name)
        self.c = self.app.test_client()
        self.srv = Influx(code=200)
        tid = self.c.get("/api/templates").get_json()[0]["id"]
        self.bid = self.c.post("/api/batches", json={"name": "Junmai 1", "template_id": tid}).get_json()["id"]
        self.lot = self.c.post(f"/api/batches/{self.bid}/events", json={
            "kind": "rice", "data": {"kind": "kakemai", "name": "Tome 1", "input_g": 1000}}).get_json()["id"]

    def tearDown(self):
        self.srv.close()
        self.tmp.cleanup()

    def post(self, body, status=200):
        r = self.c.post("/api/timers", json=body)
        self.assertEqual(r.status_code, status, r.get_json())
        return r.get_json()

    def age(self, tid, s):
        """Move a timer's start `s` seconds back."""
        d = self.TM.load()
        next(t for t in d["timers"] if t["id"] == tid)["started"] -= s
        self.TM.save(d)

    def lot_data(self):
        evs = self.c.get(f"/api/batches/{self.bid}/events").get_json()
        return next(e for e in evs if e["id"] == self.lot)["data"]

    def test_checks(self):
        self.post({"mode": "egg"}, 400)
        self.post({"mode": "countdown"}, 400)                             # no duration
        self.post({"mode": "countdown", "duration_s": 600, "remind_s": 600}, 400)
        self.post({"mode": "countdown", "duration_s": 600, "batch_id": 999}, 404)
        self.post({"mode": "stopwatch", "lot": self.lot, "field": "soak_h"}, 400)          # lot without batch
        self.post({"mode": "stopwatch", "batch_id": self.bid, "lot": self.lot, "field": "x"}, 400)
        self.post({"mode": "stopwatch", "batch_id": self.bid, "lot": 999, "field": "soak_h"}, 404)
        d = self.post({"mode": "countdown", "duration_s": 600, "remind_s": 120})
        t = d["timer"]
        self.assertEqual((t["label"], t["mode"], t["duration_s"], t["remind_s"]), ("Timer", "countdown", 600, 120))
        self.assertAlmostEqual(t["remaining_s"], 600, delta=2)
        self.assertEqual(len(self.c.get("/api/timers").get_json()["timers"]), 1)

    def test_lot_timer_records_into_the_lot(self):
        t = self.post({"mode": "countdown", "duration_s": 3600, "batch_id": self.bid, "lot": self.lot,
                       "field": "soak_h"})["timer"]
        self.assertEqual(t["label"], "Soak Tome 1")
        self.post({"mode": "stopwatch", "batch_id": self.bid, "lot": self.lot, "field": "soak_h"}, 409)  # one per lot
        self.age(t["id"], 4 * 3600 + 720)                                 # 4 h 12 min
        r = self.c.post(f"/api/timers/{t['id']}/stop", json={"record": True}).get_json()
        self.assertEqual(r["recorded"], {"field": "soak_h", "value": 4.2, "previous": None})
        self.assertEqual(r["timers"], [])
        self.assertEqual(self.lot_data()["soak_h"], 4.2)
        self.assertEqual(self.lot_data()["name"], "Tome 1")               # the rest of the lot stays
        audit = self.c.get(f"/api/brewing/audit?table=batch_events&id={self.lot}").get_json()
        self.assertTrue(any(a["action"] == "update" for a in audit), audit)
        s = self.post({"mode": "stopwatch", "batch_id": self.bid, "lot": self.lot, "field": "steam_min"})["timer"]
        self.age(s["id"], 47 * 60 + 30)
        r = self.c.post(f"/api/timers/{s['id']}/stop", json={"record": True}).get_json()
        self.assertEqual(r["recorded"]["value"], 47.5)
        self.assertEqual(self.lot_data()["steam_min"], 47.5)
        s = self.post({"mode": "stopwatch", "batch_id": self.bid, "lot": self.lot, "field": "steam_min"})["timer"]
        r = self.c.post(f"/api/timers/{s['id']}/stop", json={"record": False}).get_json()
        self.assertIsNone(r["recorded"])
        self.assertEqual(self.lot_data()["steam_min"], 47.5)              # stop only: unchanged

    def test_recording_into_a_deleted_lot(self):
        t = self.post({"mode": "stopwatch", "batch_id": self.bid, "lot": self.lot, "field": "soak_h"})["timer"]
        self.c.delete(f"/api/batches/{self.bid}/events/{self.lot}")
        r = self.c.post(f"/api/timers/{t['id']}/stop", json={"record": True}).get_json()
        self.assertIn("gone", r["recorded"]["error"])
        self.assertEqual(r["timers"], [])

    def test_change_and_cancel(self):
        t = self.post({"mode": "countdown", "duration_s": 60})["timer"]
        self.age(t["id"], 120)
        self.TM.check()                                                   # ran out (no channel on: no push)
        self.assertTrue(self.TM.load()["timers"][0]["fired"])
        r = self.c.put(f"/api/timers/{t['id']}", json={"duration_s": 360, "label": "Hiire"}).get_json()["timer"]
        self.assertEqual((r["label"], r["duration_s"], r["fired"]), ("Hiire", 360, False))   # may run out again
        self.assertEqual(self.c.put(f"/api/timers/{t['id']}", json={"remind_s": 400}).status_code, 400)
        self.assertEqual(self.c.delete(f"/api/timers/{t['id']}").get_json()["timers"], [])
        self.assertEqual(self.c.delete(f"/api/timers/{t['id']}").status_code, 404)
        self.assertEqual(self.c.post(f"/api/timers/{t['id']}/stop", json={}).status_code, 404)

    def test_at_most_20(self):
        for _ in range(self.TM.MAX_TIMERS):
            self.post({"mode": "stopwatch"})
        self.post({"mode": "stopwatch"}, 409)

    def test_reminder_and_run_out_push(self):
        self.c.put("/api/notify", json={"ntfy": {"on": True, "server": self.srv.url, "topic": "fermenti-t"}})
        t = self.post({"mode": "countdown", "duration_s": 600, "remind_s": 120, "batch_id": self.bid,
                       "label": "Steam koji rice"})["timer"]
        self.TM.check()
        self.assertEqual(self.srv.reqs, [])
        self.age(t["id"], 500)                                            # 100 s left
        self.TM.check()
        b = json.loads(self.srv.reqs[-1]["body"])
        self.assertEqual(b["title"], "Timer: Steam koji rice")
        self.assertIn("left (runs out at", b["message"])
        self.assertEqual(b["click"], f"http://localhost/#batches/{self.bid}")
        self.TM.check()
        self.assertEqual(len(self.srv.reqs), 1)                           # once
        self.age(t["id"], 110)                                            # 10 s over
        self.TM.check()
        b = json.loads(self.srv.reqs[-1]["body"])
        self.assertEqual((b["message"], b["priority"]), ("Ran out (10 min).", 4))
        self.TM.check()
        self.assertEqual(len(self.srv.reqs), 2)
        self.assertEqual(len(self.TM.load()["timers"]), 1)                # runs on (overtime) until stopped
        self.c.put("/api/notify", json={"events": {"timers": False}})
        s = self.post({"mode": "countdown", "duration_s": 60})["timer"]
        self.age(s["id"], 61)
        self.TM.check()
        self.assertEqual(len(self.srv.reqs), 2)                           # timers switched off

    def test_late_run_out_says_when(self):
        self.c.put("/api/notify", json={"ntfy": {"on": True, "server": self.srv.url, "topic": "fermenti-t"}})
        t = self.post({"mode": "countdown", "duration_s": 3600})["timer"]
        self.age(t["id"], 3600 + 600)                                     # the dashboard was off
        self.TM.check()
        self.assertIn("Ran out at", json.loads(self.srv.reqs[-1]["body"])["message"])

    def test_durations_and_backup(self):
        import backup
        self.assertEqual([self.TM.dur(s) for s in (45, 750, 3600, 15120)], ["45 s", "12 min 30 s", "1 h", "4 h 12 min"])
        self.assertIn("timers.json", backup.NOT_BACKED_UP)


if __name__ == "__main__":
    unittest.main()
