"""Plan one ARC capacity transition. No cluster, credential or network access."""
import argparse
import json
import time
from pathlib import Path


def positive(value):
    return type(value) is int and value > 0


def plan(pool, grant, observation, now):
    """Caller owns the site lock, trusted inputs, durable intent and readback."""
    meta, spec = pool["metadata"], pool["spec"]
    current = spec["maxRunners"]
    if (pool.get("kind") != "AutoscalingRunnerSet" or meta.get("deletionTimestamp")
            or not all(isinstance(meta.get(k), str) and meta[k]
                       for k in ("uid", "namespace", "name", "resourceVersion"))
            or type(current) is not int or current < 0
            or type(spec.get("minRunners")) is not int or spec["minRunners"] != 0):
        raise ValueError("Expected a live, zero-minimum scale set with explicit capacity")
    target = {k: meta[k] for k in ("namespace", "name", "uid")}
    if grant.get("target") != target or observation.get("target") != target:
        raise ValueError("Wrong pool; resample the approved object")
    epoch = grant.get("epoch")
    if not isinstance(epoch, str) or not epoch.strip() or not positive(grant.get("limit")):
        raise ValueError("Invalid admission grant")

    def result(reason, desired=0):
        patch = []
        if desired != current:
            patch = [{"op": "test", "path": "/metadata/" + key, "value": meta[key]}
                     for key in ("uid", "resourceVersion")]
            patch += [{"op": "test", "path": "/spec/maxRunners", "value": current},
                      {"op": "replace", "path": "/spec/maxRunners", "value": desired}]
        return dict(target=target, epoch=epoch, reason=reason, desired=desired, patch=patch)

    if grant.get("intent") != "run":
        return result("operator_hold")
    if observation.get("epoch") != epoch:
        return result("epoch_mismatch")
    if observation.get("resourceVersion") != meta["resourceVersion"]:
        raise ValueError("Stale pool observation")
    # A transient health failure must not hide a non-recoverable over-limit pool.
    if current > grant["limit"]:
        return result("capacity_drift")
    if not positive(now) or observation.get("clock_ok") is not True:
        return result("clock_unverified")
    for key in ("health_until", "credential_until"):
        deadline = observation.get(key)
        if not positive(deadline) or deadline <= now:
            return result(key + "_expired")
    for key in ("binding_ok", "credential_ok", "api_ready", "controller_ready", "listener_ready"):
        if observation.get(key) is not True:
            return result(key + "_failed")
    if current:
        return result("healthy", current)
    if observation.get("cause") not in ("approved_start", "health_fault"):
        return result("unexplained_zero")
    if observation.get("drained") is not True:
        return result("await_drain")
    return result("admit", grant["limit"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("pool", "grant", "observation"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    inputs = [json.loads(path.read_bytes()) for path in vars(args).values()]
    print(json.dumps(plan(*inputs, int(time.time()))))
