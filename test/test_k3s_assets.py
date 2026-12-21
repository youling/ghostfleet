"""Synthetic release metadata only. No network or production files."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import k3s_assets as k
sys.path.pop(0)


class AssetTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.a, self.b = (Path(root.name) / name for name in ("local", "near"))
        self.a.mkdir()
        self.b.mkdir()
        self.version = "v1.2.3+k3s4"
        self.assets = []
        self.release = dict(tag_name=self.version, draft=False, prerelease=False, assets=self.assets)
        for name in k.ASSETS:
            data = name.encode()
            self.assets.append(dict(name=name, digest="sha256:" + hashlib.sha256(data).hexdigest(),
                                    size=len(data), state="uploaded"))
            (self.b / name).write_bytes(data)

    def check(self):
        return k.plan(self.release, self.version, [self.a, self.b])

    def test_split_and_rerun(self):
        name = k.ASSETS[0]
        (self.a / name).write_bytes(name.encode())
        result = self.check()
        self.assertTrue(result["complete"])
        self.assertEqual([a["selected"] for a in result["assets"]], [0, 1])
        self.assertEqual(result, self.check())
        self.assertEqual(result["assets"][0]["checks"], ["match"])
        self.assertFalse((self.a / k.ASSETS[1]).exists())

    def test_bad_cache_and_truncated_upstream_copy(self):
        (self.a / "k3s").write_bytes(b"bad")
        self.assertEqual(self.check()["assets"][0]["checks"], ["invalid", "match"])
        (self.b / "k3s").write_bytes(b"k")
        self.assertFalse(self.check()["complete"])
        self.assertIsNone(self.check()["assets"][0]["selected"])

    def test_same_file_under_wrong_name_or_link_is_not_accepted(self):
        (self.b / "k3s").rename(self.b / "k3s-arm64")
        try:
            (self.a / "k3s").symlink_to(self.b / "k3s-arm64")
        except OSError:
            self.skipTest("symlinks unavailable")
        self.assertFalse(self.check()["complete"])

    def test_ambiguous_or_unapproved_release_fails_before_read(self):
        for change in (dict(tag_name="latest"), dict(draft=True), dict(prerelease=True),
                       dict(assets=self.assets[:1]), dict(assets=self.assets + self.assets[:1]),
                       dict(assets=[dict(self.assets[0], digest=None), self.assets[1]])):
            with patch.dict(self.release, change), patch.object(k, "probe") as probe:
                with self.assertRaises((ValueError, TypeError)):
                    self.check()
                probe.assert_not_called()

    def test_cli_cache_only_and_no_path_disclosure(self):
        for folder, platform, code in ((self.b, "linux/amd64", 0), (self.a, "linux/amd64", 3),
                                       (self.b, "linux/arm64", 2)):
            result = subprocess.run([sys.executable, "-I", "-B", str(SCRIPTS / "k3s_assets.py"),
                                     "--version", self.version, "--platform", platform,
                                     "--cache", str(folder)], input=json.dumps(self.release),
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, code)
            self.assertNotIn(str(folder), result.stdout + result.stderr)
            if code != 2:
                self.assertEqual(json.loads(result.stdout)["complete"], code == 0)
