"""Tests for notify.py: settings, what is sent when (devices, batches, tasks),
sending to ntfy / Home Assistant (against a stand-in HTTP server), retries,
the endpoints. Not a test against a real ntfy or Home Assistant."""

import copy
import datetime
import json
import os
import stat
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

NOW = time.time()


def snap(ferm=None, trackers=None, batches=None, other=()):
    f = {"online": True, "seen": NOW - 3, "core": 34.0, "chamber": 31.0, "chamber_alarm": False,
         "core_fault": False, "profile_running": False, "step": None}
    f.update(ferm or {})
    return {"fermenter": f, "trackers": trackers or {}, "batches": batches or [], "other_batches": list(other)}


def batch(**kw):
    b = {"id": 1, "name": "261107", "day": 20, "moromi_day": 12, "tracker": "", "warning_codes": [], "warnings": [],
         "target_date": None, "pressed": False, "end_criterion": "target", "abv_at_target": None, "baume": 2.0,
         "open_tasks": []}
    b.update(kw)
    return b


def tracker(**kw):
    t = {"online": True, "seen": NOW - 30, "temp": 12.0, "alarm_min": None, "alarm_max": None}
    t.update(kw)
    return t


def at(h, m=0, days=0):
    d = datetime.date.today() + datetime.timedelta(days=days)
    return datetime.datetime.combine(d, datetime.time(h, m)).timestamp()


@unittest.skipIf(flask is None, "Flask not installed")
class Evaluate(unittest.TestCase):
    def setUp(self):
        import notify as N
        self.N = N
        N._mem["task_until"] = None
        self.cfg = copy.deepcopy(N.DEFAULTS)
        self.cfg["base_url"] = "http://dash:8080"
        self.st = N._fresh_state()

    def ev(self, s, now=NOW, arm=True):
        self.st["armed"] = arm
        return self.N.evaluate(s, self.st, self.cfg, now)

    def test_start_from_now_then_edges(self):
        hot = snap({"chamber_alarm": True})
        self.assertEqual(self.ev(hot, arm=False), [])                  # just switched on: known
        self.assertEqual(self.ev(hot), [])
        m = self.ev(snap())
        self.assertEqual([x["title"] for x in m], ["Fermenter: temperature back to normal"])
        self.assertEqual(m[0]["prio"], "low")
        m = self.ev(hot)
        self.assertEqual((m[0]["title"], m[0]["prio"], m[0]["link"]),
                         ("Fermenter: over-temperature", "high", "http://dash:8080/#fermenter"))
        self.assertIn("chamber 31.0 °C", m[0]["text"])

    def test_inventory_once_a_day_only_new(self):
        w = lambda code, iid, lot=None, **kw: {"code": code, "item_id": iid, "lot_id": lot, "name": f"Item {iid}",
                                                "lot": "L1" if lot else None, **kw}
        self.cfg["digest_hour"] = 7
        s = snap()
        s["inventory"] = [w("low", 1, stock=2, min_stock=10, unit="kg")]
        self.assertEqual(self.ev(s, at(6, 0), arm=False), [])               # before the hour: nothing
        self.assertEqual(self.ev(s, at(7, 5), arm=False), [])               # just switched on: known
        s["inventory"] = [w("low", 1, stock=2, min_stock=10, unit="kg"),
                          w("expired", 2, 5, best_before="2026-12-01", days_left=-15)]
        self.assertEqual(self.ev(s, at(7, 30)), [])                         # once a day
        m = self.ev(s, at(7, 1, days=1))
        self.assertEqual((m[0]["event"], m[0]["prio"], m[0]["link"]), ("inventory", "high", "http://dash:8080/#inventory"))
        self.assertEqual(m[0]["text"], "Item 2, lot L1: best-before 01.12.2026 has passed")
        self.assertEqual(self.ev(s, at(7, 1, days=2)), [])                  # nothing new

    def test_fermenter_offline_only_while_a_profile_runs(self):
        self.ev(snap({"chamber_alarm": True}))
        self.assertEqual(self.ev(snap({"online": False})), [])         # no profile: off is fine
        m = self.ev(snap({"online": False, "profile_running": True, "step": "Hold"}))
        self.assertEqual(m[0]["title"], "Fermenter offline")
        self.assertIn("step Hold", m[0]["text"])
        m = self.ev(snap({"online": True, "profile_running": True, "chamber_alarm": True}))
        self.assertEqual([x["title"] for x in m], ["Fermenter back online"])   # the alarm was kept
        self.ev(snap({"online": False, "profile_running": True}))
        self.assertEqual(self.ev(snap({"online": False, "profile_running": False})), [])   # stopped, still off

    def test_tracker_limits_with_hysteresis(self):
        T = lambda temp: snap(trackers={"moromi": tracker(temp=temp, alarm_min=10.0, alarm_max=15.0)})
        self.assertEqual(self.ev(T(14.0)), [])
        m = self.ev(T(15.3))
        self.assertEqual((m[0]["title"], m[0]["prio"]), ("Tracker moromi: too warm", "high"))
        self.assertIn("above the alarm limit 15.0 °C", m[0]["text"])
        self.assertEqual(self.ev(T(14.9)), [])                         # not yet 0.2 below the limit
        self.assertEqual([x["title"] for x in self.ev(T(14.7))], ["Tracker moromi: back within the limits"])
        self.assertEqual([x["title"] for x in self.ev(T(9.5))], ["Tracker moromi: too cold"])
        self.assertEqual([x["title"] for x in self.ev(T(16.0))], ["Tracker moromi: too warm"])

    def test_tracker_signal_only_while_it_feeds_a_batch(self):
        off = {"moromi": tracker(online=False)}
        self.assertEqual(self.ev(snap(trackers=off)), [])
        m = self.ev(snap(trackers=off, batches=[batch(tracker="moromi")]))
        self.assertEqual(m[0]["title"], "Tracker moromi: no signal")
        self.assertIn("feeds 261107", m[0]["text"])
        m = self.ev(snap(trackers={"moromi": tracker()}, batches=[batch(tracker="moromi")]))
        self.assertEqual([x["title"] for x in m], ["Tracker moromi: back online"])

    def test_batch_warnings_once_each(self):
        W = lambda *codes: snap(batches=[batch(warning_codes=list(codes), warnings=[f"text {c}" for c in codes])])
        self.assertEqual(self.ev(W()), [])                             # seen (started) without warnings
        m = self.ev(W("stall"))
        self.assertEqual((m[0]["title"], m[0]["text"], m[0]["link"]),
                         ("261107: warning", "text stall", "http://dash:8080/#batches/1"))
        self.assertEqual(self.ev(W("stall")), [])
        self.assertEqual([x["text"] for x in self.ev(W("stall", "molality_warn"))], ["text molality_warn"])
        self.assertEqual(self.ev(W()), [])
        self.assertEqual(len(self.ev(W("stall"))), 1)                  # back again: sent again
        self.assertEqual(self.ev(W("stall", "tome_not_logged")), [])   # a hint only
        self.ev(snap(other=[1]))                                       # finished: forgotten
        self.assertNotIn("1", self.st["warnings"])
        self.assertEqual(self.ev(W("stall")), [])                      # reopened / imported: known as it is
        self.assertEqual(len(self.ev(W("stall", "molality_warn"))), 1)

    def test_end_of_the_fermentation_once(self):
        for i in (1, 2, 3, 4):                                         # running before the end
            self.ev(snap(batches=[batch(id=i, target_date=NOW + 86400)]))
        b = batch(target_date=NOW - 60, end_criterion="done", abv_at_target=16.2)
        m = self.ev(snap(batches=[b]))
        self.assertEqual(m[0]["title"], "261107: fermentation done")
        self.assertIn("Expected ABV 16.2 %", m[0]["text"])
        self.assertEqual(self.ev(snap(batches=[b])), [])
        self.assertEqual(self.ev(snap(batches=[batch(id=2, target_date=NOW - 60, pressed=True)])), [])
        self.assertEqual(self.ev(snap(batches=[batch(id=3, target_date=NOW + 3600)])), [])
        m = self.ev(snap(batches=[batch(id=4, target_date=NOW - 60)]))
        self.assertEqual(m[0]["title"], "261107: target baumé reached")
        self.assertEqual(self.ev(snap(batches=[batch(id=5, target_date=NOW - 86400)])), [])   # imported: past end

    def test_daily_overview(self):
        self.cfg["digest_hour"] = 7
        tasks = [{"id": "t1", "name": "Stir twice.", "ts": at(13), "temp": "10 °C", "amounts_text": ""},
                 {"id": "t2", "name": "Nakazoe: add", "ts": at(0), "temp": "", "amounts_text": "Koji 200 g"},
                 {"id": "t0", "name": "Cool down", "ts": at(13, days=-1), "temp": "", "amounts_text": ""},
                 {"id": "tx", "name": "Long ago", "ts": at(13, days=-5), "temp": "", "amounts_text": ""},
                 {"id": "ty", "name": "Tomorrow", "ts": at(13, days=1), "temp": "", "amounts_text": ""}]
        s = snap(batches=[batch(open_tasks=tasks)])
        self.assertEqual(self.ev(s, at(6, 59)), [])
        m = self.ev(s, at(8))
        self.assertEqual(len(m), 1)
        self.assertEqual((m[0]["title"], m[0]["link"]), ("Tasks today", "http://dash:8080/#batches/1"))
        text = m[0]["text"]
        self.assertIn("261107 (day 20, moromi day 12)", text)
        self.assertIn("• 13:00 Stir twice. (10 °C)", text)
        self.assertIn("• Nakazoe: add — Koji 200 g", text)            # 00:00: no time
        self.assertIn("Still open from yesterday: Cool down", text)
        self.assertNotIn("Long ago", text)
        self.assertNotIn("Tomorrow", text)
        self.assertEqual(self.ev(s, at(9)), [])                        # once a day

    def test_daily_overview_not_on_switching_on_nor_much_too_late(self):
        self.cfg["digest_hour"] = 7
        s = snap(batches=[batch(open_tasks=[{"id": "t1", "name": "Stir", "ts": at(13), "temp": "",
                                             "amounts_text": ""}])])
        self.assertEqual(self.ev(s, at(8), arm=False), [])
        self.assertEqual(self.ev(s, at(10)), [])                       # today's counts as done
        self.st["digest_day"] = None
        self.assertEqual(self.ev(s, at(20)), [])                       # 13 h late: skipped
        self.assertEqual(self.ev(snap(), at(8)), [])                   # nothing to do: no message

    def test_each_task_at_its_time(self):
        tasks = [{"id": "t1", "name": "Stir", "ts": NOW + 10, "temp": "", "amounts_text": ""},
                 {"id": "t2", "name": "Old", "ts": NOW - 7200, "temp": "", "amounts_text": ""}]
        s = snap(batches=[batch(open_tasks=tasks)])
        self.cfg["digest_hour"] = 0
        self.st["digest_day"] = datetime.date.fromtimestamp(NOW + 20).isoformat()
        self.assertEqual(self.ev(s, NOW), [])
        m = self.ev(s, NOW + 20)
        self.assertEqual([(x["event"], x["title"]) for x in m], [("task_times", "261107: task now")])
        self.assertIn("Stir", m[0]["text"])
        self.assertEqual(self.ev(s, NOW + 40), [])


@unittest.skipIf(flask is None, "Flask not installed")
class Sending(unittest.TestCase):
    def setUp(self):
        import notify as N
        from test_integrations import Influx
        self.N = N
        self.srv = Influx(code=200)
        self.tmp = tempfile.TemporaryDirectory()
        N.DATA = self.tmp.name
        N._pending.clear()
        for c in N.CHANNELS:
            N.STATE[c].update(ok=None, last=None, error=None, sent=0)
        self.cfg = copy.deepcopy(N.DEFAULTS)
        self.cfg["ntfy"].update(on=True, server=self.srv.url, topic="fermenti-abc", token="tk_x")
        self.cfg["ha"].update(on=False, url=self.srv.url, token="ha_tok", services="mobile_app_a, mobile_app_b")
        self.m = N._msg("devices", "Fermenter: over-temperature", "The chamber is too hot.", "http://d/#fermenter",
                        "high", "rotating_light", "fermenter_temp")

    def tearDown(self):
        self.srv.close()
        self.tmp.cleanup()

    def test_ntfy_json_publish(self):
        self.N.send_ntfy(self.cfg["ntfy"], self.m)
        r = self.srv.reqs[0]
        self.assertEqual(r["path"], "/")
        self.assertEqual(r["headers"]["Authorization"], "Bearer tk_x")
        b = json.loads(r["body"])
        self.assertEqual(b, {"topic": "fermenti-abc", "title": "Fermenter: over-temperature",
                             "message": "The chamber is too hot.", "priority": 4, "tags": ["rotating_light"],
                             "click": "http://d/#fermenter"})

    def test_home_assistant_every_service(self):
        self.N.send_ha(self.cfg["ha"], self.m)
        self.assertEqual([r["path"] for r in self.srv.reqs],
                         ["/api/services/notify/mobile_app_a", "/api/services/notify/mobile_app_b"])
        r = self.srv.reqs[0]
        self.assertEqual(r["headers"]["Authorization"], "Bearer ha_tok")
        b = json.loads(r["body"])
        self.assertEqual((b["title"], b["message"]), ("Fermenter: over-temperature", "The chamber is too hot."))
        self.assertEqual(b["data"]["url"], "http://d/#fermenter")
        self.assertEqual(b["data"]["clickAction"], "http://d/#fermenter")
        self.assertEqual((b["data"]["priority"], b["data"]["ttl"]), ("high", 0))
        self.assertEqual(b["data"]["tag"], "fermenter_temp")

    def test_a_failed_message_is_tried_again(self):
        self.srv.code = 500
        st = self.N._fresh_state()
        self.N.dispatch(self.m, self.cfg, st, NOW)
        self.assertTrue(st["log"][-1]["result"]["ntfy"].startswith("HTTP 500"))
        self.assertFalse(self.N.STATE["ntfy"]["ok"])
        self.assertEqual(len(self.N._pending), 1)
        self.assertTrue(self.N.retry(self.cfg, st, NOW + 30) is False)    # still failing, still pending
        self.srv.code = 200
        self.assertTrue(self.N.retry(self.cfg, st, NOW + 60))
        self.assertEqual(st["log"][-1]["result"]["ntfy"], "ok (sent again)")
        self.assertEqual(self.N._pending, [])
        self.srv.code = 401
        self.N.dispatch(self.m, self.cfg, st, NOW)
        self.assertIn("(token?)", st["log"][-1]["result"]["ntfy"])
        self.N.retry(self.cfg, st, NOW + self.N.RETRY_FOR)
        self.assertTrue(st["log"][-1]["result"]["ntfy"].startswith("given up: HTTP 401"))
        self.assertEqual(self.N._pending, [])

    def test_unreachable(self):
        self.cfg["ntfy"]["server"] = "http://127.0.0.1:9"
        st = self.N._fresh_state()
        self.N.dispatch(self.m, self.cfg, st, NOW)
        self.assertNotEqual(st["log"][-1]["result"]["ntfy"], "ok")


@unittest.skipIf(flask is None, "Flask not installed")
class Endpoints(unittest.TestCase):
    def setUp(self):
        import integrations as I
        import notify as N
        from test_integrations import Influx, make_app
        self.I, self.N = I, N
        I._cache.update(batches=None, other=[], ts=0.0)
        N._pending.clear()
        N._mem["task_until"] = None
        for c in N.CHANNELS:
            N.STATE[c].update(ok=None, last=None, error=None, sent=0)
        self.tmp = tempfile.TemporaryDirectory()
        self.app = make_app(self.tmp.name)
        N.init(self.app, self.tmp.name)
        self.c = self.app.test_client()
        self.srv = Influx(code=200)
        tid = self.c.get("/api/templates").get_json()[0]["id"]
        self.bid = self.c.post("/api/batches", json={"name": "Junmai 1", "template_id": tid}).get_json()["id"]
        self.c.post(f"/api/batches/{self.bid}/start", json={"ts": NOW - 12 * 86400})

    def tearDown(self):
        self.srv.close()
        self.tmp.cleanup()

    def put(self, body, status=200):
        r = self.c.put("/api/notify", json=body)
        self.assertEqual(r.status_code, status, r.get_json())
        return r.get_json()

    def test_settings(self):
        d = self.c.get("/api/notify").get_json()
        self.assertFalse(d["settings"]["ntfy"]["on"])
        self.assertEqual(d["settings"]["ntfy"]["server"], "https://ntfy.sh")
        self.assertEqual(d["settings"]["digest_hour"], 7)
        self.assertNotIn("token", d["settings"]["ha"])
        self.put({"ntfy": {"on": True}}, 400)                           # no topic
        self.put({"ntfy": {"topic": "a/b"}}, 400)
        self.put({"ntfy": {"server": "ntfy.sh"}}, 400)
        self.put({"ha": {"on": True, "url": "http://ha:8123", "services": "mobile_app_a"}}, 400)   # no token
        self.put({"ha": {"services": "Mobile-App"}}, 400)
        self.put({"digest_hour": 24}, 400)
        d = self.put({"ntfy": {"topic": "fermenti-x", "token": "tk_1", "server": "https://ntfy.example/"},
                      "ha": {"url": "http://ha:8123/", "token": "ha1",
                             "services": "notify.mobile_app_a, mobile_app_b mobile_app_a"},
                      "events": {"task_times": True}, "digest_hour": "6"})
        s = d["settings"]
        self.assertEqual((s["ntfy"]["server"], s["ha"]["url"]), ("https://ntfy.example", "http://ha:8123"))
        self.assertEqual(s["ha"]["services"], "mobile_app_a, mobile_app_b")
        self.assertTrue(s["ntfy"]["token_set"] and s["ha"]["token_set"])
        self.assertNotIn("tk_1", json.dumps(d))
        self.assertTrue(s["events"]["task_times"] and s["events"]["tasks"])
        self.assertEqual(s["digest_hour"], 6)
        self.put({"ntfy": {"topic": "fermenti-y"}})                       # token left out: stays
        self.assertEqual(self.N.load()["ntfy"]["token"], "tk_1")
        self.put({"ntfy": {"token": ""}})                                 # empty: removed
        self.assertEqual(self.N.load()["ntfy"]["token"], "")
        self.assertEqual(self.N.load()["base_url"], "http://localhost")
        path = os.path.join(self.tmp.name, "notify.json")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    def test_not_in_backups(self):
        import backup
        self.assertTrue({"notify.json", "notify_state.json"} <= backup.NOT_BACKED_UP)

    def test_snapshot_has_what_notifications_need(self):
        snap = self.I.collect(self.app, batches=True)
        b = snap["batches"][0]
        for k in ("warning_codes", "tracker", "end_criterion", "pressed", "open_tasks"):
            self.assertIn(k, b)
        self.assertTrue(b["open_tasks"] and {"id", "name", "ts", "temp", "amounts_text"} <= set(b["open_tasks"][0]))
        self.assertIn("alarm_max", snap["trackers"]["moromi"])

    def test_test_message_and_a_round(self):
        self.assertEqual(self.c.post("/api/notify/test", json={"channel": "ntfy"}).status_code, 409)
        self.assertEqual(self.c.post("/api/notify/test", json={"channel": "x"}).status_code, 400)
        self.put({"ntfy": {"on": True, "server": self.srv.url, "topic": "fermenti-t"}})
        r = self.c.post("/api/notify/test", json={"channel": "ntfy"})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(json.loads(self.srv.reqs[-1]["body"])["title"], "FermentiMcFermentiFace")
        self.assertEqual(r.get_json()["log"][0]["result"], {"ntfy": "ok"})
        n = len(self.srv.reqs)
        self.N.tick(self.app)                                             # switched on: what is, is known
        self.assertTrue(self.N.load_state()["armed"])
        self.assertEqual(len(self.srv.reqs), n)
        real = self.I.collect

        def hot(app, now=None, batches=None):
            s = real(app, now, batches)
            s["fermenter"]["chamber_alarm"] = True
            return s
        self.I.collect = hot
        try:
            self.N.tick(self.app)
        finally:
            self.I.collect = real
        b = json.loads(self.srv.reqs[-1]["body"])
        self.assertEqual((b["title"], b["priority"], b["click"]),
                         ("Fermenter: over-temperature", 4, "http://localhost/#fermenter"))
        self.put({"events": {"devices": False}})
        self.N.tick(self.app)                                             # alarm over, but devices off
        self.assertEqual(len(self.srv.reqs), n + 1)
        self.put({"ntfy": {"on": False}})
        self.N.tick(self.app)
        self.assertFalse(self.N.load_state()["armed"])                    # off: starts from scratch next time


if __name__ == "__main__":
    unittest.main()
