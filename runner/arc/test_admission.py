import unittest
from pathlib import Path

from admission import plan


class Admission(unittest.TestCase):
    def setUp(self):
        target = dict(uid="id", namespace="jobs", name="small")
        self.pool = dict(kind="AutoscalingRunnerSet", metadata=dict(target, resourceVersion="8"),
                         spec=dict(minRunners=0, maxRunners=0))
        self.grant = dict(target=target, epoch="a", intent="run", limit=2)
        self.obs = dict(target=target, epoch="a", resourceVersion="8", clock_ok=True,
                        credential_ok=True, credential_until=180, health_until=120,
                        binding_ok=True, api_ready=True, controller_ready=True,
                        listener_ready=True, cause="approved_start", drained=True)

    def decide(self, **changes):
        return plan(self.pool, self.grant, dict(self.obs, **changes), 100)

    def test_start_and_idempotence(self):
        result = self.decide()
        self.assertEqual(result["desired"], 2)
        self.assertEqual([op["value"] for op in result["patch"]], ["id", "8", 0, 2])
        self.assertEqual(result["patch"][-1]["path"], "/spec/maxRunners")
        self.pool["spec"]["maxRunners"] = 2
        self.assertEqual(self.decide(drained=False)["patch"], [])

    def test_no_proxy_dependency(self):
        self.assertEqual(self.decide(), self.decide(proxy_ready=False, relay_until=0))

    def test_manual_stop_overrides_recovery(self):
        for intent in ("pause", "maintenance", None):
            self.grant["intent"] = intent
            self.pool["spec"]["maxRunners"] = 2
            self.assertEqual(self.decide(drained=False)["patch"][-1]["value"], 0)
            self.pool["spec"]["maxRunners"] = 0
            self.assertEqual(self.decide(cause="health_fault")["reason"], "operator_hold")

    def test_invalid_or_missing_proof_stops_active_pool(self):
        self.pool["spec"]["maxRunners"] = 2
        for field in ("clock_ok", "credential_ok", "api_ready", "controller_ready",
                      "listener_ready", "binding_ok", "credential_until", "health_until"):
            for value in (None, False, 100, "true"):
                with self.subTest(field=field, value=value):
                    self.assertEqual(self.decide(**{field: value})["desired"], 0)

    def test_fault_recovery_requires_same_generation_and_drain(self):
        self.assertEqual(self.decide(cause="health_fault")["desired"], 2)
        for invalid in (dict(epoch="old"), dict(drained=False), dict(cause=None),
                        dict(cause="operator"), dict(credential_ok=False)):
            self.assertEqual(self.decide(**dict({"cause": "health_fault"}, **invalid))["patch"], [])

    def test_wrong_pool_and_stale_read(self):
        for changes in (dict(target={}), dict(resourceVersion="7")):
            with self.assertRaises(ValueError):
                self.decide(**changes)

    def test_over_limit_dominates_transient_failures(self):
        self.pool["spec"]["maxRunners"] = 3
        for failure in (dict(listener_ready=False), dict(api_ready=False),
                        dict(controller_ready=False), dict(health_until=100),
                        dict(health_until=99, listener_ready=False)):
            with self.subTest(failure=failure):
                decision = self.decide(**failure)
                self.assertEqual(decision["reason"], "capacity_drift")
                self.assertEqual(decision["patch"][-1]["value"], 0)
        self.grant["intent"] = "maintenance"
        self.assertEqual(self.decide(listener_ready=False)["reason"], "operator_hold")

    def test_boundaries(self):
        self.pool["spec"]["maxRunners"] = 1
        self.assertEqual(self.decide()["desired"], 1)
        self.pool["spec"]["maxRunners"] = 3
        self.assertEqual(self.decide()["desired"], 0)
        self.pool["spec"]["minRunners"] = 1
        with self.assertRaises(ValueError):
            self.decide()

    def test_template(self):
        arc = Path(__file__).parent
        contents = (arc / "isolation.yaml").read_text(encoding="utf8")
        self.assertNotIn("NetworkPolicy", contents)
        self.assertIn("automountServiceAccountToken: false", contents)
        self.assertIn("enforce: restricted", contents)
        self.assertIn("maxRunners: 0", (arc / "scale-set.yaml").read_text(encoding="utf8"))
