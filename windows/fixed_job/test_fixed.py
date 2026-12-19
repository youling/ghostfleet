import concurrent.futures
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import fixed as f


LAUNCHER = b"""
from pathlib import Path
import subprocess, sys, time
data, out = map(Path, sys.argv[1:])
with open('count', 'ab') as record:
    record.write(b'1')
if data.read_bytes() == b'wait':
    child = subprocess.Popen([sys.executable, '-I', '-S', '-c',
        "import time; from pathlib import Path; time.sleep(2); Path('late').touch()"])
    Path('spawned').touch()
    time.sleep(12)
elif data.read_bytes() == b'fail':
    sys.exit(17)
else:
    time.sleep(.4)
    out.write_bytes(b'synthetic')
"""


class TestFixed(unittest.TestCase):
    def setup_slot(self, data=b"normal", runtime=10, cancel_window=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.root = Path(tmp.name)
        (root / "launcher.py").write_bytes(LAUNCHER)
        (root / "input.bin").write_bytes(data)
        now = int(time.time())
        self.p = dict(work="work-a", node_uid="fixture", operation_id="op-1",
                      session_generation="session-1", submitter="a", observer="b", executor=f.executor_id(),
                      input_sha256=f.digest(data), launcher_sha256=f.digest(LAUNCHER),
                      route="offline", budget="fixture", runtime_seconds=runtime,
                      submit_until=now+40, observe_until=now+60, dispatch_enabled=True)
        if cancel_window:
            self.p["cancel_until"] = now + 55
        self.save()
        self.spec = f.prepare(root)

    def save(self):
        (self.root / "profile.json").write_text(json.dumps(self.p))

    def call(self, action="read", actor=None, **changes):
        req = dict(protocol=f.PROTOCOL, action=action, operation_id="op-1", spec_digest=self.spec)
        req.update(changes)
        return f.invoke(self.root, actor or ("a" if action in ("start", "cancel") else "b"), req)

    def wait(self, *states):
        for _ in range(250):
            r = self.call()
            if r["state"] in states:
                return r
            time.sleep(.04)
        self.fail(r)

    def wait_tree(self):
        for _ in range(150):
            if (self.root / "spawned").exists():
                return
            time.sleep(.04)
        self.fail(self.call())

    def test_disconnect_and_concurrent_retries(self):
        self.setup_slot()
        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            replies = list(pool.map(self.call, ["start"] * 6))
        running = self.wait("RUNNING")
        self.assertEqual(self.call("start")["pid"], running["pid"])
        result = self.wait("SUCCEEDED")
        self.assertEqual({r["generation"] for r in replies}, {result["generation"]})
        self.assertEqual(self.call("start"), {k: v for k, v in result.items() if k != "dispatch_expired"})
        self.assertEqual(result["result_sha256"], f.digest(b"synthetic"))
        self.assertEqual((self.root / "count").read_bytes(), b"1")
        self.assertEqual(result["harness_state"], "UNVERIFIED")
        (self.root / "state/result.bin").write_bytes(b"changed")
        self.assertEqual(self.call()["reason"], "result_mismatch")

    def test_client_exits_then_new_process_reads_original(self):
        self.setup_slot()
        request = dict(protocol=f.PROTOCOL, operation_id="op-1", spec_digest=self.spec)
        def client(actor, action):
            code = ("import json,sys,fixed; print(json.dumps(fixed.invoke("
                    "sys.argv[1], sys.argv[2], json.loads(sys.argv[3]))))")
            return json.loads(subprocess.check_output([
                sys.executable, "-B", "-c", code, str(self.root), actor,
                json.dumps(dict(request, action=action))], cwd=Path(__file__).parent))
        accepted = client("a", "start")
        self.assertEqual(accepted["state"], "RESERVED")
        result = self.wait("SUCCEEDED")
        self.assertEqual(client("b", "read"), result)
        self.assertEqual(client("a", "start")["generation"], result["generation"])
        self.assertEqual(accepted["generation"], result["generation"])
        self.assertEqual((self.root / "count").read_bytes(), b"1")

    def test_wrong_executor_and_changed_input(self):
        self.setup_slot()
        with patch.object(f, "executor_id", return_value="wrong"):
            with self.assertRaisesRegex(ValueError, "EXECUTOR"):
                self.call("start")
        (self.root / "input.bin").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "DIGEST"):
            self.call("start")
        self.assertEqual(self.call()["state"], "READY")
        self.p["budget"] = "other"
        self.save()
        with self.assertRaisesRegex(ValueError, "CONFLICT"):
            self.call("start")

    def test_readonly_and_conflicts(self):
        self.setup_slot()
        def inventory():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns)
                    for p in self.root.rglob("*") if p.is_file()}
        before = inventory()
        self.assertEqual(self.call("status"), self.call())
        for action, who in [("start","b"),("cancel","b"),("read","a"),("status","c")]:
            with self.assertRaisesRegex(ValueError, "DENIED"):
                self.call(action, who)
        for change in [dict(spec_digest="other"), dict(operation_id="other"),
                       dict(argv=[]), dict(actor_ref="a")]:
            with self.assertRaises(ValueError):
                self.call("start", **change)
        self.assertEqual(inventory(), before)

    def test_cancel_tree(self):
        self.setup_slot(b"wait")
        r = self.call("start")
        self.wait_tree()
        self.assertTrue(self.call("cancel")["cancel_requested"])
        end = self.wait("CANCELLED")
        self.assertEqual(end["generation"], r["generation"])
        self.assertEqual(end["active_processes"], 0)
        self.assertEqual(self.call("start")["state"], "CANCELLED")
        time.sleep(2.2)
        self.assertFalse((self.root / "late").exists())

    def test_cancel_before_dispatch_and_no_reinitialization(self):
        self.setup_slot()
        with self.assertRaises(FileExistsError):
            f.prepare(self.root)
        r = self.call("cancel")
        self.assertEqual(r["state"], "CANCELLED")
        self.assertEqual(self.call("start"), r)
        self.assertFalse((self.root / "count").exists())

    def test_revocation_during_run_can_still_cancel(self):
        self.setup_slot(b"wait")
        start = self.call("start")
        self.wait_tree()
        self.p["dispatch_enabled"] = False
        tmp = self.root / "new.json"
        tmp.write_text(json.dumps(self.p))
        tmp.replace(self.root / "profile.json")
        self.assertEqual(self.call()["generation"], start["generation"])
        self.call("cancel")
        self.assertEqual(self.wait("CANCELLED")["active_processes"], 0)

    def test_lost_monitor(self):
        self.setup_slot(b"wait")
        real = subprocess.Popen
        with patch.object(f.subprocess, "Popen") as spawn:
            workers = []
            def remember(*args, **kw):
                proc = real(*args, **kw)
                if "monitor" in args[0]:
                    workers.append(proc)
                return proc
            spawn.side_effect = remember
            self.call("start")
        self.wait_tree()
        workers[0].kill()
        workers[0].wait(timeout=5)
        self.assertEqual(self.call("status")["state"], "UNKNOWN")
        self.assertFalse(self.call("start")["retry_submit"])
        self.assertEqual(self.call("cancel")["state"], "UNKNOWN")
        time.sleep(2.2)
        self.assertFalse((self.root / "late").exists())
        self.assertEqual((self.root / "count").read_bytes(), b"1")

    def test_reserved_without_monitor(self):
        self.setup_slot()
        with patch.object(f, "executor_id", return_value=self.p["executor"]), \
                patch.object(f.subprocess, "Popen", side_effect=OSError) as spawn:
            self.assertEqual(self.call("start")["state"], "UNKNOWN")
            self.assertEqual(self.call("start")["state"], "UNKNOWN")
            spawn.assert_called_once()
        (self.root / "state/receipt.json").unlink()
        self.assertEqual(self.call("start")["state"], "UNKNOWN")

    def test_revoked_and_expired(self):
        self.setup_slot()
        self.p["dispatch_enabled"] = False
        self.save()
        with self.assertRaisesRegex(ValueError, "REVOKED"):
            self.call("start")
        with patch.object(f.time, "time", return_value=self.p["submit_until"]):
            with self.assertRaisesRegex(ValueError, "EXPIRED"):
                self.call("start")
            self.assertEqual(self.call()["state"], "EXPIRED")
        with patch.object(f.time, "time", return_value=self.p["observe_until"]):
            with self.assertRaisesRegex(ValueError, "EXPIRED"):
                self.call("status")

    def test_cancel_window_is_explicit_and_bound(self):
        self.setup_slot(b"wait", cancel_window=True)
        generation = self.call("start")["generation"]
        self.wait_tree()
        with patch.object(f.time, "time", return_value=self.p["submit_until"]):
            with self.assertRaisesRegex(ValueError, "EXPIRED"):
                self.call("start")
            with self.assertRaisesRegex(ValueError, "DENIED"):
                self.call("cancel", "b")
            self.assertEqual(self.call("cancel")["generation"], generation)
        self.assertEqual(self.wait("CANCELLED")["active_processes"], 0)
        self.assertEqual((self.root / "count").read_bytes(), b"1")
        with patch.object(f.time, "time", return_value=self.p["cancel_until"]):
            with self.assertRaisesRegex(ValueError, "EXPIRED"):
                self.call("cancel")
            self.assertEqual(self.call("status")["state"], "CANCELLED")

    def test_legacy_cancel_not_extended_and_changed_profile_conflicts(self):
        self.setup_slot()
        with patch.object(f.time, "time", return_value=self.p["submit_until"]):
            with self.assertRaisesRegex(ValueError, "EXPIRED"):
                self.call("cancel")
        self.p["cancel_until"] = self.p["observe_until"]
        self.save()
        with self.assertRaisesRegex(ValueError, "CONFLICT"):
            self.call("cancel")
        for invalid in (True, "1", self.p["submit_until"] - 1, self.p["observe_until"] + 1):
            self.p["cancel_until"] = invalid
            self.save()
            with self.assertRaisesRegex(ValueError, "BOUNDS"):
                self.call("cancel")

    def test_outer_host_shutdown_is_unknown_not_retried(self):
        from job_tree import Tree
        self.setup_slot(b"wait")
        request = dict(protocol=f.PROTOCOL, action="start", operation_id="op-1", spec_digest=self.spec)
        code = ("import fixed,json,sys,time; assert sys.stdin.buffer.read(1)==b'G'; "
                "fixed.invoke(sys.argv[1], 'a', json.loads(sys.argv[2])); time.sleep(20)")
        with Tree() as host:
            client = subprocess.Popen([sys.executable, "-B", "-c", code, str(self.root), json.dumps(request)],
                                      stdin=subprocess.PIPE, cwd=Path(__file__).parent)
            try:
                with client.stdin:
                    host.attach(client)
                    client.stdin.write(b"G")
                self.wait_tree()
                host.stop()
                self.assertEqual(host.active(), 0)
            finally:
                if client.poll() is None:
                    client.kill()
                client.wait(timeout=5)
        # Job accounting can reach zero before Windows releases the byte lock.
        self.assertEqual(self.wait("UNKNOWN")["reason"], "owner_not_confirmed")
        self.assertFalse(self.call("start")["retry_submit"])
        self.assertEqual((self.root / "count").read_bytes(), b"1")

    def test_timeout(self):
        self.setup_slot(b"wait", 1)
        self.call("start")
        self.wait_tree()
        self.assertEqual(self.wait("TIMED_OUT")["active_processes"], 0)

    def test_failure(self):
        self.setup_slot(b"fail")
        self.call("start")
        self.assertEqual(self.wait("FAILED")["exit_code"], 17)
