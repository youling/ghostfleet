"""Select one independent ARC installation from a common, offline site plan."""

import argparse
import json
from pathlib import Path
from uuid import UUID

from render_node_pools import GITHUB_ORIGIN, GITHUB_SCOPE, NODE_NAME, RESOURCES, RUNNER_GROUP, pool_options


def capability_labels(plan, sites, selected):
    tiers = plan.get("tiers", {})
    if not isinstance(tiers, dict):
        raise ValueError("Expected a mapping of labels to resource floors")
    reserved = {plan["route"], *(site["pool"] for site in sites)}
    labels = []
    for label, floor in tiers.items():
        if not isinstance(label, str) or not NODE_NAME.fullmatch(label) or label in reserved:
            raise ValueError("Invalid or reserved tier label")
        if (not isinstance(floor, dict) or set(floor) != set(RESOURCES)
                or any(type(v) is not int or v <= 0 for v in floor.values())):
            raise ValueError("Expected positive CPU, memory and storage floors")
        if all(selected["limits"][key] >= minimum for key, minimum in floor.items()):
            labels.append(label)
    return labels


def site_options(plan, pool, cluster_uid=None):
    if not isinstance(plan, dict) or set(plan) - {"tiers"} != {"scope", "route", "routing", "sites"}:
        raise ValueError("Expected scope, route, routing and sites")
    scope, route, routing, sites = (plan[k] for k in ("scope", "route", "routing", "sites"))
    if not isinstance(scope, str) or not GITHUB_SCOPE.fullmatch(scope):
        raise ValueError("Invalid organization or owner/repository")
    if not isinstance(route, str) or not NODE_NAME.fullmatch(route) or len(route) > 45:
        raise ValueError("Invalid shared route")
    organization = "/" not in scope
    if routing not in ("shared-name", "shared-label") or (not organization and routing == "shared-name"):
        raise ValueError("Shared names require distinct organization groups")
    if not isinstance(sites, list) or len(sites) < 2:
        raise ValueError("Expected at least two independent sites")

    fields = {"pool", "node", "requests", "limits", "secret", "cluster_uid"}
    if organization:
        fields.add("group")
    profiles = []
    clusters = set()
    groups = set()
    for site in sites:
        if not isinstance(site, dict) or set(site) != fields:
            raise ValueError("Incorrect site fields for scope")
        uid = site["cluster_uid"]
        if not isinstance(uid, str) or str(UUID(uid)) != uid or uid in clusters:
            raise ValueError("Expected distinct kube-system namespace UIDs")
        clusters.add(uid)
        if not isinstance(site["secret"], str) or not NODE_NAME.fullmatch(site["secret"]):
            raise ValueError("Expected a local Secret name")
        if organization:
            group = site["group"]
            if not isinstance(group, str) or not RUNNER_GROUP.fullmatch(group):
                raise ValueError("Expected an approved group per site")
            if routing == "shared-name" and group.casefold() in groups:
                raise ValueError("Each same-name scale set requires a different group")
            groups.add(group.casefold())
        profile = {key: site[key] for key in ("pool", "node", "requests", "limits")}
        profiles.append(dict(profile, labels=[route]))

    options = pool_options(profiles, shared_route=route)
    if pool not in options:
        raise ValueError("Unknown site")
    site = next(s for s in sites if s["pool"] == pool)
    if cluster_uid is not None and site["cluster_uid"] != cluster_uid:
        raise ValueError("Selected site does not match the target cluster")
    values = options[pool]
    if routing == "shared-name":
        values["runnerScaleSetName"] = route
        del values["scaleSetLabels"]
    labels = capability_labels(plan, sites, site)
    if labels:
        values.setdefault("scaleSetLabels", []).extend(labels)
    if organization:
        values["runnerGroup"] = site["group"]
    values["githubConfigUrl"] = f"{GITHUB_ORIGIN}/{scope}"
    values["githubConfigSecret"] = site["secret"]
    values["maxRunners"] = 1
    return values


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("pool")
    parser.add_argument("--cluster-uid")
    args = parser.parse_args()
    try:
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
        values = site_options(plan, args.pool, args.cluster_uid)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    # runner2.sh checks the Secret reference before passing the Helm options as argv.
    print(values["githubConfigSecret"])
    for key, value in values.items():
        print(f"{key}={json.dumps(value, separators=(',', ':'))}")
