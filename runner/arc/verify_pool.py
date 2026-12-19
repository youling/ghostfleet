"""Check the locked Helm output against the selected site's typed settings."""

import json
import sys


def verify(documents, expected):
    pools = [d for d in documents if d and d.get("kind") == "AutoscalingRunnerSet"]
    if len(pools) != 1:
        raise ValueError("Expected one AutoscalingRunnerSet")
    pool = pools[0]
    spec = pool["spec"]
    if pool["metadata"]["name"] != expected["runnerScaleSetName"]:
        raise ValueError("Unexpected rendered scale set name")
    for field in ("runnerScaleSetName", "runnerGroup", "githubConfigSecret", "githubConfigUrl",
                  "minRunners", "maxRunners"):
        if spec.get(field) != expected.get(field) or type(spec.get(field)) != type(expected.get(field)):
            raise ValueError(f"Unexpected rendered {field}")
    if spec.get("runnerScaleSetLabels") != expected.get("scaleSetLabels"):
        raise ValueError("Unexpected rendered labels")
    template = spec["template"]["spec"]
    if template["nodeSelector"]["kubernetes.io/hostname"] != expected[r"template.spec.nodeSelector.kubernetes\.io/hostname"]:
        raise ValueError("Unexpected rendered hostname")
    if template["containers"][0]["resources"] != expected["template.spec.containers[0].resources"]:
        raise ValueError("Unexpected rendered resource budget")


if __name__ == "__main__":
    import yaml

    settings = {}
    for option in sys.argv[1:]:
        key, value = option.split("=", 1)
        settings[key] = json.loads(value)
    try:
        verify(yaml.safe_load_all(sys.stdin), settings)
    except (KeyError, ValueError, yaml.YAMLError) as exc:
        sys.exit(f"Invalid ARC manifest: {exc}")
