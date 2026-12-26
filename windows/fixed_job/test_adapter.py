"""Synthetic authenticated channels over a local socket pair. No listeners."""
from dataclasses import replace
import json
import socket
import unittest

import adapter
import fixed
import test_fixed


class Transport(unittest.TestCase):
    setup_slot = test_fixed.TestFixed.setup_slot
    save = test_fixed.TestFixed.save
    wait_tree = test_fixed.TestFixed.wait_tree
    wait = test_fixed.TestFixed.wait
    call = test_fixed.TestFixed.call

    def slot(self, data=b"normal"):
        self.setup_slot(data)
        self.generation = fixed.receipt(self.root, self.spec)["generation"]
        self.binding = adapter.Binding(self.root.resolve(), "fixture", "op-1", self.spec, self.generation)

    def wire(self, action, **changes):
        req = dict(protocol=fixed.PROTOCOL, action=action, operation_id="op-1", spec_digest=self.spec)
        req.update(changes)
        return fixed.canonical(req)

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
            out = adapter.exchange(self.binding, lambda: (actor, "fixture", grants[actor]), body)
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
        auth = lambda: ("a", "fixture", {"start"})
        for bad in [self.wire("start", principal="a"), self.wire("start", root="."),
                    self.wire("start", spec_digest="0"*64), self.wire("start", argv=[]),
                    good[:-1]+b',"action":"start"}', b"["*1025, b"null", b"\xff"]:
            self.assertEqual(json.loads(adapter.exchange(self.binding, auth, bad))["state"], "DENIED")
        for bad in [("a", "fixture", set()), ("a", "other", {"start"}), ("b", "fixture", {"start"})]:
            self.assertEqual(json.loads(adapter.exchange(self.binding, lambda: bad, good))["state"], "DENIED")
        self.assertEqual(self.send("read", "a")["state"], "DENIED")
        self.binding = replace(self.binding, generation="a"*32)
        r = self.send("start", "a")
        self.assertEqual(r["state"], "UNKNOWN")
        self.assertFalse(r["retry_submit"])
        self.assertEqual(self.call()["state"], "READY")

    def test_fresh_auth_each_exchange_and_missing_receipt(self):
        self.slot()
        actors = iter([("b", "fixture", {"read"}), ("b", "fixture", set())])
        def read():
            return json.loads(adapter.exchange(self.binding, lambda: next(actors), self.wire("read")))
        self.assertEqual(read()["state"], "READY")
        self.assertEqual(read()["state"], "DENIED")
        (self.root / "state/receipt.json").unlink()
        self.assertEqual(self.send("start", "a")["state"], "UNKNOWN")
        self.assertFalse((self.root / "count").exists())
