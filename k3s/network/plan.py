"""Pure K3s DNS reconciliation. Only trusted, complete, local snapshots are inputs."""
from dataclasses import dataclass
from ipaddress import ip_address
from math import isfinite


@dataclass(frozen=True, order=True)
class Flow:
    workload_uid: str
    source_uid: str
    source_node: str
    source_ip: str
    target_uid: str
    target_node: str
    target_ip: str
    protocol: str
    port: int = 53


@dataclass(frozen=True)
class Grant:
    cluster_uid: str
    workload_uid: str
    namespace: str
    account: str
    dns_uid: str
    dns_namespace: str
    dns_name: str


@dataclass(frozen=True)
class Plan:
    state: str
    expires_at: float
    desired: frozenset[Flow]

    def delta(self, host, actual, now):
        """Return remove, insert, renew. Actual is this grant's owned set only."""
        local = {f for f in self.desired if host in (f.source_node, f.target_node)
                 and now < self.expires_at}
        return actual - local, local - actual, actual & local


def require(condition):
    if not condition:
        raise ValueError("inconsistent snapshot")


def addresses(pod):
    result = set()
    for entry in pod["status"].get("podIPs", []):
        addr = ip_address(entry["ip"])
        require(not (addr.is_multicast or addr.is_loopback or addr.is_unspecified
                     or addr.is_link_local or getattr(addr, "ipv4_mapped", None)
                     or getattr(addr, "scope_id", None)))
        result.add(addr)
    return result


def ready(pod):
    status = pod["status"]
    return (not pod["metadata"].get("deletionTimestamp")
            and not pod["spec"].get("hostNetwork", False)
            and status.get("phase") == "Running"
            and bool(pod["spec"].get("nodeName"))
            and [c["status"] for c in status.get("conditions", [])
                 if c["type"] == "Ready"] == ["True"])


def reconcile(grant, snapshot, now, ttl=30):
    """Use receipt times from a trusted reader on this host's monotonic clock."""
    try:
        require(all(isinstance(v, str) and v.strip() for v in vars(grant).values()))
        require(snapshot["cluster_uid"] == grant.cluster_uid and snapshot["complete"] is True)
        stamp = snapshot["sampled_at"]
        require(all(type(v) in (int, float) and isfinite(v) for v in (now, stamp, ttl)))
        require(0 < ttl <= 60 and 0 <= now - stamp < ttl)
        flows = _flows(grant, snapshot)
        return Plan("READY" if flows else "EMPTY", stamp + ttl, frozenset(flows))
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return Plan("UNKNOWN", 0, frozenset())


def _flows(grant, snapshot):
    service = snapshot["service"]
    meta = service["metadata"]
    require((meta["uid"], meta["namespace"], meta["name"]) ==
            (grant.dns_uid, grant.dns_namespace, grant.dns_name))
    require(not meta.get("deletionTimestamp") and not service["spec"].get("publishNotReadyAddresses"))
    selector = service["spec"]["selector"]
    require(selector and isinstance(selector, dict))
    pods, owners = {}, {}
    for pod in snapshot["pods"]:
        uid = pod["metadata"]["uid"]
        require(isinstance(uid, str) and uid and uid not in pods)
        pods[uid] = pod
        if not pod["spec"].get("hostNetwork"):
            for addr in addresses(pod):
                require(owners.setdefault(addr, uid) == uid)

    # Trusted controller resolves the owner chain, including intermediate Jobs.
    sources = []
    for uid, workload in snapshot["bindings"].items():
        if workload != grant.workload_uid:
            continue
        pod = pods[uid]
        require(pod["metadata"]["namespace"] == grant.namespace and
                pod["spec"]["serviceAccountName"] == grant.account)
        if ready(pod):
            sources.extend((uid, pod["spec"]["nodeName"], addr) for addr in addresses(pod))

    allowed = {(p["name"], p["protocol"]) for p in service["spec"]["ports"]
               if p["port"] == 53 and p["protocol"] in ("UDP", "TCP")}
    flows, seen = set(), {}
    for item in snapshot["slices"]:
        m = item["metadata"]
        labels = m["labels"]
        require(m["namespace"] == grant.dns_namespace and not m.get("deletionTimestamp"))
        require(labels["kubernetes.io/service-name"] == grant.dns_name and
                labels["endpointslice.kubernetes.io/managed-by"] == "endpointslice-controller.k8s.io")
        require([(o["kind"], o["uid"]) for o in m["ownerReferences"]
                 if o.get("controller") is True] == [("Service", grant.dns_uid)])
        protocols = {p["protocol"] for p in item["ports"]
                     if p["port"] == 53 and (p["name"], p["protocol"]) in allowed}
        for ep in item["endpoints"]:
            cond = ep["conditions"]
            usable = (cond.get("ready") is True and cond.get("terminating", False) is False
                      and cond.get("serving", True) is True)
            for raw in ep["addresses"]:
                dest = ip_address(raw)
                require(item["addressType"] == "IPv" + str(dest.version))
                require(seen.setdefault(dest, usable) == usable)
                if not usable:
                    continue
                ref = ep["targetRef"]
                target = pods[ref["uid"]]
                tm = target["metadata"]
                require(ref["kind"] == "Pod" and ref["namespace"] == tm["namespace"] == grant.dns_namespace
                        and ref["name"] == tm["name"] and ready(target))
                require(all(tm["labels"].get(k) == v for k, v in selector.items()))
                require(ep["nodeName"] == target["spec"]["nodeName"] and owners[dest] == ref["uid"])
                for uid, node, source in sources:
                    if source.version == dest.version and uid != ref["uid"]:
                        for protocol in protocols:
                            flows.add(Flow(grant.workload_uid, uid, node, str(source),
                                           ref["uid"], ep["nodeName"], str(dest), protocol))
    return flows
