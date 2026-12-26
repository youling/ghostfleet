import unittest
from copy import deepcopy
from dataclasses import replace
from plan import Grant, reconcile


def pod(uid, ns, node, ip):
    return dict(metadata=dict(uid=uid, name=uid, namespace=ns, labels={"app": uid}),
                spec=dict(serviceAccountName="client", nodeName=node),
                status=dict(phase="Running", podIPs=[dict(ip=ip)],
                            conditions=[dict(type="Ready", status="True")]))


def fixture():
    ports = [dict(name=p.lower(), protocol=p, port=53) for p in ("TCP", "UDP")]
    service = dict(metadata=dict(uid="service", namespace="system", name="dns"),
                   spec=dict(selector={"app": "resolver"}, ports=ports))
    endpoint = dict(addresses=["192.0.2.53"], nodeName="b", conditions=dict(ready=True),
                    targetRef=dict(kind="Pod", name="resolver", uid="resolver", namespace="system"))
    labels = {"kubernetes.io/service-name": "dns",
              "endpointslice.kubernetes.io/managed-by": "endpointslice-controller.k8s.io"}
    owner = dict(controller=True, kind="Service", uid="service")
    item = dict(metadata=dict(namespace="system", labels=labels, ownerReferences=[owner]),
                addressType="IPv4", ports=deepcopy(ports), endpoints=[endpoint])
    return dict(cluster_uid="cluster", sampled_at=100, complete=True,
                bindings={"a1": "worker", "a2": "batch"}, service=service, slices=[item],
                pods=[pod("a1", "apps", "a", "192.0.2.1"), pod("a2", "apps", "a", "192.0.2.2"),
                      pod("resolver", "system", "b", "192.0.2.53")])


class TestDNS(unittest.TestCase):
    def setUp(self):
        self.grant = Grant("cluster", "worker", "apps", "client", "service", "system", "dns")
        self.s = fixture()
        self.initial = reconcile(self.grant, self.s, 101)
        self.assertEqual(len(self.initial.desired), 2)

    def test_hosts_and_idempotency(self):
        flows = self.initial.desired
        self.assertEqual({(f.protocol, f.port) for f in flows}, {("TCP", 53), ("UDP", 53)})
        for host in ("a", "b"):
            self.assertEqual(self.initial.delta(host, set(), 102), (set(), flows, set()))
            self.assertEqual(self.initial.delta(host, flows, 102), (set(), set(), flows))
        self.assertEqual(self.initial.delta("c", set(), 102), (set(), set(), set()))

    def test_separate_consumers(self):
        other = reconcile(replace(self.grant, workload_uid="batch"), self.s, 101)
        self.assertEqual({f.source_uid for f in other.desired}, {"a2"})
        self.assertEqual({f.source_uid for f in self.initial.desired}, {"a1"})

    def test_reused_source_address(self):
        self.s["pods"][0]["metadata"]["uid"] = "replacement"
        self.s["bindings"].pop("a1")
        self.assertEqual(reconcile(self.grant, self.s, 101).state, "EMPTY")

    def test_slice_movement(self):
        self.s["slices"][0]["endpoints"][0].update(nodeName="c", addresses=["192.0.2.54"])
        self.s["pods"][2]["spec"]["nodeName"] = "c"
        self.s["pods"][2]["status"]["podIPs"][0]["ip"] = "192.0.2.54"
        plan = reconcile(self.grant, self.s, 101)
        self.assertEqual(plan.delta("b", self.initial.desired, 101)[0], self.initial.desired)
        self.assertEqual(len(plan.delta("c", set(), 101)[1]), 2)

    def test_duplicate_and_conflict(self):
        self.s["slices"].append(deepcopy(self.s["slices"][0]))
        self.assertEqual(reconcile(self.grant, self.s, 101), self.initial)
        self.s["slices"][1]["endpoints"][0]["conditions"]["ready"] = False
        self.assertEqual(reconcile(self.grant, self.s, 101).state, "UNKNOWN")

    def test_more_than_one_slice(self):
        second = deepcopy(self.s["slices"][0])
        second["ports"] = [self.s["slices"][0]["ports"].pop()]
        self.s["slices"].append(second)
        self.assertEqual(reconcile(self.grant, self.s, 101), self.initial)

    def test_expiry_without_refresh(self):
        plan = reconcile(self.grant, self.s, 129)
        self.assertEqual(plan.expires_at, 130)
        self.assertEqual(plan.delta("a", plan.desired, 130), (plan.desired, set(), set()))
        for t in (99, 130, float("nan")):
            self.assertEqual(reconcile(self.grant, self.s, t).state, "UNKNOWN")

    def test_unknown_withdraws(self):
        for change in (dict(complete=False), dict(cluster_uid="other"), dict(bindings=None)):
            plan = reconcile(self.grant, {**self.s, **change}, 102)
            self.assertEqual(plan.state, "UNKNOWN")
            self.assertEqual(plan.delta("a", self.initial.desired, 102)[0], self.initial.desired)

    def test_wrong_owner_or_ambiguous_ip(self):
        self.s["slices"][0]["metadata"]["ownerReferences"][0]["uid"] = "old"
        self.assertEqual(reconcile(self.grant, self.s, 101).state, "UNKNOWN")
        self.s = fixture()
        self.s["pods"][1]["status"]["podIPs"] = self.s["pods"][0]["status"]["podIPs"]
        self.assertEqual(reconcile(self.grant, self.s, 101).state, "UNKNOWN")

    def test_unready_or_terminating(self):
        for change in (dict(ready=None), dict(terminating=True), dict(serving=False)):
            s = fixture()
            s["slices"][0]["endpoints"][0]["conditions"].update(change)
            self.assertEqual(reconcile(self.grant, s, 101).state, "EMPTY")

    def test_source_requires_pod_network_and_account(self):
        for change in (dict(hostNetwork=True), dict(serviceAccountName="other")):
            s = fixture()
            s["pods"][0]["spec"].update(change)
            self.assertFalse(reconcile(self.grant, s, 101).desired)
