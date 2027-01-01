"""Offline fixtures only. No network, real credentials, or kubectl."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
import warnings
from unittest.mock import patch

import client

FAKE = """
import json, sys, time
from pathlib import Path
case, action, rid = sys.argv[1:]
body = sys.stdin.buffer.read()
record = Path(rid)
if action == "submit":
    assert len(body) == 64 and all(c in b"0123456789abcdef" for c in body)
    record.open("x").close()
    print(body.decode(), file=sys.stderr)
    if case == "lost": sys.exit(1)
    if case == "slow": time.sleep(4)
    if case == "echo": print(body.decode())
else:
    assert action == "status" and not body and record.exists()
receipt = dict(request_id=rid, state="LOADED" if action == "status" else "ACCEPTED")
if case == "wrong": receipt["request_id"] = "wrong"
if case == "extra": receipt["detail"] = "untrusted"
if case == "bad": receipt["state"] = "untrusted"
if case == "deny": receipt["state"] = "REJECTED"
if case == "dup": print('{"state":"REJECTED",'+json.dumps(receipt)[1:])
else: print(json.dumps(receipt))
"""


class InputTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.script = self.dir / "client.py"
        shutil.copyfile(client.__file__, self.script)
        self.receiver = self.dir / "test receiver.py"
        self.receiver.write_text(FAKE)
        self.config = self.dir / "receiver.json"
        self.exe = str(Path(sys.executable).resolve())
        self.install("ok")

    def install(self, case):
        files = [self.exe, str(self.receiver)]
        self.cfg = dict(target="demo-v1", synthetic=True,
                        argv=[self.exe, "-I", "-B", str(self.receiver), case],
                        files={f: hashlib.sha256(Path(f).read_bytes()).hexdigest() for f in files})
        self.config.write_text(json.dumps(self.cfg))

    def call(self, mode, code=0, target="demo-v1"):
        result = subprocess.run([self.exe, "-I", "-B", self.script, target, mode],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=12)
        self.assertEqual(result.returncode, code)
        lines = result.stderr.splitlines()
        self.assertTrue(lines in ([], [b"Target demo-v1"], [b"NOT_SENT"],
                                  [b"Target demo-v1", b"NOT_SENT"]))
        if code == 2:
            self.assertFalse(result.stdout)
            return
        rows = [json.loads(line) for line in result.stdout.splitlines()]
        for row in rows:
            self.assertEqual(set(row), {"target", "request_id", "state"})
            self.assertEqual(row["target"], "demo-v1")
            self.assertEqual(uuid.UUID(row["request_id"]).version, 4)
        return rows

    def test_submit_then_status(self):
        first, last = self.call("synthetic")
        self.assertEqual(first["state"], "PREPARED")
        self.assertEqual(last["state"], "ACCEPTED")
        self.assertEqual(first["request_id"], last["request_id"])
        self.assertEqual(self.call(first["request_id"])[0]["state"], "LOADED")

    def test_lost_response_no_resubmit(self):
        self.install("lost")
        first, last = self.call("synthetic", 3)
        self.assertEqual(last["state"], "UNKNOWN")
        self.assertEqual(self.call(first["request_id"])[0]["state"], "LOADED")
        self.assertEqual(len(list(self.dir.glob("????????-????-????-????-????????????"))), 1)

    def test_untrusted_receipts(self):
        for case in ("echo", "wrong", "bad", "extra", "dup"):
            with self.subTest(case=case):
                self.install(case)
                self.assertEqual(self.call("synthetic", 3)[1]["state"], "UNKNOWN")

    def test_rejection(self):
        self.install("deny")
        self.assertEqual(self.call("synthetic", 4)[1]["state"], "REJECTED")

    def test_no_override_or_wrong_mode(self):
        self.call("synthetic", 2, "other")
        for value in ("file", "prompt", "--receiver", "invalid"):
            self.call(value, 2)
        self.cfg["synthetic"] = False
        self.config.write_text(json.dumps(self.cfg))
        self.call("synthetic", 2)
        self.call("prompt", 2)

    def test_changed_adapter_rejected(self):
        self.receiver.write_text("raise SystemExit(99)")
        self.call("synthetic", 2)

    def test_changed_profile_before_dispatch(self):
        with patch.object(client, "PROFILE", self.config), patch.object(subprocess, "run") as run:
            old = client.profile()
            self.install("wrong")
            self.assertEqual(client.exchange(old, "submit", str(uuid.uuid4()), b"a"), "UNKNOWN")
            run.assert_not_called()

    def test_hidden_input_no_echo_fallback(self):
        def fallback(*args):
            warnings.warn("no tty", client.getpass.GetPassWarning)
        with patch.object(sys.stdin, "isatty", return_value=True), \
             patch.object(sys.stderr, "isatty", return_value=True), \
             patch.object(client.getpass, "getpass", side_effect=fallback):
            with self.assertRaises(client.getpass.GetPassWarning):
                client.material("prompt")

    def test_hidden_input_utf8(self):
        with patch.object(sys.stdin, "isatty", return_value=True), \
             patch.object(sys.stderr, "isatty", return_value=True), \
             patch.object(client.getpass, "getpass", return_value=" 示例 "):
            self.assertTrue(client.material("prompt") == " 示例 ".encode())

    def test_file_preserves_bytes_and_cancel_stops(self):
        path = self.dir / "sample.bin"
        path.write_bytes(bytes(range(256)))
        with patch.object(sys.stdin, "isatty", return_value=True), \
             patch.object(sys.stderr, "isatty", return_value=True), \
             patch("tkinter.Tk"), \
             patch("tkinter.filedialog.askopenfilename", side_effect=[str(path), ""]):
            self.assertTrue(client.material("file") == bytes(range(256)))
            with self.assertRaises(ValueError):
                client.material("file")

    def test_timeout(self):
        self.install("slow")
        with patch.object(client, "PROFILE", self.config):
            rid = str(uuid.uuid4())
            self.assertEqual(client.exchange(self.cfg, "submit", rid, b"a"*64, 0.15), "UNKNOWN")

    def test_empty_oversize(self):
        with patch.object(client, "PROFILE", self.config), patch.object(client, "exchange") as send:
            with contextlib.redirect_stderr(io.StringIO()):
                for value in (b"", b"x"*(client.LIMIT+1)):
                    with patch.object(client, "material", return_value=value):
                        self.assertEqual(client.main(["demo-v1", "synthetic"]), 2)
            send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
