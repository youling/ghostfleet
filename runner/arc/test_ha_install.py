"""Exercise the installer with a real locked chart and isolated command doubles."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ARC = Path(__file__).resolve().parent
CHARTS = os.environ.get("ARC_TEST_CHARTS")


@unittest.skipUnless(CHARTS, "Set ARC_TEST_CHARTS to the locked chart directory")
class InstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = json.loads((ARC.parent / "examples/ha-pools.json").read_text())
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("HELM_KUBE")}
        self.env.update(REAL_HELM=shutil.which("helm"), PATH=f"{self.root}:{os.environ['PATH']}",
                        KUBECONFIG=str(self.root / "original"),
                        TARGET_UID=self.plan["sites"][0]["cluster_uid"])
        (self.root / "original").write_text("cluster-a")
        for name in ("helm", "kubectl"):
            tool = self.root / name
            tool.write_text("""#!/bin/bash
set -eu
if [[ $1 == template ]]; then exec "$REAL_HELM" "$@"; fi
if [[ $3 == config ]]; then
    cat "$KUBECONFIG"
    echo cluster-b > "$KUBECONFIG"
    exit
fi
[[ $1 == --kubeconfig && $2 == "$KUBECONFIG" && $4 == example-context ]]
[[ $(cat "$2") == cluster-a && $(stat -c %a "$2") == 600 ]]
if [[ $5 == get ]]; then echo "$TARGET_UID"; fi
if [[ $5 == apply || $5 == upgrade ]]; then echo "$5" >> writes; fi
""")
            tool.chmod(0o700)

    def install(self, **env):
        plan = self.root / "plan.json"
        plan.write_text(json.dumps(self.plan))
        return subprocess.run(["bash", ARC / "runner2.sh", "install-ha", Path(CHARTS).resolve(),
                               plan, "ci-a", "example-context", "egress", "control-egress"],
                              cwd=self.root, env={**self.env, **env}, text=True, capture_output=True)

    def test_uses_snapshot_after_source_changes(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "original").read_text().strip(), "cluster-b")
        self.assertEqual((self.root / "writes").read_text().splitlines(), ["apply", "upgrade", "upgrade"])

    def test_tier_labels_round_trip_through_chart(self):
        self.plan["tiers"] = {"light": self.plan["sites"][0]["limits"],
                              "build": self.plan["sites"][1]["limits"]}
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_wrong_target_and_overrides_never_write(self):
        for env in ({"HELM_KUBEAPISERVER": "other"}, {"HELM_KUBETOKEN": "dummy"},
                    {"HELM_KUBEINSECURE_SKIP_TLS_VERIFY": "true"}, {"TARGET_UID": "other"}):
            with self.subTest(env=env):
                self.assertNotEqual(self.install(**env).returncode, 0)
                self.assertFalse((self.root / "writes").exists())

    def test_rendered_type_changes_never_write(self):
        for field, value in (("route", "123"), ("secret", "123"), ("group", "true"),
                             ("route", "1e3"), ("secret", "1e3"), ("group", "1e3"),
                             ("group", "Y"), ("node", "0o10")):
            with self.subTest(field=field):
                (self.root / "original").write_text("cluster-a")
                container = self.plan if field == "route" else self.plan["sites"][0]
                original = container[field]
                container[field] = value
                result = self.install()
                container[field] = original
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Invalid ARC manifest", result.stderr)
                self.assertFalse((self.root / "writes").exists())
