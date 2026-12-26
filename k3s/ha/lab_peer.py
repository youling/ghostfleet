"""Test-only adapter. Run only inside lab.sh's temporary namespaces."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import peer_guard as guard
from test_guard import fixture


def exercise(me, missing):
    sync_lost = missing == 4
    if sync_lost:
        missing = 0
    bindings, uid, status, _, dns = fixture(me, max(0, missing))
    if sync_lost:
        status["Self"]["Online"] = False
        for peer in status["Peer"].values():
            peer["Online"] = False
    if missing < 0:
        # Same name, address and role, different device.
        missing = -missing
        status["Peer"][str(missing)]["ID"] = "replacement"
    args = SimpleNamespace(table="lab", continuity_seconds=1800, local_uid=uid, bindings=Path(f"/tmp/b{me}"),
                           data_dir=Path(f"/tmp/k{me}"))
    args.bindings.write_text(json.dumps(bindings))
    real = guard.call

    def simulated(*cmd, **kw):
        if cmd[:2] == ("tailscale", "status"):
            return json.dumps(status)
        if cmd[:3] == ("tailscale", "dns", "query"):
            name = cmd[4]
            return json.dumps({"Name": name, "QueryType": "A", "ResponseCode": "RCodeSuccess",
                               "Answers": [{"Name": name, "Class": "ClassINET", "Type": "TypeA",
                                            "Body": next(iter(dns[name.rstrip(".")]))}]})
        if cmd[:3] == ("tailscale", "ping", "--tsmp"):
            return f"pong from fixture ({cmd[-1]}) via TSMP in 2ms"
        return real(*cmd, **kw)

    with patch.object(guard, "call", simulated):
        # The lab shares /run across network namespaces. Isolate per-host checkpoints.
        if guard.reconcile(args, run_dir=args.data_dir):
            raise RuntimeError("guard rejected member")
    result = real("nft", "list", "set", "inet", "lab", "gf_ha4")
    for i in (1, 2, 3):
        if (f"100.80.0.{i} . 100.80.0.{me}" in result) != (i not in (me, missing)):
            raise RuntimeError("wrong membership")
    if "preserve" not in real("nft", "list", "table", "inet", "lab"):
        raise RuntimeError("lost independent rule")


if __name__ == "__main__":
    if Path("/proc/1/comm").read_text().strip() != "bash":
        raise SystemExit("run via lab.sh")
    exercise(*map(int, sys.argv[1:]))
