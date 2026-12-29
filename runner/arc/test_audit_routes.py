import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("routes", Path(__file__).with_name("audit_routes.py"))
routes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(routes)


def record(n, visibility="private"):
    return dict(id=n, full_name=f"example/project{n}", default_branch="main",
                owner={"login": "example"}, visibility=visibility)


class AuditTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("yaml"), "Requires PyYAML")
    def test_mixed(self):
        jobs = routes.classify("""jobs:
  tests: {runs-on: private-ci}
  build: {runs-on: ubuntu-24.04}
  native: {runs-on: windows-latest}
  matrix: {runs-on: '${{ matrix.os }}'}
  other: {runs-on: [self-hosted, other]}
  package: {uses: ./.github/workflows/package.yml}
""", "private-ci")
        self.assertEqual(list(jobs.values()), ["own", "hosted", "hosted", "review", "review", "reusable"])
        self.assertEqual(routes.status([{"workflows": {"ci.yml": jobs}}]), 1)

    def test_new_private_and_public(self):
        with patch.object(routes, "api", return_value=[record(1), record(2,"public"), record(3)]), \
             patch.object(routes, "inventory", side_effect=lambda r, pool: dict(
                 repo=r["full_name"], pool=pool, workflows={})):
            rows = routes.inspect_scope("example", False, "pool-{id}")
        self.assertEqual([r["pool"] for r in rows], ["pool-1", "pool-3"])
        self.assertEqual(routes.status(rows), 0)

    def test_wrong_owner(self):
        with patch.object(routes, "api", return_value={"login": "other"}):
            with self.assertRaises(ValueError):
                routes.inspect_scope("example", True, "pool-{id}")

    def test_missing_directory_is_not_api_failure(self):
        commit = dict(sha="abc", commit={"tree": {"sha": "def"}})
        with patch.object(routes, "api", side_effect=[commit, {"tree": [], "truncated": False}]):
            self.assertEqual(routes.inventory(record(1), "ci")["workflows"], {})
        for error in (RuntimeError("private diagnostic"), {"truncated": True}):
            with patch.object(routes, "api", side_effect=[commit, error]):
                row = routes.read_one((record(1), "ci"))
                self.assertEqual(routes.status([row]), 2)
                self.assertNotIn("private diagnostic", str(row))
        self.assertEqual(routes.status([]), 2)
