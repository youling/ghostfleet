"""External acceptance for #192: exact baseline plus independent pair-by-pair expectations."""
from contextlib import redirect_stderr
from itertools import product
from types import SimpleNamespace
from unittest.mock import patch
import io
import json

import before
import peer_guard as fixed
from test_guard import fixture

profile, uid, status, interface, dns = fixture(1)
status["Self"]["Online"] = False
def old_observe(args):
    return before.select(profile, uid, status, interface, dns.get)

with patch.object(before, "observe", old_observe), patch.object(before, "call") as writer:
    with redirect_stderr(io.StringIO()) as out:
        assert before.reconcile(SimpleNamespace(table="test")) == 1
    assert json.loads(out.getvalue()) == dict(start=False, reason="self", set="cleared")
    writer.assert_called_once_with("nft", "-f", "-", data="flush set inet test gf_ha4\n")
    print("baseline: control flag alone caused full flush")

keys = [b["node_uid"] for b in profile[1:]]
ips = [next(iter(dns[b["host"]])) for b in profile[1:]]
args = SimpleNamespace(table="test")
def observation(code):
    values = [status["Self"], *status["Peer"].values()]
    for bit, row in enumerate(values):
        row["Online"] = bool(code & (1 << bit))
    return fixed.inspect_map(profile, uid, status, interface, dns.get, True)

snapshots = [observation(mask) for mask in range(8)]
clock = 1000
with patch.object(fixed, "observe", return_value=snapshots[7]), patch.object(fixed, "boottime", return_value=clock):
    pairs, leases, prior = fixed.plan(args, 1800, {}, {})
    assert len(pairs) == len(leases) == 2
assert set(prior.values()) == {clock} and len(prior) == 3

count = 0
for a, b, ok, elapsed in product(range(8), range(8), range(4), (1000, 1770)):
    # Each observation owns its round-local dictionary of exclusions.
    sample = [(snapshots[i][0], snapshots[i][1], dict(snapshots[i][2])) for i in (a, b)]
    reply = lambda ip: bool(ok & (1 << ips.index(ip)))
    report = {}
    with patch.object(fixed, "observe", side_effect=sample), patch.object(fixed, "probe", side_effect=reply), \
            patch.object(fixed, "boottime", return_value=clock+elapsed):
        pairs, leases, after = fixed.plan(args, 1800, prior, report)
    # All online initially means no probe and one observation.
    both = a if a == 7 else a & b
    for i, ip in enumerate(ips):
        clear = bool(both & 1 and both & (2 << i))
        expected = clear or reply(ip)
        expected_ttl = 90 if clear else min(90, 1800 - elapsed - 5)
        case = (a, b, ok, elapsed, i)
        assert ((ip, next(iter(interface))) in pairs) == expected, case
        assert leases.get(ip) == (expected_ttl if expected else None), case
        assert (keys[i] in report["continued"]) == (expected and not clear), case
        peer_identity = snapshots[7][1][keys[i]].identity
        assert after.get(peer_identity) == (clock + elapsed if clear else clock), case
        count += 1
print(f"transition matrix: {count} individual peer decisions matched")
