import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

if os.name == "nt":
    import desktop_cli as cli


@unittest.skipUnless(os.name == "nt", "Windows job object")
class DesktopTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "runs").mkdir()
        exe = Path(sys.executable)
        self.tool = self.root / "tool.py"
        self.tool.write_text("""import pathlib,sys,time
if sys.argv[1]=='sleep': time.sleep(20)
print(sys.stdin.read() if sys.argv[1]=='stdin' else pathlib.Path(sys.argv[-1]).read_text())
""")
        self.entries = [dict(argv=["sample", name], prefix=[str(exe), "-I", str(self.tool)],
                             input="file" if name == "file" else "stdin", input_flag="-i",
                             files={str(p): cli.digest(p.read_bytes()) for p in [exe,self.tool]},
                             timeout=5) for name in ("file","stdin","sleep")]
        self.save()
        self.req = dict(action="start", operation_id="test-001", argv=["sample","file"], text="s ; echo $x &")
        self.read = dict(action="read", operation_id="test-001")

    def save(self):
        (self.root / "commands.json").write_text(json.dumps(dict(enabled=True, actor="a"*64,
                                                              node_uid="w", commands=self.entries)))

    def invoke(self, r):
        return cli.invoke(self.root, "w", "a"*64, r)

    def wait(self):
        for _ in range(130):
            s = self.invoke(self.read)
            if s["state"] != "RUNNING":
                return s
            time.sleep(.075)
        self.fail("still running")

    def test_lost_start_and_reconnect(self):
        self.invoke(self.req)
        with self.assertRaisesRegex(ValueError,"CONFLICT"):
            self.invoke(dict(self.req,text="other"))
        result = self.wait()
        self.assertEqual(result["state"],"SUCCEEDED", result)
        self.assertEqual(result["stdout"].strip(), self.req["text"])
        self.assertEqual(self.invoke(self.req), result)
        self.assertEqual(len(list((self.root / "runs").iterdir())), 1)

    def test_stdin(self):
        self.invoke(dict(self.req,argv=["sample","stdin"]))
        self.assertEqual(self.wait()["stdout"].strip(), self.req["text"])

    def test_stop(self):
        self.invoke(dict(self.req,argv=["sample","sleep"]))
        time.sleep(.4)
        self.invoke(dict(self.read, action="cancel"))
        self.assertEqual(self.wait()["state"], "CANCELLED")

    def test_policy(self):
        for args in [("x","a"*64),("w","b"*64)]:
            with self.assertRaises(ValueError):
                cli.invoke(self.root,*args,self.req)
        for change in [dict(argv=["cmd"]),dict(operation_id="../escape"),dict(cwd="somewhere")]:
            with self.assertRaises(ValueError):
                self.invoke(dict(self.req,**change))
        self.tool.write_text("changed")
        with self.assertRaisesRegex(ValueError,"BINDING_CHANGED"):
            self.invoke(self.req)
        self.assertEqual(self.invoke(self.read)["state"],"NOT_FOUND")

    def test_missing_evidence_and_revocation(self):
        self.invoke(self.req)
        self.wait()
        f=next((self.root / "runs").iterdir())/"receipt.json"
        f.unlink()
        self.assertEqual(self.invoke(self.req)["state"],"UNKNOWN")
        self.entries[0]["expires"]=1
        self.save()
        with self.assertRaisesRegex(ValueError,"EXPIRED"):
            self.invoke(dict(self.req,operation_id="test-002"))

