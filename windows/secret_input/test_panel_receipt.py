"""Synthetic panel store and real adapter with simulated create."""
from dataclasses import replace
import json
import unittest
import uuid

import panel_receipt as p
import test_adapter


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.slot = p.Slot("demo-v1", "unit", "v1", "test", "scope", "demo",
                           "input", "cluster-a", "watch", "viewer")
        self.row = p.reserve(self.slot)
        self.rid = self.row.request_id
        self.fact = dict(target="demo-v1", subject="unit", generation="v1", context="test",
                         namespace="scope", secret="demo", key="input", cluster="cluster-a",
                         request_id=self.rid, uid=str(uuid.uuid4()), state="ACCEPTED")

    def load(self, slot):
        return self.row

    def cas(self, before, after):
        if self.row != before:
            return False
        self.row = after
        return True

    def send(self, actor="watch", **changes):
        return p.observe(self.load, self.cas, self.slot, actor, dict(self.fact, **changes))

    def read(self, actor="viewer"):
        return p.status(self.load, self.slot, actor, self.rid)

    def test_adapter_and_forged_local_files(self):
        a = test_adapter.AdapterTests()
        a.setUp()
        self.addCleanup(a.doCleanups)
        a.rid = self.rid
        a.uid = self.fact["uid"]
        a.run_cmd.return_value.stdout = a.uid.encode()
        self.assertEqual(a.call(), "ACCEPTED")
        obj = json.loads(a.run_cmd.call_args.kwargs["input"])
        self.assertEqual(obj["metadata"]["labels"]["request"], self.rid)
        a.observe("VERIFIED")
        self.assertEqual(a.call("status"), "VERIFIED")
        self.assertEqual(self.read(), "UNKNOWN")
        self.assertTrue(self.send())
        self.assertEqual(self.read(), "ACCEPTED")
        self.assertTrue(p.revoke(self.load, self.cas, self.slot, self.rid))
        a.observe("LOADED")
        self.assertEqual(a.call("status"), "LOADED")
        self.assertEqual(self.read(), "REVOKED")
        self.assertEqual(a.run_cmd.call_count, 1)

    def test_identity_and_exact_evidence(self):
        for actor in ("unit", "viewer", None):
            self.assertFalse(self.send(actor))
        for key in self.fact:
            with self.subTest(key=key):
                self.assertFalse(self.send(**{key: "wrong"}))
        self.assertFalse(self.send(extra="wrong"))
        self.assertFalse(self.send(state="LOADED"))
        self.assertTrue(self.send())
        for actor in ("unit", "watch", None):
            self.assertEqual(self.read(actor), "UNKNOWN")
        self.assertEqual(p.status(self.load, replace(self.slot, reader="other"),
                                  "other", self.rid), "UNKNOWN")
        with self.assertRaises(ValueError):
            p.reserve(replace(self.slot, observer="unit"))

    def test_monotonic(self):
        self.assertTrue(self.send())
        self.assertFalse(self.send(state="LOADED", uid=str(uuid.uuid4())))
        self.assertTrue(self.send(state="LOADED"))
        self.assertFalse(self.send())
        self.assertTrue(self.send(state="VERIFIED"))
        self.assertEqual(self.read(), "VERIFIED")
        self.assertTrue(p.revoke(self.load, self.cas, self.slot, self.rid))
        self.assertTrue(p.revoke(self.load, self.cas, self.slot, self.rid))
        self.assertFalse(self.send(state="VERIFIED"))
        self.assertEqual(self.read(), "REVOKED")

    def test_revocation_race(self):
        def race(old, new):
            self.assertTrue(p.revoke(self.load, self.cas, self.slot, self.rid))
            return self.cas(old, new)
        self.assertFalse(p.observe(self.load, race, self.slot, "watch", self.fact))
        self.assertEqual(self.read(), "REVOKED")
        self.assertFalse(self.send())

    def test_missing_or_corrupt(self):
        for row in (replace(self.row, revision=1), p.reserve(self.slot), None):
            self.row = row
            self.assertEqual(self.read(), "UNKNOWN")
            self.assertFalse(self.send())
        self.assertEqual(p.status(lambda _: 1/0, self.slot, "viewer", self.rid), "UNKNOWN")

    def test_durable_two_connections(self):
        from pathlib import Path
        import sqlite3
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        uri = (Path(tmp.name) / "panel.db").as_uri()

        def connect(mode="rw"):
            db = sqlite3.connect(uri + "?mode=" + mode, uri=True, isolation_level=None)
            self.addCleanup(db.close)
            return p.Journal(db)

        admin = connect("rwc")
        admin.provision()
        self.fact["request_id"] = rid = admin.issue(self.slot)
        worker = connect()
        with self.assertRaises(sqlite3.IntegrityError):
            worker.issue(replace(self.slot, generation="v2"))
        self.assertTrue(p.observe(worker.load, worker.cas, self.slot, "watch", self.fact))

        def delayed(old, new):
            self.assertTrue(p.revoke(admin.load, admin.cas, self.slot, rid))
            return worker.cas(old, new)
        self.assertFalse(p.observe(worker.load, delayed, self.slot, "watch",
                                   dict(self.fact, state="LOADED")))
        worker.db.close()
        admin.db.close()
        fresh = connect()
        self.assertEqual(p.status(fresh.load, self.slot, "viewer", rid), "REVOKED")
        with self.assertRaises(sqlite3.IntegrityError):
            fresh.issue(self.slot)

    def test_two_reserved_ids_cannot_cross(self):
        import sqlite3
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        j = p.Journal(db)
        j.provision()
        other = replace(self.slot, secret="second", subject="second-writer")
        first, second = j.issue(self.slot), j.issue(other)
        self.assertNotEqual(first, second)
        a = dict(self.fact, request_id=first)
        b = dict(self.fact, request_id=second, subject=other.subject, secret=other.secret,
                 uid=str(uuid.uuid4()))
        for slot, good, bad in ((self.slot, a, b), (other, b, a)):
            self.assertFalse(p.observe(j.load, j.cas, slot, "watch",
                                       dict(good, request_id=bad["request_id"])))
            self.assertTrue(p.observe(j.load, j.cas, slot, "watch", good))
            self.assertEqual(p.status(j.load, slot, "viewer", bad["request_id"]), "UNKNOWN")
        self.assertTrue(p.revoke(j.load, j.cas, self.slot, first))
        self.assertEqual(p.status(j.load, other, "viewer", second), "ACCEPTED")
