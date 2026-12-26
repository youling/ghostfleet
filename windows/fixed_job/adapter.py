"""One authenticated exchange at a time. No listener, authentication or retry loop."""
from dataclasses import dataclass
import json
from pathlib import Path
import re

import fixed


@dataclass(frozen=True)
class Binding:
    # Protected transport configuration. Never constructed from request data.
    root: Path
    node_uid: str
    operation_id: str
    spec_digest: str
    generation: str


def unique(pairs):
    obj = dict(pairs)
    fixed.require(len(obj) == len(pairs), "DUPLICATE")
    return obj


def exchange(binding, authenticate, body):
    """authenticate() freshly verifies the channel and returns (actor, target, permitted_actions)."""
    denied = fixed.canonical(dict(state="DENIED", retry_submit=False))
    try:
        if type(body) is not bytes or not 1 <= len(body) <= 1024:
            return denied
        req = json.loads(body.decode("utf-8"), object_pairs_hook=unique)
        if (type(req) is not dict or set(req) != {"protocol", "operation_id", "spec_digest", "action"}
                or not all(type(v) is str for v in req.values())
                or req["protocol"] != fixed.PROTOCOL or req["operation_id"] != binding.operation_id
                or req["spec_digest"] != binding.spec_digest):
            return denied
        identity = authenticate()
        if type(identity) is not tuple or len(identity) != 3:
            return denied
        actor, node, actions = identity
        action = req["action"]
        if (node != binding.node_uid or type(actor) is not str
                or not isinstance(actions, (set, frozenset)) or action not in actions
                or action not in {"start", "cancel", "read", "status"}):
            return denied
        root = binding.root
        if not root.is_absolute() or root.resolve(strict=True) != root:
            return denied
        p, spec = fixed.policy(root)
        role = "submitter" if action in {"start", "cancel"} else "observer"
        if (p[role] != actor or p["node_uid"] != node or p["operation_id"] != binding.operation_id
                or spec != binding.spec_digest or not re.fullmatch("[0-9a-f]{32}", binding.generation)):
            return denied
    except (OSError, ValueError, TypeError, RecursionError, KeyError, RuntimeError):
        return denied

    keys = dict(operation_id=binding.operation_id, spec_digest=spec,
                generation=binding.generation, session_generation=p["session_generation"],
                node_uid=node, protocol=fixed.PROTOCOL)
    unknown = fixed.canonical(dict(keys, state="UNKNOWN", retry_submit=False, harness_state="UNVERIFIED"))
    try:
        r = fixed.invoke(root, actor, req, expected_generation=binding.generation)
        if any(r.get(k) != v for k, v in keys.items()):
            return unknown
        state = r["state"]
        if state not in fixed.TERMINAL | {"READY", "RESERVED", "RUNNING"}:
            return unknown
        out = dict(keys, state=state, retry_submit=False, harness_state="UNVERIFIED",
                   cancel_requested=r["cancel_requested"] is True)
        if action == "read" and state == "SUCCEEDED":
            if (r["result_ref"] != binding.generation + "/result.bin"
                    or not re.fullmatch("[0-9a-f]{64}", r["result_sha256"])):
                return unknown
            out.update(result_ref=r["result_ref"], result_sha256=r["result_sha256"])
        return fixed.canonical(out)
    except ValueError as err:
        if str(err) in {"DENIED", "EXPIRED", "REVOKED", "EXECUTOR", "DIGEST"}:
            return denied
        return unknown
    except (OSError, TypeError, KeyError, RecursionError):
        return unknown
