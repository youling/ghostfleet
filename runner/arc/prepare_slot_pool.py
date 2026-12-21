"""Prepare a resourceVersion-bound JSON patch for a drained Runner scale set."""

from copy import deepcopy
import argparse
import json
from pathlib import Path
import sys

from render_node_pools import NODE_SLOT


LEGACY_RULE = {
    "labelSelector": {"matchLabels": {"ghostfleet.youling.github.io/runner-class": "trusted-ci"}},
    "topologyKey": "kubernetes.io/hostname",
}
TEMPLATE = "/spec/template/spec"
RULES = "requiredDuringSchedulingIgnoredDuringExecution"


def prepare(pool, workloads):
    spec = pool["spec"]
    metadata = pool["metadata"]
    template = spec["template"]
    if (pool["kind"] != "AutoscalingRunnerSet" or pool["apiVersion"] != "actions.github.com/v1alpha1"
            or metadata["namespace"] != "ghostfleet-runners"
            or template["metadata"]["labels"].get("ghostfleet.youling.github.io/runner-class") != "trusted-ci"):
        raise ValueError("Expected a trusted GhostFleet Runner scale set")
    if spec.get("minRunners", 0) != 0 or spec.get("maxRunners") != 0:
        raise ValueError("Pause and drain this scale set before changing its scheduling policy")
    if (workloads["apiVersion"] != "v1" or workloads["kind"] not in {"List", "PodList"}
            or workloads["items"] != []):
        raise ValueError("Expected an empty Runner namespace Pod inventory after all pools drain")

    pod = template["spec"]
    if pod.get("initContainers") or len(pod["containers"]) != 1 or pod["containers"][0]["name"] != "runner":
        raise ValueError("Verify the workload budget for this nonstandard Runner Pod")
    resources = deepcopy(pod["containers"][0]["resources"])
    affinity = pod.get("affinity") or {}
    anti_affinity = affinity.get("podAntiAffinity") or {}
    existing_rules = anti_affinity.get(RULES, [])
    limits = resources["limits"]
    if not (limits.get("memory") and limits.get("ephemeral-storage")):
        raise ValueError("Both memory and ephemeral-storage limits must be declared")
    slot_values = tuple(resources.get(kind, {}).get(NODE_SLOT) for kind in ("limits", "requests"))
    if slot_values == ("1", "1") and LEGACY_RULE not in existing_rules:
        return []
    if slot_values != (None, None) or existing_rules.count(LEGACY_RULE) != 1:
        raise ValueError("Slot request or legacy affinity rule differs from the expected template")
    for kind in ("limits", "requests"):
        resources.setdefault(kind, {})[NODE_SLOT] = "1"

    return [
        {"op": "test", "path": "/metadata/resourceVersion", "value": metadata["resourceVersion"]},
        {"op": "replace", "path": f"{TEMPLATE}/containers/0/resources", "value": resources},
        {"op": "remove", "path": (f"{TEMPLATE}/affinity/podAntiAffinity/"
                                   f"{RULES}/{existing_rules.index(LEGACY_RULE)}")},
    ]


def rollback(pool, workloads, before):
    for key in ("name", "namespace", "uid"):
        if pool["metadata"][key] != before["metadata"][key]:
            raise ValueError("Rollback snapshot belongs to a different Runner scale set")
    forward = prepare(before, workloads)
    if not forward:
        raise ValueError("Rollback snapshot must contain the old scheduling policy")
    current = prepare(pool, workloads)
    old_pod = before["spec"]["template"]["spec"]
    pod = pool["spec"]["template"]["spec"]
    old_resources = old_pod["containers"][0]["resources"]
    old_rules = old_pod["affinity"]["podAntiAffinity"][RULES]
    resources = pod["containers"][0]["resources"]
    affinity = deepcopy(pod.get("affinity") or {})
    anti = affinity.get("podAntiAffinity") or {}
    rules = anti.get(RULES, [])
    if current and resources == old_resources and rules == old_rules:
        return []
    if current or resources != forward[1]["value"] or rules != [rule for rule in old_rules if rule != LEGACY_RULE]:
        raise ValueError("Runner resource budget or affinity changed since cutover")
    anti[RULES] = old_rules
    affinity["podAntiAffinity"] = anti
    return [
        {"op": "test", "path": "/metadata/resourceVersion", "value": pool["metadata"]["resourceVersion"]},
        {"op": "replace", "path": f"{TEMPLATE}/containers/0/resources", "value": old_resources},
        {"op": "add", "path": f"{TEMPLATE}/affinity", "value": affinity},
    ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workload-pods", type=Path, required=True,
                        help="fresh JSON from kubectl get pods -n ghostfleet-runners -o json")
    parser.add_argument("--rollback-from", type=Path, help="exact drained pool snapshot taken before cutover")
    args = parser.parse_args()
    try:
        pool = json.load(sys.stdin)
        workloads = json.loads(args.workload_pods.read_text(encoding="utf-8"))
        if args.rollback_from is None:
            patch = prepare(pool, workloads)
        else:
            before = json.loads(args.rollback_from.read_text(encoding="utf-8"))
            patch = rollback(pool, workloads, before)
        print(json.dumps(patch, indent=2))
    except (OSError, TypeError, KeyError, ValueError) as exc:
        sys.exit(str(exc))
