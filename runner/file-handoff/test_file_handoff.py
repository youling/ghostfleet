import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from zipfile import ZIP_DEFLATED, ZipFile

from file_handoff import input_archive, make_bundle, receive


class HandoffTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bundle = self.root / "bundle.zip"
        self.task = "fixture/scope#1@verify:A"
        self.job = self.root / "job"
        self.job.mkdir()
        self.files = [self.root / "manifest.json", self.root / "events.jsonl"]
        self.files[0].write_bytes(b'{"input":"portable"}\n')
        self.files[1].write_bytes(b'\x00{"event":1}\n\xff')
        self.issued = make_bundle(self.bundle, self.files, self.task, "input", 600, now=1000)

    def test_bytes_round_trip_through_exactly_one_artifact_member(self):
        transport = self.root / "provider.zip"
        with ZipFile(transport, "w", compression=ZIP_DEFLATED) as archive:
            archive.write(self.bundle, "bundle.zip")
        outer = self.root / "transport"
        outer.mkdir()
        staged = input_archive(SimpleNamespace(bundle=None, inline=False, artifact=transport), outer)
        receipt = receive(staged, self.issued["sha256"], self.task, "input", self.job, now=1001)
        for source in self.files:
            self.assertEqual((Path(receipt["path"]) / source.name).read_bytes(), source.read_bytes())

    def test_expiry_digest_task_and_direction_fail_before_writing(self):
        for digest, task, direction, now, error in (
            (self.issued["sha256"], self.task, "input", 1600, "expired"),
            ("0" * 64, self.task, "input", 1001, "SHA-256"),
            (self.issued["sha256"], "another-task", "input", 1001, "does not match"),
            (self.issued["sha256"], self.task, "output", 1001, "does not match"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                receive(self.bundle, digest, task, direction, self.job, now=now)
            self.assertEqual(list(self.job.iterdir()), [])

    def test_manifest_cannot_reference_an_outside_path(self):
        payload = b"x"
        malicious = self.root / "malicious.zip"
        manifest = {"schema": "runner-file-handoff/v1", "task": self.task, "direction": "input",
                    "created": 1000, "expires": 1600, "files": [
                        {"name": "../escape", "bytes": 1, "sha256": hashlib.sha256(payload).hexdigest()},
                    ]}
        with ZipFile(malicious, "w") as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
            archive.writestr("files/../escape", payload)
        checksum = hashlib.sha256(malicious.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, "portable file name"):
            receive(malicious, checksum, self.task, "input", self.job, now=1001)
        self.assertEqual(list(self.job.iterdir()), [])

    def test_per_file_integrity_failure_cleans_private_scratch(self):
        changed = self.root / "changed.zip"
        with ZipFile(self.bundle, "r") as original, ZipFile(changed, "w") as archive:
            for name in original.namelist():
                content = original.read(name)
                if name == "files/events.jsonl":
                    content = b"x" + content[1:]
                archive.writestr(name, content)
        with self.assertRaisesRegex(ValueError, "Unpacked file digest"):
            receive(changed, hashlib.sha256(changed.read_bytes()).hexdigest(), self.task, "input", self.job, now=1001)
        self.assertEqual(list(self.job.iterdir()), [])

    def test_provider_archive_cannot_inject_extra_files(self):
        transport = self.root / "malicious-provider.zip"
        with ZipFile(transport, "w") as archive:
            archive.write(self.bundle, "bundle.zip")
            archive.writestr("../escape", b"x")
        with self.assertRaisesRegex(ValueError, "Archive directory"):
            input_archive(SimpleNamespace(bundle=None, inline=False, artifact=transport), self.job)
        self.assertEqual(list(self.job.iterdir()), [])

    def test_pack_refuses_existing_target_and_duplicate_case(self):
        with self.assertRaises(FileExistsError):
            make_bundle(self.bundle, self.files, self.task, "input", 600, now=1000)
        self.assertEqual(hashlib.sha256(self.bundle.read_bytes()).hexdigest(), self.issued["sha256"])
        other = self.root / "other"
        other.mkdir()
        alias = other / "EVENTS.JSONL"
        alias.write_bytes(b"ambiguity")
        with self.assertRaisesRegex(ValueError, "Duplicate portable"):
            make_bundle(self.root / "duplicate.zip", [self.files[1], alias], self.task, "input", 600, now=1000)


if __name__ == "__main__":
    unittest.main()
