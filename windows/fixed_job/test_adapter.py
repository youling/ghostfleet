"""Synthetic authenticated channels over a local socket pair. No listeners."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import socket
from threading import Event
import unittest
from unittest.mock import patch

import adapter
import fixed
import test_fixed


class Transport(unittest.TestCase):
    setup_slot = test_fixed.TestFixed.setup_slot
    save = test_fixed.TestFixed.save
    wait_tree = test_fixed.TestFixed.wait_tree
    wait = test_fixed.TestFixed.wait
    call = test_fixed.TestFixed.call

    def slot(self, data=b"normal", **options):
        self.setup_slot(data, **options)
        self.generation = fixed.receipt(self.root, self.spec)["generation"]
        self.binding = adapter.Binding(self.root.resolve(), "fixture", "op-1", self.spec, self.generation)

    def wire(self, action, **changes):
        req = dict(protocol=fixed.PROTOCOL, action=action, operation_id="op-1", spec_digest=self.spec)
        req.update(changes)
        return fixed.canonical(req)

    def grant(self, actor, actions, target="fixture"):
        return adapter.Grant(actor, target, frozenset(actions), self.binding)

    def send(self, action, actor, lose_reply=False):
        grants = {"a": {"start", "cancel"}, "b": {"status", "read"}}
        client, server = socket.socketpair()
        with client, server:
            client.settimeout(2)
            server.settimeout(2)
            client.sendall(self.wire(action))
            client.shutdown(socket.SHUT_WR)
            with server.makefile("rb") as stream:
                body = stream.read(1025)
            if lose_reply:
                client.close()
            out = adapter.exchange(self.binding, lambda: self.grant(actor, grants[actor]), body)
            if lose_reply:
                return
            server.sendall(out)
            server.shutdown(socket.SHUT_WR)
            with client.makefile("rb") as stream:
                return json.load(stream)

    def test_lost_reply_then_read_original(self):
        self.slot()
        self.send("start", "a", lose_reply=True)
        self.wait("SUCCEEDED")
        status = self.send("status", "b")
        self.assertNotIn("result_ref", status)
        r = self.send("read", "b")
        self.assertEqual(r["generation"], self.generation)
        self.assertEqual(r["result_sha256"], fixed.digest(b"synthetic"))
        self.assertNotIn("pid", r)
        self.assertEqual(self.send("start", "a")["generation"], self.generation)
        self.assertEqual((self.root / "count").read_bytes(), b"1")
        (self.root / "state/result.bin").unlink()
        self.assertEqual(self.send("read", "b")["state"], "UNKNOWN")

    def test_lost_cancel_reply(self):
        self.slot(b"wait")
        self.send("start", "a")
        self.wait_tree()
        self.send("cancel", "a", lose_reply=True)
        self.wait("CANCELLED")
        self.assertEqual(self.send("read", "b")["state"], "CANCELLED")
        self.assertEqual((self.root / "count").read_bytes(), b"1")

    def test_reject_cross_binding_and_malformed(self):
        self.slot()
        good = self.wire("start")
        auth = lambda: self.grant("a", {"start"})
        for bad in [self.wire("start", principal="a"), self.wire("start", root="."),
                    self.wire("start", spec_digest="0"*64), self.wire("start", argv=[]),
                    good[:-1]+b',"action":"start"}', b"["*1025, b"null", b"\xff"]:
            self.assertEqual(json.loads(adapter.exchange(self.binding, auth, bad))["state"], "DENIED")
        for bad in [self.grant("a", set()), self.grant("a", {"start"}, "other"), self.grant("b", {"start"})]:
            self.assertEqual(json.loads(adapter.exchange(self.binding, lambda: bad, good))["state"], "DENIED")
        self.assertEqual(self.send("read", "a")["state"], "DENIED")
        self.binding = replace(self.binding, generation="a"*32)
        r = self.send("start", "a")
        self.assertEqual(r["state"], "UNKNOWN")
        self.assertFalse(r["retry_submit"])
        self.assertEqual(self.call()["state"], "READY")

    def test_fresh_auth_each_exchange_and_missing_receipt(self):
        self.slot()
        actors = iter([self.grant("b", {"read"}), self.grant("b", set())])
        def read():
            return json.loads(adapter.exchange(self.binding, lambda: next(actors), self.wire("read")))
        self.assertEqual(read()["state"], "READY")
        self.assertEqual(read()["state"], "DENIED")
        (self.root / "state/receipt.json").unlink()
        self.assertEqual(self.send("start", "a")["state"], "UNKNOWN")
        self.assertFalse((self.root / "count").exists())

    def test_discovery_intersects_roles_and_grants_without_side_effects(self):
        self.slot()
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns)
                  for p in self.root.rglob("*") if p.is_file()}
        all_actions = {"start", "cancel", "status", "read", "other"}
        for actor, grants, expected in [
                ("a", all_actions, ["start", "cancel"]), ("b", all_actions, ["status", "read"]),
                ("b", {"status"}, ["status"]), ("b", {"start"}, []), ("b", set(), []),
                ("unrelated", all_actions, [])]:
            with self.subTest(actor=actor, grants=grants):
                auth = lambda: self.grant(actor, grants)
                self.assertEqual(adapter.discover(self.binding, auth),
                                 dict(protocol=fixed.PROTOCOL, actions=expected) if expected else None)
                for action in all_actions.difference(expected):
                    response = adapter.exchange(self.binding, auth, self.wire(action))
                    self.assertEqual(json.loads(response), dict(state="DENIED", retry_submit=False))
        self.assertEqual(before, {p: (p.read_bytes(), p.stat().st_mtime_ns)
                                  for p in self.root.rglob("*") if p.is_file()})

    def test_unbound_legacy_and_cross_slot_grants_fail_closed(self):
        self.slot()
        binding = self.binding
        grant = self.grant("b", {"status", "read"})
        wrong = [replace(binding, **{field: value}) for field, value in (
            ("root", binding.root.parent), ("node_uid", "other"), ("operation_id", "other"),
            ("spec_digest", "0"*64), ("generation", "f"*32))]
        invalid = [(None, grant), (binding, None), (binding, ("b", "fixture", {"read"})),
                   (binding, replace(grant, binding=None)), (binding, replace(grant, target="other"))]
        invalid.extend((binding, replace(grant, binding=b)) for b in wrong)
        self.slot()  # A second valid slot, same actors, target and operation name, new generation.
        invalid.append((self.binding, grant))
        for slot, decision in invalid:
            with self.subTest(slot=slot, decision=decision):
                auth = lambda: decision
                self.assertIsNone(adapter.discover(slot, auth))
                body = self.wire("read", spec_digest=slot.spec_digest if slot else self.spec)
                self.assertEqual(json.loads(adapter.exchange(slot, auth, body)),
                                 dict(state="DENIED", retry_submit=False))
        for field in ("actor_ref", "binding", "generation", "handle"):
            bad = self.wire("read", **{field: "a"})
            self.assertEqual(json.loads(adapter.exchange(binding, lambda: grant, bad))["state"], "DENIED")

    def test_reauthenticate_and_apply_separate_windows(self):
        self.slot(cancel_window=True)
        original = self.grant("a", {"start", "cancel"})
        grants = iter([original, None, original])
        auth = lambda: next(grants)
        self.assertEqual(adapter.discover(self.binding, auth)["actions"], ["start", "cancel"])
        self.assertEqual(json.loads(adapter.exchange(self.binding, auth, self.wire("start")))["state"],
                         "DENIED")
        self.p["dispatch_enabled"] = False
        self.save()
        self.assertEqual(adapter.discover(self.binding, auth)["actions"], ["cancel"])
        self.assertEqual(self.send("start", "a")["state"], "DENIED")
        self.p["dispatch_enabled"] = True
        self.save()
        submit = lambda: original
        observer = lambda: self.grant("b", {"status", "read"})
        with patch.object(fixed.time, "time", return_value=self.p["submit_until"]):
            self.assertEqual(adapter.discover(self.binding, submit)["actions"], ["cancel"])
            self.assertEqual(self.send("start", "a")["state"], "DENIED")
        with patch.object(fixed.time, "time", return_value=self.p["cancel_until"]):
            self.assertIsNone(adapter.discover(self.binding, submit))
            self.assertEqual(self.send("cancel", "a")["state"], "DENIED")
            self.assertEqual(adapter.discover(self.binding, observer)["actions"], ["status", "read"])
        with patch.object(fixed.time, "time", return_value=self.p["observe_until"]):
            self.assertIsNone(adapter.discover(self.binding, observer))
            self.assertEqual(self.send("read", "b")["state"], "DENIED")
        self.assertFalse((self.root / "count").exists())

    def test_stale_or_missing_receipt_hides_actions_and_never_dispatches(self):
        self.slot()
        original = self.binding
        for missing in (False, True):
            if missing:
                self.binding = original
                (self.root / "state/receipt.json").unlink()
            else:
                self.binding = replace(original, generation="f"*32)
            for actor, action in [("a", "start"), ("b", "read")]:
                self.assertIsNone(adapter.discover(self.binding, lambda: self.grant(actor, {action})))
                result = self.send(action, actor)
                self.assertEqual((result["state"], result["retry_submit"]), ("UNKNOWN", False))
                self.assertNotIn("result_ref", result)
            self.assertFalse((self.root / "count").exists())

    def test_receipt_must_still_match_original_work_and_input(self):
        self.slot()
        receipt = fixed.receipt(self.root, self.spec)
        observer = lambda: self.grant("b", {"read"})
        for key in ("work", "node_uid", "operation_id", "session_generation",
                    "executor", "input_sha256", "launcher_sha256"):
            with self.subTest(key=key):
                fixed.write(self.root, {**receipt, key: "other"})
                self.assertIsNone(adapter.discover(self.binding, observer))
                self.assertEqual(self.send("read", "b")["state"], "UNKNOWN")
                self.assertEqual(self.send("start", "a")["state"], "UNKNOWN")
                self.assertFalse((self.root / "count").exists())

    def test_original_observer_reconciles_without_resubmission(self):
        self.slot()
        # Pause after durable reservation, before the monitor can own the lease.
        reserved, proceed = Event(), Event()
        popen = fixed.subprocess.Popen

        def delayed_monitor(*args, **kwargs):
            if "monitor" in args[0]:
                reserved.set()
                if not proceed.wait(10):
                    raise TimeoutError("monitor barrier")
            return popen(*args, **kwargs)

        with ThreadPoolExecutor(1) as pool, patch.object(fixed.subprocess, "Popen", delayed_monitor):
            start = pool.submit(self.send, "start", "a", lose_reply=True)
            try:
                self.assertTrue(reserved.wait(10))
                early = self.send("status", "b")
            finally:
                proceed.set()
            self.assertIsNone(start.result(timeout=10))
        self.assertEqual((early["state"], early["retry_submit"]), ("UNKNOWN", False))
        self.wait("SUCCEEDED")
        status = self.send("status", "b")
        result = self.send("read", "b")
        for reply in (early, status, result):
            for key in ("node_uid", "operation_id", "spec_digest", "generation"):
                self.assertEqual(reply[key], getattr(self.binding, key))
            self.assertFalse(reply["retry_submit"])
        for reply in (early, status):
            self.assertNotIn("result_ref", reply)
            self.assertNotIn("result_sha256", reply)
        self.assertEqual(result["state"], "SUCCEEDED")
        self.assertEqual(result["result_ref"], self.generation + "/result.bin")
        self.assertEqual(result["result_sha256"], fixed.digest(b"synthetic"))
        self.assertEqual((self.root / "count").read_bytes(), b"1")
