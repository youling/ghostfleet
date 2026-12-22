"""Only temporary synthetic signing material. No production publication or host writes."""
import hashlib
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import urllib.error

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
spec = importlib.util.spec_from_file_location("release", SCRIPTS / "release_presence.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class Publication(unittest.TestCase):
    def test_reject_non_origin_before_fetch(self):
        with patch.object(release, "download", side_effect=AssertionError("unexpected download")):
            for value in ("http://node.example.invalid", "https://node.example.invalid/path",
                          "https://node.example.invalid?query", "https://node.example.invalid:0"):
                with self.assertRaisesRegex(release.ReleaseError, "INVALID_ORIGIN"):
                    release.readback(SimpleNamespace(origin=value))

    def test_get_errors_identify_the_exact_download(self):
        for name, part in [("stable.txt", "INDEX"), ("stable.txt.sig", "SIGNATURE"), ("a.py", "ARTIFACT")]:
            error = urllib.error.HTTPError("https://node.example.invalid", 404, "private", {}, None)
            with patch.object(release.urllib.request.OpenerDirector, "open", side_effect=error) as get:
                with self.assertRaisesRegex(release.ReleaseError, f"^{part}_HTTP_404$"):
                    release.download("https://node.example.invalid", name, 16)
            self.assertEqual(get.call_args.args[0].header_items(), [("User-agent", "GhostFleet-Reporter/1")])

    @unittest.skipUnless(all(Path("/usr/bin", n).exists() for n in ("gpg", "gpgv", "gpgconf")), "requires gpg")
    def test_exact_renewal_and_independent_readback(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        home = root / "home"
        home.mkdir(mode=0o700)
        env = dict(PATH="/usr/bin:/bin", GNUPGHOME=str(home), LC_ALL="C")
        self.addCleanup(subprocess.run, ["/usr/bin/gpgconf", "--kill", "gpg-agent"], env=env, capture_output=True)

        def gpg(*argv):
            return subprocess.run(["/usr/bin/gpg", "--batch", *argv], check=True, capture_output=True,
                                  env=env, timeout=20).stdout
        gpg("--pinentry-mode", "loopback", "--passphrase", "", "--quick-gen-key",
            "Fixture <release@example.invalid>", "ed25519", "sign", "1d")
        signer = next(l.split(":")[9] for l in gpg("--with-colons", "--list-keys").decode().splitlines()
                      if l.startswith("fpr:"))
        keyring = root / "public.gpg"
        keyring.write_bytes(gpg("--export"))
        source = root / "heartbeat.py"
        source.write_bytes(b"VERSION = '1.2.3'\r\n")
        program = source.read_bytes().replace(b"\r\n", b"\n")
        args = SimpleNamespace(source=source, signer=signer, keyring=keyring,
                               keyring_sha256=release.sha(keyring.read_bytes()), version="1.2.3",
                               sha256=hashlib.sha256(program).hexdigest(), directory=root / "one",
                               origin="https://node.example.invalid")
        now = int(time.time())
        with patch.dict(os.environ, env, clear=True), patch.object(release.time, "time", return_value=now):
            first = release.renew(args)
            self.assertEqual(first["expires_at"], now+86400)
            with self.assertRaisesRegex(release.ReleaseError, "NEW_DIRECTORY_REQUIRED"):
                release.renew(args)
            old = (args.directory / "stable.txt").read_bytes()
            args.directory = root / "two"
            with patch.object(release.time, "time", return_value=now+1):
                second = release.renew(args)
        self.assertNotEqual(first["index_sha256"], second["index_sha256"])
        raw = (args.directory / "stable.txt").read_bytes()
        sig = (args.directory / "stable.txt.sig").read_bytes()

        def fetch(data=raw, signature=sig, payload=program, moment=now+2):
            with patch.object(release, "download", side_effect=[data, signature, payload]), \
                    patch.object(release.time, "time", return_value=moment):
                return release.readback(args)
        self.assertEqual(fetch()["status"], "PUBLISHED_NODE_NOT_CHECKED")
        for key, change, code in [
                ("data",old,"PUBLISHED_PAIR_MISMATCH"), ("signature",b"invalid","PUBLISHED_PAIR_MISMATCH"),
                ("payload",b"wrong","ARTIFACT_MISMATCH"), ("moment",now,"INDEX_OUTSIDE_WINDOW"),
                ("moment",now+86401,"INDEX_OUTSIDE_WINDOW")]:
            with self.assertRaisesRegex(release.ReleaseError, code):
                fetch(**{key:change})
        with self.assertRaisesRegex(release.ReleaseError, "INVALID_SIGNATURE_OR_SIGNER"):
            release.check_bundle(raw, sig, args.version, args.sha256, keyring, args.keyring_sha256,
                                 "0"*40, now+2)
        args.directory = root / "three"
        with patch.object(release.subprocess, "run", side_effect=AssertionError("unexpected signing")):
            with patch.object(args, "keyring_sha256", "0"*64), self.assertRaisesRegex(release.ReleaseError, "KEYRING_PIN"):
                release.renew(args)
            source.write_bytes(b"VERSION = '1.2.4'\n")
            with self.assertRaisesRegex(release.ReleaseError, "UNAPPROVED_SOURCE"):
                release.renew(args)
        self.assertFalse(args.directory.exists())
