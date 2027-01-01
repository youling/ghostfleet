"""Import only from a protected launcher. No caller-selected UUID or local status."""
import os
from pathlib import Path
import re
import sys
import uuid

import adapter
import client


def _check(expected, synthetic):
    require = adapter.require
    root = adapter.local(str(Path(__file__).absolute().parent))
    require(adapter.ROOT == root and client.PROFILE == root / "receiver.json")
    require(Path(adapter.__file__).absolute() == root / "adapter.py")
    require(Path(client.__file__).absolute() == root / "client.py")
    profile = client.profile()
    spec, mode = adapter.setup()
    require(type(synthetic) is bool and mode is synthetic and profile["synthetic"] is mode)
    require(profile["argv"] == [sys.executable, "-I", "-B", str(root / "adapter.py")])
    plan = root / "reservation.json"
    for path in (plan, root / "client.py", root / "reserved_client.py"):
        require(str(adapter.local(str(path))) in profile["files"])
    reservation = adapter.read(plan)
    rid = reservation["request_id"]
    parsed = uuid.UUID(rid)
    require(parsed.version == 4 and str(parsed) == rid)
    require(re.fullmatch(r"[a-zA-Z0-9._:-]{1,160}", reservation["cluster"]))
    fields = {k: spec[k] for k in ("target", "subject", "generation", "context",
                                    "namespace", "secret", "key")}
    require(type(expected) is dict and expected == reservation ==
            dict(fields, cluster=reservation["cluster"], request_id=rid))
    ledger = adapter.local(spec["ledger"])
    require(adapter.local(spec["kubeconfig"]).is_file())
    return profile, ledger, reservation


def submit(expected, collect, *, synthetic):
    """expected comes from the panel. collect() returns bytes once, after selection."""
    try:
        profile, ledger, reservation = _check(expected, synthetic)
    except (Exception, KeyboardInterrupt):
        return {"state": "UNKNOWN"}
    rid = reservation["request_id"]
    try:
        for name in ("claim.json", "accepted.json", "observed.json"):
            adapter.require(not os.path.lexists(ledger / name))
        # Burn the local attempt before input. Never unlink on cancellation or loss.
        adapter.once(ledger / "reserved-attempt.json", {"request_id": rid})
        data = collect()
        if (type(data) is bytes and 0 < len(data) <= client.LIMIT
                and (not synthetic or re.fullmatch(b"[a-f0-9]{64}", data))
                and _check(expected, synthetic) == (profile, ledger, reservation)):
            client.exchange(profile, "submit", rid, data)
    except (Exception, KeyboardInterrupt):
        pass
    # Even a well-formed local success is not a panel receipt.
    return {"request_id": rid, "state": "UNKNOWN"}
