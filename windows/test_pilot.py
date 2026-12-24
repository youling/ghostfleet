"""Exercise the generated program in an isolated profile with synthetic OS inputs."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import uuid

import build


class Release(unittest.TestCase):
    def test_reproducible(self):
        blob = build.build()
        self.assertEqual(blob, build.build())
        records = json.loads(blob.split(b"$files='")[1].split(b"'")[0])
        self.assertEqual(set(records), set(build.FILES))
        for name, (digest, encoded) in records.items():
            self.assertEqual(sha256(base64.b64decode(encoded)).hexdigest(), digest)
            self.assertEqual(base64.b64decode(encoded),
                             (build.ROOT / name).read_bytes().replace(b"\r\n", b"\n"))

    def test_lifecycle(self):
        source = build.build().decode("ascii")

        def replace(start, end, text):
            nonlocal source
            left, right = source.index(start), source.index(end, source.index(start))
            source = source[:left] + text + "\n" + source[right:]

        replace("if (!$IsWindows", "$session=", "")
        replace("$session=", "$files=", "$session=1")
        replace("$base=", "$root=", "$base=$PSScriptRoot")
        replace("function Test-Desktop", "function Assert-Device", """
function Test-Desktop {
    if (Test-Path "$base/fail") { throw 'DESKTOP_NOT_CONFIRMED' }
    $report.desktop='SYNTHETIC'
}
""")
        replace("    $ts=", "    if ($LASTEXITCODE", """
    $LASTEXITCODE=0
    $raw='{"BackendState":"Running","Self":{"ID":"fixture","Online":true}}'
""")
        replace("    $prefs=", "    if ($LASTEXITCODE", """
    $prefs='{"AutoUpdate":{"Apply":true,"Check":true}}'
    if (Test-Path "$base/disabled") { $prefs=$prefs.Replace('true','false') }
""")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first, second = root / "one.ps1", root / "two.ps1"
            first.write_bytes(source.encode())
            second.write_bytes(source.replace("0.1.0", "0.1.1", 1).encode())
            a, b = (sha256(path.read_bytes()).hexdigest() for path in (first, second))
            args = ["-NodeUid", f"node-{uuid.UUID(int=1, version=4)}",
                    "-DeviceSha256", sha256(b"fixture").hexdigest()]
            folder = root / "GhostFleet/WindowsPilot"
            pointer = folder / "current.json"

            def run(script, action, expected="", error=""):
                cmd = ["pwsh", "-NoProfile", "-NonInteractive", "-File", str(script),
                       "-Action", action, *args]
                if expected:
                    cmd.extend(["-ExpectedCurrent", expected])
                r = subprocess.run(cmd, capture_output=True, timeout=25, encoding="utf-8")
                if error:
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn(error, r.stderr)
                else:
                    self.assertEqual(r.returncode, 0, r.stderr)
                    return json.loads(r.stdout)

            self.assertFalse(run(first, "Check")["active"])
            digest = args[-1]
            args[-1] = "f" * 64
            run(first, "Install", error="WRONG_DEVICE")
            args[-1] = digest
            (root / "disabled").touch()
            run(first, "Install", error="AUTO_UPDATE_REQUIRED")
            (root / "disabled").unlink()
            self.assertFalse(folder.exists())
            (root / "fail").touch()
            run(first, "Install", error="DESKTOP_NOT_CONFIRMED")
            self.assertFalse(pointer.exists())
            run(second, "Install", error="DIFFERENT_PENDING_INSTALL")
            (root / "fail").unlink()
            self.assertTrue(run(first, "Install")["changed"])
            stamp = pointer.stat().st_mtime_ns
            self.assertFalse(run(first, "Install")["changed"])
            self.assertEqual(stamp, pointer.stat().st_mtime_ns)
            args[1] = args[1][:-1] + "2"
            run(first, "Status", error="BINDING_CONFLICT")
            args[1] = args[1][:-1] + "1"
            run(second, "Install", error="CURRENT_CHANGED")
            (root / "fail").touch()
            run(second, "Install", a, "DESKTOP_NOT_CONFIRMED")
            (root / "fail").unlink()
            self.assertTrue(run(first, "Status")["active"])
            self.assertTrue(run(second, "Install", a)["active"])
            run(first, "Rollback", a, "CURRENT_CHANGED")
            self.assertTrue(run(first, "Rollback", b)["active"])
            (folder / a / "Test-Session.ps1").write_bytes(b"drift")
            run(first, "Status", error="PACKAGE_DRIFT")
            pointer.unlink()
            run(first, "Install", error="MISSING_POINTER")


if __name__ == "__main__":
    unittest.main()
