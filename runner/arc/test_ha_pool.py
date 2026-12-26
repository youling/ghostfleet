import json
from pathlib import Path
import unittest

from ha_pool import site_options
from render_node_pools import BASE_POOL, pool_options


class IndependentPoolTests(unittest.TestCase):
    def setUp(self):
        example = Path(__file__).parents[1] / "examples" / "ha-pools.json"
        self.plan = json.loads(example.read_text(encoding="utf-8"))
        self.sites = self.plan["sites"]

    def test_each_site_can_render_alone_with_its_own_budget(self):
        for site in self.sites:
            with self.subTest(pool=site["pool"]):
                values = site_options(self.plan, site["pool"], site["cluster_uid"])
                self.assertEqual(values["runnerScaleSetName"], BASE_POOL)
                self.assertEqual(values["runnerGroup"], site["group"])
                self.assertEqual(values["githubConfigSecret"], site["secret"])
                self.assertEqual(values[r"template.spec.nodeSelector.kubernetes\.io/hostname"], site["node"])
                limits = values["template.spec.containers[0].resources"]["limits"]
                self.assertEqual(limits["memory"], f'{site["limits"]["memory_mib"]}Mi')
                self.assertEqual((values["minRunners"], values["maxRunners"]), (0, 1))

    def test_same_group_conflict(self):
        self.sites[1]["group"] = self.sites[0]["group"].lower()
        with self.assertRaisesRegex(ValueError, "different group"):
            site_options(self.plan, "ci-a")

    def test_wrong_context_or_missing_uid(self):
        for uid in ("", self.sites[1]["cluster_uid"]):
            with self.assertRaisesRegex(ValueError, "target cluster"):
                site_options(self.plan, "ci-a", uid)

    def test_aliases_of_one_cluster_are_rejected(self):
        self.sites[1]["cluster_uid"] = self.sites[0]["cluster_uid"]
        with self.assertRaisesRegex(ValueError, "distinct"):
            site_options(self.plan, "ci-a")

    def test_repository_route_uses_distinct_names_with_a_common_label(self):
        self.plan["scope"] = "example-owner/example-ci"
        for site in self.sites:
            del site["group"]
        with self.assertRaisesRegex(ValueError, "organization"):
            site_options(self.plan, "ci-a")
        self.plan["routing"] = "shared-label"
        for site in self.sites:
            values = site_options(self.plan, site["pool"])
            self.assertEqual(values["runnerScaleSetName"], site["pool"])
            self.assertEqual(values["scaleSetLabels"], [BASE_POOL])
            self.assertNotIn("runnerGroup", values)

    def test_tiers_require_all_three_dimensions(self):
        build = self.sites[1]["limits"].copy()
        self.plan["tiers"] = {"build": build, "light": self.sites[0]["limits"]}
        for routing in ("shared-name", "shared-label"):
            self.plan["routing"] = routing
            common = [BASE_POOL] if routing == "shared-label" else []
            self.assertEqual(site_options(self.plan, "ci-b")["scaleSetLabels"], common + ["build", "light"])
            for field in build:
                self.sites[2]["limits"] = build.copy()
                self.sites[2]["limits"][field] -= 1
                self.assertEqual(site_options(self.plan, "ci-c")["scaleSetLabels"], common + ["light"])

    def test_reject_malformed_or_colliding_tiers(self):
        for name, floor in (("ci-a", self.sites[0]["limits"]), (BASE_POOL, self.sites[1]["limits"]),
                            ("build", {}), ("build", dict(self.sites[0]["limits"], memory_mib=True))):
            self.plan["tiers"] = {name: floor}
            with self.assertRaises(ValueError):
                site_options(self.plan, "ci-b")

    def test_secret_reference_cannot_inject_helm_settings(self):
        self.sites[0]["secret"] = "app\nmaxRunners=10"
        with self.assertRaises(ValueError):
            site_options(self.plan, "ci-a")

    def test_ordinary_profiles_still_reserve_the_base_route(self):
        site = self.sites[0]
        profile = {k: site[k] for k in ("node", "pool", "requests", "limits")}
        with self.assertRaises(ValueError):
            pool_options([dict(profile, labels=[BASE_POOL])])
