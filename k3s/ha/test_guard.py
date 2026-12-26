import contextlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import peer_guard as guard


def fixture(me, missing=0):
    bindings, nodes, dns = [], {}, {}
    for i in (1, 2, 3):
        host = f"n{i}.fixture." + "ts.net"
        address = f"100.80.0.{i}"
        uid = "node-" + f"{i:08x}-0000-0000-0000-{i:012x}"
        b = dict(node_uid=uid, node_id=f"fixture{i}", host=host, tag="tag:server")
        bindings.append(b)
        dns[host] = {address}
        if i != missing:
            nodes[str(i)] = dict(DNSName=host + ".", ID=b["node_id"], Tags=[b["tag"]],
                                 Online=True, InNetworkMap=True, TailscaleIPs=[address],
                                 PublicKey="nodekey:" + str(i) * 64)
    status = dict(Self=nodes.pop(str(me)), Peer=nodes, BackendState="Running")
    return bindings, bindings[me-1]["node_uid"], status, {f"100.80.0.{me}"}, dns


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.b, self.uid, self.s, self.interface, self.dns = fixture(1)

    def choose(self):
        return guard.select(self.b, self.uid, self.s, self.interface, self.dns.get)

    def test_any_missing_and_survivor(self):
        for missing in (1, 2, 3):
            for me in {1, 2, 3} - {missing}:
                b, uid, status, ips, dns = fixture(me, missing)
                pairs, excluded = guard.select(b, uid, status, ips, dns.get)
                self.assertEqual(pairs, [(f"100.80.0.{6-me-missing}", f"100.80.0.{me}")])
                self.assertEqual(excluded, {b[missing-1]["node_uid"]: "device"})

    def test_reinstall_or_unverified_peer(self):
        for change in (dict(ID="replacement"), dict(Online=False), dict(InNetworkMap=False),
                       dict(Tags=[]), dict(Tags="tag:server"), dict(DNSName="renamed."),
                       dict(TailscaleIPs=["bad"]), dict(TailscaleIPs=[])):
            with self.subTest(change=change), patch.dict(self.s["Peer"]["2"], change):
                self.assertEqual(self.choose()[0], [("100.80.0.3", "100.80.0.1")])

    def test_conflicting_claims(self):
        for key in ("DNSName", "TailscaleIPs", "ID"):
            with patch.dict(self.s["Peer"], {"extra": {key: self.s["Peer"]["2"][key]}}):
                self.assertEqual(self.choose()[0], [("100.80.0.3", "100.80.0.1")])
        self.s["Peer"]["2"]["TailscaleIPs"] = ["100.80.0.3"]
        self.assertEqual(self.choose()[0], [])

    def test_dns_failure_is_local_to_peer(self):
        def flaky(host):
            if host == self.b[1]["host"]:
                raise subprocess.TimeoutExpired("tailscale", 4)
            return self.dns[host]
        self.assertEqual(guard.select(self.b, self.uid, self.s, self.interface, flaky)[0],
                         [("100.80.0.3", "100.80.0.1")])
        self.dns[self.b[1]["host"]].add("100.80.0.4")
        self.assertEqual(self.choose()[0], [("100.80.0.3", "100.80.0.1")])

    def test_only_local_tailscale_resolver_is_used(self):
        def query(*args):
            self.assertEqual(args[:4], ("tailscale", "dns", "query", "--json"))
            name, family = args[4:]
            self.assertTrue(name.endswith("."))
            self.assertEqual(family, "A")
            return json.dumps({"Name": name, "QueryType": family, "ResponseCode": "RCodeSuccess",
                               "Answers": [{"Name": name, "Type": "TypeA", "Class": "ClassINET",
                                            "Body": next(iter(self.dns[name[:-1]]))}]})
        with patch.object(guard, "call", side_effect=query):
            self.assertEqual(len(guard.select(self.b, self.uid, self.s, self.interface)[0]), 2)
        with patch.object(guard, "call", return_value='{"ResponseCode":"RCodeServerFailure"}'):
            with self.assertRaisesRegex(guard.Refused, "dns"):
                guard.select(self.b, self.uid, self.s, self.interface)

    def test_ambiguous_or_unrelated_tailscale_reply_rejected(self):
        fqdn = self.b[0]["host"] + "."
        good = dict(Name=fqdn, Type="TypeA", Class="ClassINET", Body=next(iter(self.interface)))
        for answers in ([good, good], [dict(good, Name="other.")], [dict(good, Type="TypeCNAME")], []):
            reply = dict(Name=fqdn, QueryType="A", ResponseCode="RCodeSuccess", Answers=answers)
            with patch.object(guard, "call", return_value=json.dumps(reply)), self.assertRaises(guard.Refused):
                guard.resolve(fqdn[:-1])

    def test_empty_peer_set_allows_existing_member_start_only(self):
        self.s["Peer"].clear()
        self.assertEqual(self.choose()[0], [])
        self.s["Peer"] = None
        self.assertEqual(self.choose()[0], [])

    def test_same_bound_peer_moves_address(self):
        new = "100.80.0.4"
        self.s["Peer"]["2"]["TailscaleIPs"] = [new]
        self.assertEqual(len(self.choose()[0]), 1)
        self.dns[self.b[1]["host"]] = {new}
        self.assertEqual(self.choose()[0], [("100.80.0.3", "100.80.0.1"), (new, "100.80.0.1")])

    def test_strict_local(self):
        for change in (dict(ID="replacement"), dict(Tags=[]), dict(Online=False), dict(DNSName="other."),
                       dict(TailscaleIPs=["100.80.0.2"])):
            with patch.dict(self.s["Self"], change), self.assertRaises(guard.Refused):
                self.choose()
        with patch.dict(self.s, BackendState="Stopped"), self.assertRaises(guard.Refused):
            self.choose()
        with patch.dict(self.b[1], node_id=self.b[0]["node_id"]), self.assertRaises(guard.Refused):
            self.choose()
        self.interface.clear()
        with self.assertRaises(guard.Refused):
            self.choose()

    def test_atomic_replacement_and_expiry(self):
        with patch.object(guard, "call") as run:
            guard.replace("fixture", self.choose()[0])
            run.assert_called_once_with("nft", "-f", "-", data=(
                "flush set inet fixture gf_ha4\nadd element inet fixture gf_ha4 { "
                "100.80.0.2 . 100.80.0.1 timeout 90s, 100.80.0.3 . 100.80.0.1 timeout 90s }\n"))

    def test_clear_on_failed_observation_or_apply(self):
        args = SimpleNamespace(table="fixture")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for failure in (True, False):
            with patch.object(guard, "plan", return_value=([], {}, {}), side_effect=OSError if failure else None), \
                    patch.object(guard, "replace", side_effect=[None] if failure else [OSError, None]) as writer, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(guard.reconcile(args, run_dir=Path(tmp.name)), 1)
                writer.assert_called_with("fixture", [])
                self.assertEqual(json.loads(err.getvalue())["set"], "cleared")

    def test_existing_member_only(self):
        with tempfile.TemporaryDirectory() as root:
            member = Path(root) / "server/db/etcd/member"
            (member / "snap").mkdir(parents=True)
            (member / "snap/db").write_bytes(b"fixture")
            with self.assertRaises(guard.Refused):
                guard.check_data(Path(root))
            (member / "wal").mkdir()
            (member / "wal/1.wal").write_bytes(b"fixture")
            guard.check_data(Path(root))
