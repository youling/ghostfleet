import importlib.util
import json
import unittest
from pathlib import Path
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("verify_offline", Path(__file__).with_name("verify-offline.py"))
offline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(offline)


def lab_node(name):
    return {
        "metadata": {
            "name": name,
            "labels": {offline.HOSTNAME: name, offline.ELIGIBILITY: "trusted-ci"},
        },
        "spec": {},
        "status": {"conditions": [{"type": "Ready", "status": "True"}]},
    }


class OfflineJobTests(unittest.TestCase):
    def setUp(self):
        self.template = {
            "spec": {
                "containers": [{"name": "runner"}],
                "nodeSelector": {offline.ELIGIBILITY: "trusted-ci"},
                "affinity": {"podAntiAffinity": {}},
            },
        }

    def test_target_preserves_the_template_scheduling_constraints(self):
        for name in ("runner-lab-server", "runner-lab-agent"):
            with self.subTest(name=name):
                job = offline.make_job(self.template, name, "true", lab_node(name))
                pod = job["spec"]["template"]["spec"]
                self.assertEqual(pod["nodeSelector"], {offline.HOSTNAME: name, offline.ELIGIBILITY: "trusted-ci"})
                self.assertEqual(pod["affinity"], self.template["spec"]["affinity"])
                self.assertNotIn("nodeName", pod)
        self.assertNotIn(offline.HOSTNAME, self.template["spec"]["nodeSelector"])

    def test_target_refuses_to_replace_a_conflicting_hostname(self):
        self.template["spec"]["nodeSelector"][offline.HOSTNAME] = "runner-lab-server"
        with self.assertRaisesRegex(RuntimeError, "excludes the requested lab hostname"):
            offline.make_job(self.template, "check", "true", lab_node("runner-lab-agent"))

    def test_concurrent_cordon_is_preserved_and_failed_probe_job_is_removed(self):
        target, peer = (lab_node(name) for name in ("runner-lab-server", "runner-lab-agent"))

        def cordon_after_preflight(_template):
            target["spec"]["unschedulable"] = True
            peer["spec"]["unschedulable"] = True

        scale_set = {"spec": {"githubConfigSecret": "runner2-missing-fixture", "template": self.template}}
        with (
            patch.object(offline, "get", side_effect=[{"items": [target, peer]}, scale_set]),
            patch.object(offline, "verify_isolation", side_effect=cordon_after_preflight),
            patch.object(offline, "kube") as kube,
            patch.object(offline, "wait_terminal", side_effect=RuntimeError("unscheduled probe")),
            patch.object(offline, "pods", return_value=[]),
            self.assertRaisesRegex(RuntimeError, "unscheduled probe"),
        ):
            offline.main()
        self.assertTrue(target["spec"]["unschedulable"])
        self.assertTrue(peer["spec"]["unschedulable"])
        create, delete = kube.call_args_list
        self.assertEqual(create.args, ("create", "-f", "-"))
        job = json.loads(create.kwargs["stdin"])
        self.assertEqual(job["spec"]["template"]["spec"]["nodeSelector"][offline.HOSTNAME], "runner-lab-server")
        self.assertEqual(delete.args[:2], ("delete", "job/r2-offline-runner-lab-server"))
