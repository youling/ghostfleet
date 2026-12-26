"""Exercise full refreshes with synthetic provider, interface, clock and nft I/O."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import peer_guard as guard
from test_guard import fixture


class ContinuityTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.now = 200
        self.boot = "first"
        self.probes = []
        self.drop = set()
        self.writes = []
        self.fail_apply = False
        self.during_probe = None
        self.load(1)
        for name, fn in (("call", self.call), ("boot_id", lambda: self.boot),
                         ("boottime", lambda: self.now)):
            mock = patch.object(guard, name, fn)
            mock.start()
            self.addCleanup(mock.stop)

    def load(self, me, missing=0):
        self.b, uid, self.s, self.ips, self.dns = fixture(me, missing)
        root = self.base / str(me)
        member = root / "server/db/etcd/member"
        for file in (member / "snap/db", member / "wal/1.wal"):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b"fixture")
        self.args = SimpleNamespace(table="lab", local_uid=uid, bindings=root / "profile",
                                    data_dir=root, continuity_seconds=1800)
        self.args.bindings.write_text(json.dumps(self.b))
        self.record = root / "ghostfleet-ha.lab.json"

    def call(self, *args, data=None):
        if args == ("tailscale", "status", "--json"):
            return json.dumps(self.s)
        if args == ("ip", "-j", "-4", "addr", "show", "dev", "tailscale0"):
            return json.dumps([dict(flags=["UP"], addr_info=[
                dict(family="inet", local=ip) for ip in self.ips])])
        if args[:4] == ("tailscale", "dns", "query", "--json"):
            fqdn = args[4]
            answers = [{"Name": fqdn, "Type": "TypeA", "Class": "ClassINET", "Body": ip}
                       for ip in self.dns[fqdn[:-1]]]
            return json.dumps(dict(Name=fqdn, QueryType="A", ResponseCode="RCodeSuccess", Answers=answers))
        if args[:-1] == ("tailscale", "ping", "--tsmp", "--c=1", "--timeout=3s"):
            ip = args[-1]
            self.probes.append(ip)
            if self.during_probe:
                self.during_probe(ip)
            if ip in self.drop:
                raise subprocess.TimeoutExpired(args, 4)
            return f"pong from fixture ({ip}, 12345) via TSMP in 2ms\n"
        self.assertEqual(args, ("nft", "-f", "-"))
        self.writes.append(data)
        if self.fail_apply and "add element" in data:
            raise OSError("synthetic")
        return ""

    def tick(self, expected):
        out = io.StringIO()
        self.probes.clear()
        self.writes.clear()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            result = guard.reconcile(self.args, run_dir=self.args.data_dir)
        report = json.loads(out.getvalue())
        self.assertEqual(result, int(expected is None), report)
        self.assertEqual(report.get("admitted"), expected, report)
        self.assertEqual(self.writes[-1].count(" timeout "), expected or 0)
        if not expected:
            self.assertEqual(self.writes[-1], "flush set inet lab gf_ha4\n")
        return report

    def test_common_outage_all_voters_non_sliding_deadline(self):
        for me in (1, 2, 3):
            self.load(me)
            self.assertEqual(self.tick(2)["checkpoint"], "saved")
            self.assertFalse(self.probes)
            self.assertNotIn("nodekey", self.record.read_text())
            self.assertNotIn("100.80", self.record.read_text())
        for age in [*range(20, 1060, 20), 1750, 1795, 1800]:
            self.now = 200 + age
            for me in (1, 2, 3):
                self.load(me)
                self.s["Self"]["Online"] = False
                for node in self.s["Peer"].values():
                    node["Online"] = False
                if age == 1800:
                    self.tick(None)
                    self.assertFalse(self.record.exists())
                elif age == 1795:
                    self.tick(0)
                else:
                    report = self.tick(2)
                    self.assertEqual(report["self_online_age_s"], age)
                    self.assertEqual(len(self.probes), 2)
                    self.assertEqual(len(report["continued"]), 2)
                    for pair in report["continued"].values():
                        self.assertEqual(pair["both_online_age_s"], age)
                        self.assertEqual(pair["lease_s"], min(90, 1795 - age))
                        self.assertTrue(pair["tsmp"])
                    if age == 1750:
                        self.assertEqual(self.writes[-1].count("timeout 45s"), 2)
        self.load(1)
        self.tick(2)
        self.assertFalse(self.probes)

    def test_control_loss_does_not_override_local_identity(self):
        for change in (dict(ID="replacement"), dict(Tags=[]), dict(InNetworkMap=False),
                       dict(Expired=True), dict(KeyExpiry="2020-01-01T00:00:00.123456789Z"),
                       dict(PublicKey=None), dict(Online=None), dict(DNSName="changed.")):
            with self.subTest(change=change):
                self.load(1)
                self.tick(2)
                self.s["Self"].update(dict(Online=False) | change)
                self.tick(None)
                self.assertFalse(self.probes)
                self.assertFalse(self.record.exists())
        self.load(1)
        self.tick(2)
        self.s["Self"]["Online"] = False
        self.ips.clear()
        self.assertEqual(self.tick(None)["reason"], "interface")

    def test_missing_revoked_or_reassigned_never_inherits(self):
        for change in (dict(ID="replacement"), dict(InNetworkMap=False), dict(Expired=True),
                       dict(Tags=[]), dict(PublicKey="nodekey:" + "a"*64), dict(Online=1),
                       dict(KeyExpiry="bad"), dict(TailscaleIPs=["100.80.0.4"])):
            with self.subTest(change=change):
                self.load(1)
                self.tick(2)
                self.s["Self"]["Online"] = False
                self.s["Peer"]["2"].update(change)
                if "TailscaleIPs" in change:
                    self.dns[self.b[1]["host"]] = set(change["TailscaleIPs"])
                self.tick(1)
                self.assertEqual(self.probes, ["100.80.0.3"])
                self.load(1)
                self.s["Self"]["Online"] = False
                self.tick(1)
        self.load(1, missing=2)
        self.tick(1)
        self.load(1)
        self.s["Self"]["Online"] = False
        self.tick(1)
        self.assertEqual(self.probes, ["100.80.0.3"])

    def test_probe_failure_and_control_recovery(self):
        self.tick(2)
        self.s["Peer"]["2"]["Online"] = False
        self.drop.add("100.80.0.2")
        self.assertEqual(self.tick(1)["excluded"][self.b[1]["node_uid"]], "no_tsmp")
        self.assertCountEqual(self.probes, ["100.80.0.2", "100.80.0.3"])
        self.now += 1000
        self.drop.clear()
        self.assertEqual(len(self.tick(2)["continued"]), 1)
        self.now += 801
        self.tick(1)
        self.s["Peer"]["2"]["Online"] = True
        self.tick(2)
        self.assertFalse(self.probes)

    def test_second_snapshot_changes(self):
        self.tick(2)
        self.s["Self"]["Online"] = False
        self.during_probe = lambda ip: self.s["Peer"]["2"].update(Tags=[])
        self.tick(1)
        self.during_probe = lambda ip: self.s["Self"].update(PublicKey="nodekey:" + "f"*64)
        self.assertEqual(self.tick(None)["reason"], "self_changed")
        self.load(1)
        self.tick(2)
        self.s["Self"]["Online"] = False
        self.during_probe = lambda ip: self.s["Self"].update(Online=True)
        self.tick(2)
        self.assertEqual(self.tick(2)["continued"], {})

    def test_prior_proof_scope_and_expiration(self):
        for kind in ("boot", "data", "table", "future", "window", "disabled", "absent", "corrupt"):
            with self.subTest(kind=kind):
                self.load(1)
                self.tick(2)
                self.s["Self"]["Online"] = False
                if kind == "boot":
                    self.boot = "next"
                if kind == "data":
                    (self.args.data_dir / "server/db/etcd/member/snap/db").unlink()
                if kind == "table":
                    self.record.rename(self.record.with_suffix(".other"))
                if kind == "future":
                    self.now -= 1
                if kind == "window":
                    self.args.continuity_seconds = 1801
                if kind == "disabled":
                    self.args.continuity_seconds = 0
                if kind == "absent":
                    self.record.unlink()
                if kind == "corrupt":
                    self.record.write_text("{")
                self.tick(None)
                self.assertFalse(self.probes)

    def test_no_witness_after_failed_apply(self):
        self.fail_apply = True
        self.assertEqual(self.tick(None)["set"], "cleared")
        self.assertFalse(self.record.exists())
        self.fail_apply = False
        self.s["Self"]["Online"] = False
        self.tick(None)

    def test_tsmp_positive_evidence_required(self):
        ip = "100.80.0.2"
        for reply in ("", "pong from test (100.80.0.1) via TSMP in 2ms",
                      f"{ip} is local Tailscale IP", f"pong from test ({ip}) via DERP in 2ms"):
            with patch.object(guard, "call", return_value=reply):
                self.assertFalse(guard.probe(ip))

    def test_default_remains_strict_and_invalidates_prior_state(self):
        self.tick(2)
        self.args.continuity_seconds = 0
        self.s["Self"]["Online"] = False
        self.assertEqual(self.tick(None)["reason"], "self")
        self.assertFalse(self.record.exists())
        self.args.continuity_seconds = 1800
        self.tick(None)
        self.assertFalse(self.probes)

    def test_identity_conflict_or_dns_loss_during_outage(self):
        for kind in ("name", "ownership", "dns", "missing"):
            with self.subTest(kind=kind):
                self.load(1)
                self.tick(2)
                self.s["Self"]["Online"] = False
                if kind == "name":
                    self.s["Peer"]["extra"] = dict(DNSName=self.b[1]["host"] + ".")
                if kind == "ownership":
                    self.s["Peer"]["extra"] = dict(TailscaleIPs=["100.80.0.2"])
                if kind == "dns":
                    self.dns[self.b[1]["host"]].clear()
                if kind == "missing":
                    del self.s["Peer"]["2"]
                self.tick(1)
                self.assertEqual(self.probes, ["100.80.0.3"])
                self.load(1)
                self.s["Self"]["Online"] = False
                self.tick(1)
                self.assertEqual(self.probes, ["100.80.0.3"])

    def test_expiry_during_probe_and_changed_local_key(self):
        self.tick(2)
        self.s["Self"]["Online"] = False
        self.during_probe = lambda ip: setattr(self, "now", 2000)
        self.assertEqual(self.tick(None)["reason"], "self_expired")
        self.during_probe = None
        self.load(1)
        self.tick(2)
        self.s["Self"]["PublicKey"] = "nodekey:" + "b"*64
        self.s["Peer"]["2"]["Online"] = False
        self.tick(1)
        self.assertFalse(self.probes)

    def test_self_loses_control_while_one_peer_is_already_offline(self):
        self.tick(2)
        self.now += 120
        self.s["Peer"]["2"]["Online"] = False
        self.during_probe = lambda ip: self.s["Self"].update(Online=False)
        report = self.tick(2)
        self.assertFalse(report["self_online"])
        self.assertEqual(len(report["continued"]), 2)
        for proof in report["continued"].values():
            self.assertEqual(proof["both_online_age_s"], 120)
        self.now += 1680
        self.tick(None)

    def test_online_pair_does_not_depend_on_extra_probe(self):
        self.tick(2)
        self.s["Peer"]["2"]["Online"] = False
        self.drop.add("100.80.0.3")
        report = self.tick(2)
        self.assertEqual(list(report["continued"]), [self.b[1]["node_uid"]])
