"""Native submission contract. Only simulated processes and random temporary directories."""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import uuid
from unittest.mock import patch

import adapter


class AdapterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.ledger = self.root / "slot"
        self.ledger.mkdir()
        self.exe = self.root / ("kubectl.exe" if os.name == "nt" else "kubectl")
        self.config = self.root / "fixture"
        self.config.touch()
        self.spec = self.root / "k3s.json"
        self.cfg = dict(target="demo-v1", subject="unit", generation="v1",
                        namespace="scope", secret="demo", key="input",
                        context="test", kubectl=str(self.exe),
                        kubeconfig=str(self.config), ledger=str(self.ledger))
        self.exe.touch()
        (self.root / "adapter.py").touch()
        self.install()
        self.rid = str(uuid.uuid4())
        self.uid = str(uuid.uuid4())
        self.data = b"f"*64
        self.enterContext(patch.object(adapter, "ROOT", self.root))
        self.run_cmd = self.enterContext(patch.object(subprocess, "run"))
        self.run_cmd.return_value = subprocess.CompletedProcess([], 0, self.uid.encode())

    def install(self):
        self.spec.write_text(json.dumps(self.cfg))
        pins = {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (self.spec, self.exe, self.root / "adapter.py")}
        (self.root / "receiver.json").write_text(json.dumps(
            dict(target="demo-v1", synthetic=True, files=pins)))

    def call(self, op="submit", rid=None):
        import io
        with patch.object(adapter.sys, "stdin") as source, patch.object(adapter.sys, "stdout", io.StringIO()) as out:
            source.buffer = io.BytesIO(self.data if op == "submit" else b"")
            request = rid or self.rid
            self.assertEqual(adapter.main([op, request]), 0)
            row = json.loads(out.getvalue())
            self.assertEqual(set(row), {"request_id", "state"})
            self.assertEqual(row["request_id"], request)
            return row["state"]

    def observe(self, state, **changes):
        record = adapter.read(self.ledger / "claim.json")
        record.update(state=state, uid=self.uid)
        record.update(changes)
        (self.ledger / "observed.json").write_text(json.dumps(record))

    def test_native_create_only(self):
        self.assertEqual(self.call(), "ACCEPTED")
        args = self.run_cmd.call_args.args[0]
        self.assertEqual(args[-5:], ["create", "-f", "-", "-o", "jsonpath={.metadata.uid}"])
        self.assertEqual(args[0], str(self.exe))
        self.assertEqual(args[1:7], ["--kubeconfig", str(self.config), "--context", "test",
                                    "--namespace", "scope"])
        kw = self.run_cmd.call_args.kwargs
        self.assertEqual(kw["stderr"], subprocess.DEVNULL)
        obj = json.loads(kw["input"])
        self.assertEqual(obj["metadata"], dict(name="demo", namespace="scope", labels={"request": self.rid}))
        self.assertEqual((obj["kind"], obj["type"], obj["immutable"]), ("Secret", "Opaque", True))
        self.assertTrue(base64.b64decode(obj["data"]["input"]) == self.data)
        for file in self.ledger.iterdir():
            self.assertFalse(base64.b64encode(self.data) in file.read_bytes())
        self.assertEqual(self.call("status"), "ACCEPTED")

    def test_retirement(self):
        self.assertEqual(self.call(), "ACCEPTED")
        self.config.unlink()
        for state in ("LOADED", "VERIFIED", "REVOKED"):
            self.observe(state)
            self.assertEqual(self.call("status"), state)
        self.assertEqual(self.call("status", str(uuid.uuid4())), "UNKNOWN")
        self.run_cmd.assert_called_once()

    def test_timeout_reconciled(self):
        self.run_cmd.side_effect = subprocess.TimeoutExpired("fixture", 1)
        self.assertEqual(self.call(), "UNKNOWN")
        self.assertEqual(self.call("status"), "UNKNOWN")
        self.assertEqual(self.call(), "UNKNOWN")
        self.assertEqual(self.call(rid=str(uuid.uuid4())), "UNKNOWN")
        self.observe("LOADED")
        self.assertEqual(self.call("status"), "LOADED")
        self.run_cmd.assert_called_once()

    def test_drift(self):
        self.exe.write_bytes(b"changed")
        self.assertEqual(self.call(), "UNKNOWN")
        self.run_cmd.assert_not_called()

    def test_rejected(self):
        self.data = b""
        self.assertEqual(self.call(), "REJECTED")
        self.data = b"not-synthetic"
        self.assertEqual(self.call(), "REJECTED")
        self.assertFalse(list(self.ledger.iterdir()))
        self.run_cmd.assert_not_called()

    def test_wrong_receipt(self):
        self.assertEqual(self.call(), "ACCEPTED")
        for key in ("uid", "subject", "request_id", "target", "context", "namespace",
                    "generation", "key", "secret", "extra"):
            self.observe("LOADED", **{key: str(uuid.uuid4())})
            self.assertEqual(self.call("status"), "UNKNOWN")

    def test_untrusted_output(self):
        self.run_cmd.return_value = subprocess.CompletedProcess([], 0, b"untrusted")
        self.assertEqual(self.call(), "UNKNOWN")
        self.assertEqual(self.call("status"), "UNKNOWN")
        self.run_cmd.assert_called_once()

    def test_nonzero_exit(self):
        self.run_cmd.return_value = subprocess.CompletedProcess([], 1, self.uid.encode())
        self.assertEqual(self.call(), "UNKNOWN")
        self.assertEqual(self.call(), "UNKNOWN")
        self.run_cmd.assert_called_once()

    def test_mismatched_profile(self):
        self.cfg["target"] = "changed"
        self.install()
        self.assertEqual(self.call(), "UNKNOWN")
        self.run_cmd.assert_not_called()
