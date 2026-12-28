"""One authenticated exchange at a time. No listener, authentication or retry loop."""
from dataclasses import dataclass
import json
from pathlib import Path
import re
import time

import fixed


@dataclass(frozen=True)
class Binding:
    # Protected transport configuration. Never constructed from request data.
    root: Path
    node_uid: str
    operation_id: str
    spec_digest: str
    generation: str


@dataclass(frozen=True)
class Grant:
    # Fresh decision by the trusted channel for one ORIGINAL binding.
    actor: str
    target: str
    actions: frozenset[str]
    binding: Binding


def unique(pairs):
    obj = dict(pairs)
    fixed.require(len(obj) == len(pairs), "DUPLICATE")
    return obj


def _access(binding, authenticate):
    """Use only a protected slot and a freshly authenticated, slot-scoped grant."""
    if type(binding) is not Binding or not isinstance(binding.root, Path):
        return None
    grant = authenticate()
    if (type(grant) is not Grant or type(grant.binding) is not Binding or grant.binding != binding
            or type(grant.actor) is not str or grant.target != binding.node_uid
            or type(grant.actions) is not frozenset or not grant.actions):
        return None
    root = binding.root
    if not root.is_absolute() or root.resolve(strict=True) != root:
        return None
    p, spec = fixed.policy(root)
    if (p["node_uid"] != grant.target or p["operation_id"] != binding.operation_id
            or spec != binding.spec_digest or not re.fullmatch("[0-9a-f]{32}", binding.generation)):
        return None
    now = time.time()
    actions = [a for a in ("start", "cancel", "status", "read")
               if a in grant.actions and fixed.action_denial(p, grant.actor, a, now) is None]
    return (grant.actor, p, actions) if actions else None


def discover(binding, authenticate):
    """Return only the current caller's actions. Never provision or return the binding."""
    try:
        access = _access(binding, authenticate)
        if not access:
            return None
        _, p, actions = access
        fixed.check_generation(binding.root, binding.spec_digest, p, binding.generation)
        return dict(protocol=fixed.PROTOCOL, actions=actions)
    except (OSError, ValueError, TypeError, RecursionError, KeyError, RuntimeError):
        return None


def exchange(binding, authenticate, body):
    """authenticate() freshly verifies the channel and returns a slot-specific Grant or None."""
    denied = fixed.canonical(dict(state="DENIED", retry_submit=False))
    try:
        if type(binding) is not Binding or type(body) is not bytes or not 1 <= len(body) <= 1024:
            return denied
        req = json.loads(body.decode("utf-8"), object_pairs_hook=unique)
        if (type(req) is not dict or set(req) != {"protocol", "operation_id", "spec_digest", "action"}
                or not all(type(v) is str for v in req.values())
                or req["protocol"] != fixed.PROTOCOL or req["operation_id"] != binding.operation_id
                or req["spec_digest"] != binding.spec_digest):
            return denied
        access = _access(binding, authenticate)
        if not access:
            return denied
        actor, p, actions = access
        if req["action"] not in actions:
            return denied
    except (OSError, ValueError, TypeError, RecursionError, KeyError, RuntimeError):
        return denied

    keys = dict(operation_id=binding.operation_id, spec_digest=binding.spec_digest,
                generation=binding.generation, session_generation=p["session_generation"],
                node_uid=binding.node_uid, protocol=fixed.PROTOCOL)
    unknown = fixed.canonical(dict(keys, state="UNKNOWN", retry_submit=False, harness_state="UNVERIFIED"))
    try:
        r = fixed.invoke(binding.root, actor, req, expected_generation=binding.generation)
        if any(r.get(k) != v for k, v in keys.items()):
            return unknown
        state = r["state"]
        if state not in fixed.TERMINAL | {"READY", "RESERVED", "RUNNING"}:
            return unknown
        out = dict(keys, state=state, retry_submit=False, harness_state="UNVERIFIED",
                   cancel_requested=r["cancel_requested"] is True)
        if req["action"] == "read" and state == "SUCCEEDED":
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
