"""Render paused, node-specific ARC scale sets using the locked chart."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess


ARC = Path(__file__).resolve().parent
CHART_NAME = "gha-runner-scale-set-0.15.1.tgz"
BASE_POOL = "ghostfleet-trusted-ci"
NODE_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
GITHUB_SCOPE = re.compile(r"[A-Za-z0-9-]+(?:/[A-Za-z0-9_.-]+)?")
RUNNER_GROUP = re.compile(r"[A-Za-z0-9_-]+(?: [A-Za-z0-9_-]+)*")
GITHUB_ORIGIN = "https://github.com"
RESOURCES = {"cpu_millis": ("cpu", "m"), "memory_mib": ("memory", "Mi"),
             "storage_mib": ("ephemeral-storage", "Mi")}
NODE_SLOT = "ghostfleet.youling.github.io/runner-slot"


def pool_options(profiles, host_load_slots=False, *, shared_route=None):
    if not isinstance(profiles, list) or not profiles:
        raise ValueError("Expected a non-empty list of node profiles")
    options = {}
    nodes = set()
    labels = set()
    for profile in profiles:
        if not isinstance(profile, dict) or set(profile) != {"node", "pool", "labels", "requests", "limits"}:
            raise ValueError("Expected a node, pool, labels, requests and limits")
        node, pool = profile["node"], profile["pool"]
        if not all(isinstance(value, str) and NODE_NAME.fullmatch(value) for value in (node, pool)):
            raise ValueError("Invalid node or scale-set name")
        if node in nodes or pool in options or pool == BASE_POOL or len(pool) > 45:
            raise ValueError("Duplicate node or reserved, duplicate or oversized scale-set name")

        pool_labels = profile["labels"]
        if (not isinstance(pool_labels, list) or not pool_labels
                or not all(isinstance(label, str) and NODE_NAME.fullmatch(label)
                           and (label != BASE_POOL or label == shared_route)
                           for label in pool_labels)
                or len(set(pool_labels)) != len(pool_labels)):
            raise ValueError("Expected distinct labels outside the base runner route")

        resources = {}
        for kind in ("requests", "limits"):
            budget = profile[kind]
            if (not isinstance(budget, dict) or set(budget) != set(RESOURCES)
                    or any(type(value) is not int or value <= 0 for value in budget.values())):
                raise ValueError("Expected positive CPU, memory and ephemeral storage budgets")
            resources[kind] = {key: f"{budget[field]}{unit}" for field, (key, unit) in RESOURCES.items()}
        if any(profile["requests"][field] > profile["limits"][field] for field in RESOURCES):
            raise ValueError("A resource request exceeds its limit")

        values = {
            "runnerScaleSetName": pool,
            "scaleSetLabels": pool_labels,
            r"template.spec.nodeSelector.kubernetes\.io/hostname": node,
            "template.spec.containers[0].resources": resources,
            "minRunners": 0,
            "maxRunners": 0,
        }
        if host_load_slots:
            for budget in resources.values():
                budget[NODE_SLOT] = "1"
        options[pool] = values
        nodes.add(node)
        labels.update(pool_labels)
    if labels & options.keys():
        raise ValueError("A capability label conflicts with a scale-set name")
    return options


def render(profiles, helm, chart, destination, scope, secret, host_load_slots=False, runner_group=None):
    if not GITHUB_SCOPE.fullmatch(scope) or not NODE_NAME.fullmatch(secret):
        raise ValueError("Expected a GitHub organization or owner/repository and a Secret name")
    organization = "/" not in scope
    if organization and (not runner_group or not RUNNER_GROUP.fullmatch(runner_group)):
        raise ValueError("Organization scope requires an explicit Runner Group")
    if not organization and runner_group is not None:
        raise ValueError("Runner Groups apply to organization scope")
    checksums = dict(reversed(line.split()) for line in (ARC / "charts.sha256").read_text(encoding="utf-8").splitlines())
    if chart.name != CHART_NAME or hashlib.sha256(chart.read_bytes()).hexdigest() != checksums[CHART_NAME]:
        raise ValueError("Runner scale-set chart does not match the release lock")
    result = {}
    for pool, values in pool_options(profiles, host_load_slots).items():
        command = [str(helm), "template", pool, str(chart), "--namespace", "ghostfleet-runners",
                   "-f", str(ARC / "scale-set.yaml")]
        if not host_load_slots:
            command.extend(("-f", str(ARC / "pool-static.yaml")))
        values.update(githubConfigUrl=f"{GITHUB_ORIGIN}/{scope}", githubConfigSecret=secret)
        if organization:
            values["runnerGroup"] = runner_group
        for key, value in values.items():
            command.extend(("--set-json", f"{key}={json.dumps(value, separators=(',', ':'))}"))
        result[pool] = subprocess.check_output(command, timeout=30)
    destination.mkdir(mode=0o700)
    for pool, manifest in result.items():
        (destination / f"{pool}.yaml").write_bytes(manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--helm", type=Path, required=True)
    parser.add_argument("--chart", type=Path, required=True)
    parser.add_argument("--scope", required=True, help="GitHub organization or owner/repository")
    parser.add_argument("--secret", required=True, help="existing ARC authentication Secret name")
    parser.add_argument("--runner-group", help="approved Runner Group for organization scope")
    parser.add_argument("--host-load-slots", action="store_true", help="request adaptive node slots in the paused pools")
    args = parser.parse_args()
    try:
        profiles = json.loads(args.profiles.read_text(encoding="utf-8"))
        render(profiles, args.helm.resolve(), args.chart, args.destination, args.scope, args.secret,
               args.host_load_slots, args.runner_group)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"{exc}\n")
